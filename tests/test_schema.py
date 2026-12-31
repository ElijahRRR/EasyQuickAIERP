"""目标表结构（docs/plan/schema/）：从空库建得起来，规则逐条拦得住。

先建一个样板库，每个模块的测试文件各用一份新的副本，在自己的进程里跑。一个文件炸了，别的照跑。
"""

import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import conninfo, sql

from tests.conftest import ADMIN
from tests.schema.build import APPLY_SETS, FILES, GROUPS, LOGINS, who_connects

ROOT = Path(__file__).resolve().parents[1]
DB = f"eqe_schema_{os.getpid()}"
#: 一个模块一个文件，外加两个：whole 查整个结构，apply 跑写入者的 SQL
CHECKS = sorted(
    f.stem
    for f in (ROOT / "tests" / "schema").glob("*.py")
    if f.stem not in ("__init__", "build", "harness")
)


def _login(name: str) -> str:
    return f"{DB}_{name}"


def _accounts(admin: psycopg.Connection, db: str, password: str) -> None:
    """一个库的几个登录账号，挂进组里。组是整个 PostgreSQL 共用的。"""
    for name, member_of in LOGINS.items():
        role = sql.Identifier(f"{db}_{name}")
        admin.execute(
            sql.SQL("create role {} login nosuperuser password {}").format(
                role, sql.Literal(password)
            )
        )
        for g in member_of:
            group, _, options = g.partition(" ")
            admin.execute(
                sql.SQL("grant {} to {}").format(sql.Identifier(group), role)
                + sql.SQL(f" {options}")
            )


def _create(admin: psycopg.Connection, db: str, name: str, template: str = "template1") -> None:
    """建一个库，或者照样板复制一个。谁连得上要重新写一遍，这个不跟着复制。"""
    admin.execute(
        sql.SQL("create database {} template {} owner {}").format(
            sql.Identifier(db), sql.Identifier(template), sql.Identifier(f"{name}_owner")
        )
    )
    for line in who_connects(db, name):
        admin.execute(line)


def _drop(admin: psycopg.Connection, db: str) -> None:
    admin.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(db)))


def _drop_accounts(admin: psycopg.Connection, db: str) -> None:
    for name in LOGINS:
        admin.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(f"{db}_{name}")))


@pytest.fixture(scope="module")
def password() -> Iterator[str]:
    """样板库，和几个登录账号。组是整个 PostgreSQL 共用的，建了就留着。"""
    password = secrets.token_hex(8)
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        for group in (f"eqe_g_{g}" for g in GROUPS):
            if not admin.execute("select 1 from pg_roles where rolname = %s", (group,)).fetchone():
                admin.execute(sql.SQL("create role {} nologin").format(sql.Identifier(group)))
        _accounts(admin, DB, password)
        for name, value in APPLY_SETS:
            admin.execute(
                sql.SQL("alter role {} set {} = {}").format(
                    sql.Identifier(_login("apply")), sql.Identifier(name), sql.Literal(value)
                )
            )
        _create(admin, DB, DB)
    try:
        owner = conninfo.make_conninfo(ADMIN, dbname=DB, user=_login("owner"), password=password)
        # search_path 清空着建：漏写模块名的，当场报错
        with psycopg.connect(owner, autocommit=True, options="-csearch_path=") as conn:
            for file in FILES:
                conn.execute(file.read_text(encoding="utf-8"))
        yield password
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            for name in CHECKS:
                _drop(admin, f"{DB}_{name}")
            _drop(admin, DB)
            _drop_accounts(admin, DB)


@pytest.mark.parametrize("name", CHECKS)
def test_schema(name: str, password: str) -> None:
    db = f"{DB}_{name}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        _create(admin, db, DB, template=DB)
    urls = {
        n: conninfo.make_conninfo(ADMIN, dbname=db, user=_login(n), password=password)
        for n in LOGINS
    }
    urls["admin"] = conninfo.make_conninfo(ADMIN, dbname=db)
    # 库是照样板复制的，库名变了就要重新认一次，不然什么都发不出去
    with psycopg.connect(urls["owner"], autocommit=True, options="-csearch_path=") as owner:
        owner.execute("select core.confirm_site('dev', '测试', '每份副本认一次')")
    done = subprocess.run(  # noqa: S603  命令是写死的
        [sys.executable, "-m", f"tests.schema.{name}"],
        cwd=ROOT,
        env={**os.environ, **{f"EQE_SCHEMA_{k.upper()}": v for k, v in urls.items()}},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        _drop(admin, db)
    lines = done.stdout.splitlines()
    failed = [line for line in lines if line.startswith("没过")]
    print(done.stdout)  # noqa: T201  pytest -rP 看得到每一条和一共几条
    # 光看退出码不够：中途没跑完就退出的，最后那句“共几条”不会有
    assert lines, done.stderr[-2000:] or "一条都没跑"
    assert lines[-1].startswith("共 "), "没跑到最后：" + "\n".join([*failed, done.stderr[-2000:]])
    assert done.returncode == 0, "\n".join(failed) or done.stderr[-2000:]


def test_accounts_of_another_database_are_refused(password: str) -> None:
    """演练库、开发库的账号连不上正式库，反过来也一样。组是共用的，挡在外面的只有建库时收掉的那一句。"""
    other = f"{DB}_other"

    def reach(db: str, login: str) -> str:
        url = conninfo.make_conninfo(ADMIN, dbname=db, user=login, password=password)
        try:
            with psycopg.connect(url) as conn:
                return str(conn.info.dbname)
        except psycopg.OperationalError as e:
            return "被拒" if f'permission denied for database "{db}"' in str(e) else str(e)

    try:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            _accounts(admin, other, password)
            _create(admin, other, other)
        for mine, theirs in ((DB, other), (other, DB)):
            for name in LOGINS:
                assert reach(mine, f"{mine}_{name}") == mine
                assert reach(mine, f"{theirs}_{name}") == "被拒", f"{theirs}_{name} 连进了 {mine}"
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            _drop(admin, other)
            _drop_accounts(admin, other)
