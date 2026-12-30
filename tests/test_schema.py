"""目标表结构（docs/plan/schema.sql）：从空库建得起来，规则逐条拦得住。"""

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

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "plan" / "schema.sql"
DB = f"eqe_schema_{os.getpid()}"
GROUPS = ("eqe_g_team", "eqe_g_worker", "eqe_g_all", "eqe_g_collect", "eqe_g_audit")
#: 登录账号和它所在的组。inherit false 不能省，省了“看全部”会自动落到网页账号头上
LOGINS = {
    "owner": [],
    "web": ["eqe_g_team", "eqe_g_all with inherit false, set true"],
    "worker": ["eqe_g_team", "eqe_g_worker", "eqe_g_all with inherit false, set true"],
    "collector": ["eqe_g_collect"],
}


def _url(user: str, password: str) -> str:
    return conninfo.make_conninfo(ADMIN, dbname=DB, user=user, password=password)


@pytest.fixture(scope="module")
def urls() -> Iterator[dict[str, str]]:
    """一个空库，和四个登录账号。组是整个 PostgreSQL 共用的，建了就留着。"""
    password = secrets.token_hex(8)
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        for group in GROUPS:
            if not admin.execute("select 1 from pg_roles where rolname = %s", (group,)).fetchone():
                admin.execute(sql.SQL("create role {} nologin").format(sql.Identifier(group)))
        for name, member_of in LOGINS.items():
            role = sql.Identifier(f"{DB}_{name}")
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
        admin.execute(
            sql.SQL("create database {} owner {}").format(
                sql.Identifier(DB), sql.Identifier(f"{DB}_owner")
            )
        )
    try:
        out = {n: _url(f"{DB}_{n}", password) for n in LOGINS}
        with psycopg.connect(out["owner"], autocommit=True) as conn:
            conn.execute(SCHEMA.read_text(encoding="utf-8"))
        yield {**out, "admin": conninfo.make_conninfo(ADMIN, dbname=DB)}
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            admin.execute(
                sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(DB))
            )
            for name in LOGINS:
                admin.execute(
                    sql.SQL("drop role if exists {}").format(sql.Identifier(f"{DB}_{name}"))
                )


def test_rules(urls: dict[str, str]) -> None:
    done = subprocess.run(  # 命令是写死的
        [sys.executable, "-m", "tests.schema.rules"],
        cwd=ROOT,
        env={**os.environ, **{f"EQE_SCHEMA_{k.upper()}": v for k, v in urls.items()}},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    failed = [line for line in done.stdout.splitlines() if line.startswith("没过")]
    print(done.stdout.splitlines()[-1] if done.stdout else "")  # noqa: T201  pytest -rP 看得到一共几条
    assert done.returncode == 0, "\n".join(failed) or done.stderr[-2000:]
