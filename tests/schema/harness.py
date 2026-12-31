"""建表规则测试的公用部分：连库、逐条判、最后数一数。每个模块的测试文件都从这里拿。

用的是程序账号，不是管理员：用管理员试，隔离没生效也看不出来。全部是虚构数据。
每条打印“过”或“没过”，有一条没过就以 1 退出。连库时把 search_path 清空，SQL 里漏写模块名当场报错。
"""
# ruff: noqa: E501

import os
import re
import sys
import threading
import uuid
from collections.abc import Callable

import psycopg

from tests.schema.build import LOGINS

USERS = {x: os.environ[f"EQE_SCHEMA_{x.upper()}"] for x in (*LOGINS, "admin")}
passed: list[str] = []
failed: list[str] = []


def conn(user):
    return psycopg.connect(USERS[user], autocommit=True, options="-csearch_path=")


def login(user):
    return psycopg.conninfo.conninfo_to_dict(USERS[user])["user"]


def check(name, good, extra=""):
    (passed if good else failed).append(name)
    shown = f"  {extra}" if extra and not good else ""
    print(("过  " if good else "没过 ") + name + shown)  # noqa: T201


class Tx:
    """一个事务。写明团队、口令，或者看全部。"""

    def __init__(self, c, team=None, all_=False, token=None):
        self.c, self.team, self.all_, self.token = c, team, all_, token

    def __enter__(self):
        self.t = self.c.transaction()
        self.t.__enter__()
        if self.all_:
            self.c.execute("select set_config('role','eqe_g_all',true)")
        if self.team:
            self.c.execute("select set_config('app.team_id',%s,true)", (str(self.team),))
        if self.token:
            self.c.execute("select set_config('app.send_token',%s,true)", (self.token,))
        return self.c

    def __exit__(self, *a):
        return self.t.__exit__(*a)


def fails(name, c, team, sql, args=(), want="", token=None):
    """这一句必须被拒，而且报的错里要有 want 这几个字：为别的原因报错不算。"""
    try:
        with Tx(c, team, token=token) as k:
            k.execute(sql, args)
        check(name, False, "居然成功了")
    except psycopg.Error as e:
        check(name, want in str(e), str(e).splitlines()[0])


def one(c, team, sql, args=(), token=None):
    """第一行第一列；没有返回的，是改了几行。"""
    with Tx(c, team, token=token) as k:
        r = k.execute(sql, args)
        if r.description is None:
            return r.rowcount
        row = r.fetchone()
        return row[0] if row else None


def rows(c, team, sql, args=()):
    with Tx(c, team) as k:
        return k.execute(sql, args).fetchall()


owner, web, worker, col, put, watch = (
    conn(x) for x in ("owner", "web", "worker", "collector", "apply", "watch")
)
boss = conn("admin")


def pretend(sql, args=()):
    """代替真等时间：关掉触发器改时间，只有管理员做得到。"""
    boss.execute("set session_replication_role=replica")
    boss.execute(sql, args)
    boss.execute("reset session_replication_role")


