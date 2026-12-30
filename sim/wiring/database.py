"""小样自己的测试库：建库、建账号、跑迁移、删掉。正式系统用 server/cli.py 和 Alembic，不用这个。"""

import re
from pathlib import Path

import psycopg
from procrastinate.schema import SchemaManager
from psycopg import sql

from sim.wiring.core.db import Account

MIGRATIONS = Path(__file__).parent / "migrations"
ACCOUNTS: tuple[Account, ...] = ("team", "apply", "collect")


def create(
    admin_url: str, name: str, migrations: Path = MIGRATIONS
) -> tuple[dict[Account, str], str]:
    """返回三个账号的地址，和“看全部团队”那个角色的名字。"""
    with psycopg.connect(admin_url, autocommit=True) as admin:
        for g in (*ACCOUNTS, "all"):
            login = "nologin" if g == "all" else "login password 'demo'"
            admin.execute(
                sql.SQL("create role {} nosuperuser nobypassrls " + login).format(
                    sql.Identifier(f"{name}_{g}")
                )
            )
        admin.execute(
            sql.SQL("grant {} to {} with inherit false, set true").format(
                sql.Identifier(f"{name}_all"), sql.Identifier(f"{name}_team")
            )
        )
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    with psycopg.connect(at(admin_url, name)) as owner:
        owner.execute("create schema jobs")
        owner.execute("set local search_path = jobs")
        owner.execute(SchemaManager.get_schema())
        owner.execute("set local search_path = ''")
        for file in sorted(migrations.glob("*.sql")):
            owner.execute(file.read_text().replace("eqe_g_", f"{name}_").encode())
    return {a: at(admin_url, name, f"{name}_{a}") for a in ACCOUNTS}, f"{name}_all"


def at(admin_url: str, name: str, user: str | None = None) -> str:
    info = psycopg.conninfo.conninfo_to_dict(admin_url)
    info["dbname"] = name
    if user:
        info |= {"user": user, "password": "demo"}
    return psycopg.conninfo.make_conninfo("", **info)


def drop(admin_url: str, name: str) -> None:
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(
            sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name))
        )
        for g in (*ACCOUNTS, "all"):
            admin.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(f"{name}_{g}")))


def module_of(migration: Path) -> str:
    """0007_notes_base.sql 归 notes。一个迁移只动一个模块。"""
    m = re.fullmatch(r"\d{4}_([a-z]+)_\w+\.sql", migration.name)
    return m[1] if m else ""
