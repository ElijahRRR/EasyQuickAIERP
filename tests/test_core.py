import psycopg
import pytest

from server import cli
from server.core import auth, db, oplog, queue
from server.core.errors import NotSignedIn


@pytest.fixture(scope="module")
def two_teams() -> tuple[int, int]:
    return cli.add_team("核心一队"), cli.add_team("核心二队")


def test_connected_as_app_role_that_cannot_bypass() -> None:
    with db.tx(db.all_teams()) as conn:
        row = conn.execute(
            "select pg_has_role('eqe_app', 'member') as app, rolsuper, rolbypassrls from pg_roles"
            " where rolname = current_user"
        ).fetchone()
    assert row == {"app": True, "rolsuper": False, "rolbypassrls": False}


def test_without_scope_nothing_is_visible(two_teams: tuple[int, int]) -> None:
    with db.tx(db.Scope()) as conn:
        assert conn.execute("select count(*) as n from teams").fetchone() == {"n": 0}


def test_scope_does_not_leak_to_next_transaction(two_teams: tuple[int, int]) -> None:
    with db.tx(db.all_teams()) as conn:
        assert conn.execute("select count(*) as n from teams").fetchone()["n"] >= 2
    for _ in range(5):
        with db.tx(db.Scope()) as conn:
            assert conn.execute("select count(*) as n from teams").fetchone() == {"n": 0}


def test_all_teams_scope_cannot_write(two_teams: tuple[int, int]) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.tx(db.all_teams()) as conn:
        conn.execute(
            "insert into runs (team_id, kind, started_by) values (%s, 'x', 'x')", (two_teams[0],)
        )


def test_operations_are_append_only(two_teams: tuple[int, int]) -> None:
    from server.core.actor import SYSTEM

    a = two_teams[0]
    with db.tx(db.team(a)) as conn:
        oplog.record(conn, SYSTEM, team_id=a, action="x", target=("x", 1), summary="试一下")
    for sql in ("update operations set summary = ''", "delete from operations"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.tx(db.team(a)) as conn:
            conn.execute(sql)


def test_every_team_table_is_isolated() -> None:
    """以后新加团队的表忘了开隔离，这里会拦住。"""
    no_team_id = {"teams", "users", "sessions"}  # 这三张单独写了规则，见 0001
    with db.tx(db.all_teams()) as conn:
        rows = conn.execute("""
            select c.relname as name, c.relrowsecurity as on, c.relforcerowsecurity as forced,
                   exists (select 1 from pg_attribute a where a.attrelid = c.oid
                           and a.attname = 'team_id' and a.attnotnull) as has_team,
                   array(select p.polcmd::text from pg_policy p where p.polrelid = c.oid
                         order by 1) as rules
            from pg_class c where c.relnamespace = 'app'::regnamespace
              and c.relkind in ('r', 'p') and c.relname <> 'migrations'""").fetchall()
    assert len(rows) >= 6
    for r in rows:
        assert r["on"], f"{r['name']} 没开行级权限"
        assert r["forced"], f"{r['name']} 没有强制"
        if r["name"] not in no_team_id:
            assert r["has_team"], f"{r['name']} 的 team_id 可以为空"
            assert r["rules"] == ["*", "r"], f"{r['name']} 要有读和写两条规则"


def test_job_disappears_with_failed_transaction(two_teams: tuple[int, int]) -> None:
    def waiting() -> int:
        with db.tx(db.Scope()) as conn:
            return conn.execute(
                "select count(*) as n from procrastinate_jobs where task_name = 'test.job'"
            ).fetchone()["n"]

    def fail_after_enqueue() -> None:
        with db.tx(db.team(two_teams[0])) as conn:
            assert queue.enqueue(conn, "test.job", lock="a", x=1)
            raise RuntimeError

    with pytest.raises(RuntimeError):
        fail_after_enqueue()
    assert waiting() == 0
    with db.tx(db.team(two_teams[0])) as conn:
        assert queue.enqueue(conn, "test.job", lock="a", x=1)
        # 已经有一个在排队：不再排，也不毁掉这个事务
        assert not queue.enqueue(conn, "test.job", lock="a", x=1)
        assert queue.enqueue(conn, "test.job", lock="b", x=1)
    assert waiting() == 2


def test_sign_in_and_lockout(two_teams: tuple[int, int]) -> None:
    cli.add_user(
        "lock@example.com", "测试员", "right-password", team_id=two_teams[0], role="member"
    )
    token = auth.sign_in("Lock@Example.com ", "right-password")
    me = auth.who(token)
    assert (me.name, me.team_id, me.role, me.superuser) == ("测试员", two_teams[0], "member", False)
    auth.sign_out(token)
    with pytest.raises(NotSignedIn):
        auth.who(token)

    with pytest.raises(NotSignedIn, match="邮箱或密码不对"):
        auth.sign_in("nobody@example.com", "x")
    for _ in range(auth.MAX_FAILS):
        with pytest.raises(NotSignedIn, match="邮箱或密码不对"):
            auth.sign_in("lock@example.com", "wrong")
    # 锁住以后，密码对也不行
    with pytest.raises(NotSignedIn, match="15 分钟后再试"):
        auth.sign_in("lock@example.com", "right-password")