def together(*jobs: Callable[[], object]):
    """几段一起跑，返回各自的报错（没报错是空）。"""
    out: list[str | None] = [None] * len(jobs)

    def go(i, f):
        try:
            f()
        except Exception as e:  # 程序自己写错了也要报，不然线程悄悄死掉，看着像没报错
            out[i] = str(e).splitlines()[0]

    th = [threading.Thread(target=go, args=(i, f)) for i, f in enumerate(jobs)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    return out


def two_teams():
    """甲、乙两个团队，三家店：1 甲店，2 乙店，3 甲二店。"""
    owner.execute("insert into core.teams(name) values ('甲'),('乙')")
    owner.execute(
        "insert into shops.shops(team_id,platform,name,external_id,status) values (1,'walmart','甲店','W1','active'),(2,'walmart','乙店','W2','active'),(1,'walmart','甲二店','W3','active')"
    )


def products(n=20, title="demo lamp"):
    """1 到 n 号商品，默认邮编都采到过一次。"""
    boss.execute(
        "insert into catalog.products(site,code,title) select 'US','B0'||lpad(g::text,8,'0'),%s||' '||g from generate_series(1,%s) g",
        (title, n),
    )


def bad_values(names):
    """“模块.表.列=值”，分号隔开。写进不在名单里的值，都要被检查约束拦下。那张表里得先有一行。"""
    miss = []
    for v in names.replace("\n", "").split(";"):
        left, val = v.strip().split("=")
        tb, cn = left.rsplit(".", 1)
        also = ", dead_at=now()" if cn == "dead_reason" else ""
        try:
            with boss.transaction():
                boss.execute("set local session_replication_role=replica")  # 不让触发器先拦
                n = boss.execute(
                    f"update {tb} set {cn}=%s{also} where ctid=(select min(ctid) from {tb}) and tableoid=(select min(tableoid::oid) from {tb})",
                    (val,),
                ).rowcount
                miss.append((v, n))
                raise psycopg.Rollback()
        except psycopg.Error as e:
            if "check constraint" not in str(e):
                miss.append((v, str(e)[:60]))
    check(f"每一列写进不在名单里的值，都被拒（{len(names.split(';'))} 个）", miss == [], miss)


def isolated(module):
    """这个模块的团队表逐张试：甲有数据，甲看得到，看全部看得到，乙一行都看不到。"""
    tabs = [
        r[0]
        for r in boss.execute(
            "select c.oid::regclass::text from pg_class c join pg_attribute t on t.attrelid=c.oid and attname='team_id' where c.relnamespace=%s::regnamespace and relkind in ('r','p') and not relispartition order by 1",
            (module,),
        )
    ]
    count = "select count(*) from {} where team_id=1"
    empty = [t for t in tabs if boss.execute(count.format(t)).fetchone()[0] == 0]
    leak = [t for t in tabs if one(web, 2, count.format(t)) > 0]
    blind = [t for t in tabs if one(web, 1, count.format(t)) == 0]
    with Tx(web, all_=True) as k:
        noall = [t for t in tabs if k.execute(count.format(t)).fetchone()[0] == 0]
    check(
        f"{module} 的 {len(tabs)} 张团队表逐张试：甲有数据，甲看得到，看全部看得到，乙一行都看不到",
        bool(tabs) and (empty, leak, blind, noall) == ([], [], [], []),
        (empty, leak, blind, noall),
    )


def rights(module, want, hidden=""):
    """谁能对哪张表哪一列做什么，和写在测试里的这份清单一字不差。

    网页（team）和看全部（all）能读每张表、每个视图，不用写；读不到的写在 hidden 里。
    别的组要读，和写一样，要写明。一行一条：“表(列,列) 组 动作 动作”。
    """
    got = {
        f"{r[0]} {r[1][6:]} {r[2]}"
        for r in boss.execute(
            r"""select c.relname, g.rolname::text, lower(a.privilege_type) from pg_class c, aclexplode(c.relacl) a join pg_roles g on g.oid=a.grantee
                 where c.relnamespace=%(m)s::regnamespace and relkind in ('r','p','v') and not relispartition and g.rolname like 'eqe\_g\_%%'
                union all select c.relname||'('||t.attname||')', g.rolname, lower(a.privilege_type) from pg_class c join pg_attribute t on t.attrelid=c.oid, aclexplode(t.attacl) a join pg_roles g on g.oid=a.grantee
                 where c.relnamespace=%(m)s::regnamespace and not relispartition""",
            {"m": module},
        )
    }
    tables = {
        r[0]
        for r in boss.execute(
            "select relname from pg_class where relnamespace=%s::regnamespace and relkind in ('r','p','v') and not relispartition",
            (module,),
        )
    }
    hide = set(re.split(r"[\s,]+", hidden.strip())) if hidden else set()
    exp = {f"{t} {g} select" for t in tables for g in ("team", "all") if f"{t}:{g}" not in hide}
    for line in filter(None, (x.strip() for x in want.splitlines())):
        m = re.fullmatch(r"(\w+)(?:\(([^)]*)\))? (\w+) (.+)", line)
        cols = [f"({c.strip()})" for c in m[2].split(",")] if m[2] else [""]
        exp |= {f"{m[1]}{c} {m[3]} {p}" for c in cols for p in m[4].split()}
    check(
        f"{module}：谁能读写哪张表哪一列，和清单一字不差",
        got == exp,
        (sorted(got - exp)[:8], sorted(exp - got)[:8]),
    )


def new_uuid():
    return uuid.uuid4()


def done():
    print(f"\n共 {len(passed) + len(failed)} 条，过 {len(passed)}，没过 {len(failed)}")  # noqa: T201
    sys.exit(bool(failed))
