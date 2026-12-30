"""命令行：建库、改表、建团队和账号、启动。平时用 ./dev，它调这里。"""

import argparse
import getpass
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet
from psycopg import sql

from server.core.settings import DATA_DIR, get_settings

ROOT = Path(__file__).resolve().parents[1]


def create_database(admin: psycopg.Connection, name: str, owner: str, app: str) -> None:
    """建一个库和它的两个账号：<库名>_owner 建表，<库名>_app 跑程序。owner、app 是密码。

    权限和团队隔离都给 eqe_app 这个组，程序账号是组里的一员，绕不过隔离。
    每个库各有各的账号：账号是整个 PostgreSQL 共用的，演示和测试不能改到真库的密码。
    """
    if not admin.execute("select 1 from pg_roles where rolname = 'eqe_app'").fetchone():
        admin.execute("create role eqe_app nologin")
    for role, password, extra in (
        (f"{name}_owner", owner, "bypassrls"),
        (f"{name}_app", app, "nobypassrls in role eqe_app"),
    ):
        admin.execute(
            sql.SQL(
                f"create role {{}} login nosuperuser nocreaterole nocreatedb {extra} password {{}}"
            ).format(sql.Identifier(role), sql.Literal(password))
        )
    admin.execute(
        sql.SQL("create database {} owner {}").format(
            sql.Identifier(name), sql.Identifier(f"{name}_owner")
        )
    )


def drop_database(admin: psycopg.Connection, name: str) -> None:
    """只给演示和测试用。"""
    admin.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name)))
    for role in (f"{name}_owner", f"{name}_app"):
        admin.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(role)))


def setup(admin_url: str, name: str) -> None:
    """第一次用：建账号和库，生成密钥，写进 .env。已经有 .env 就不动它。"""
    env = DATA_DIR / ".env"
    if env.exists():
        print(f"{env} 已经有了，不重新生成")
        return
    owner, app = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    with psycopg.connect(admin_url, autocommit=True) as admin:
        if admin.execute("select 1 from pg_database where datname = %s", (name,)).fetchone():
            sys.exit(f"数据库 {name} 已经在了，但是没找到 {env}。先把原来的 .env 放回去")
        create_database(admin, name, owner, app)
        port = admin.info.port
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    env.touch(mode=0o600)
    env.write_text(
        f"EQE_DATABASE_URL=postgresql://{name}_app:{app}@127.0.0.1:{port}/{name}\n"
        f"EQE_OWNER_DATABASE_URL=postgresql://{name}_owner:{owner}@127.0.0.1:{port}/{name}\n"
        f"EQE_SECRET_KEY={Fernet.generate_key().decode()}\n"
    )
    print(f"密钥写进了 {env}，只有你能读。请另外备份一份，丢了就要重新填所有店铺的凭证")


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("version_locations", str(ROOT / "migrations" / "versions"))
    command.upgrade(config, "head")


def _owner() -> psycopg.Connection:
    return psycopg.connect(
        get_settings().owner_database_url.get_secret_value(),
        options="-c search_path=app,shared,jobs,public",
    )


def add_team(name: str) -> int:
    with _owner() as conn:
        row = conn.execute(
            "insert into teams (name) values (%s)"
            " on conflict (name) do update set name = excluded.name returning id",
            (name,),
        ).fetchone()
    assert row is not None
    return int(row[0])


def add_user(
    email: str, name: str, password: str, *, team_id: int | None = None, role: str | None = None
) -> int:
    """不给团队就是超级用户。"""
    from server.core.auth import hash_password

    with _owner() as conn:
        row = conn.execute(
            "insert into users (email, name, password_hash, is_superuser, team_id, role)"
            " values (%s, %s, %s, %s, %s, %s) returning id",
            (email.lower(), name, hash_password(password), team_id is None, team_id, role),
        ).fetchone()
    assert row is not None
    return int(row[0])


def serve(port: int) -> None:
    """接口和后台两个进程一起开，关掉一个就都关掉。"""
    children = [
        subprocess.Popen(  # noqa: S603  # 命令是写死的
            [
                sys.executable,
                "-m",
                "uvicorn",
                "server.app:app",
                "--port",
                str(port),
                "--no-access-log",
            ],
            cwd=ROOT,
        ),
        subprocess.Popen([sys.executable, "-m", "server.jobs.worker"], cwd=ROOT),
    ]
    # 关终端窗口、关机时收到的是 SIGTERM，也要把两个进程一起带走
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    print(f"打开 http://localhost:{port} 。按 Ctrl+C 停止")
    try:
        while all(c.poll() is None for c in children):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for c in children:
            if c.poll() is None:
                c.send_signal(signal.SIGTERM)
        for c in children:
            c.wait(timeout=30)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="server.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="建账号和库，生成密钥")
    p.add_argument("--admin-url", default="postgresql:///postgres")
    p.add_argument("--name", default="eqe_dev")
    sub.add_parser("migrate", help="把表改到最新")
    p = sub.add_parser("start", help="启动接口和后台")
    p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("add-team")
    p.add_argument("name")
    p = sub.add_parser("add-user", help="不写 --team 就是超级用户")
    p.add_argument("email")
    p.add_argument("name")
    p.add_argument("--team", type=int)
    p.add_argument("--role", choices=["admin", "member"])
    args = parser.parse_args(argv)

    if args.command == "setup":
        setup(args.admin_url, args.name)
    elif args.command == "migrate":
        migrate()
    elif args.command == "start":
        migrate()
        serve(args.port)
    elif args.command == "add-team":
        print(add_team(args.name))
    elif args.command == "add-user":
        if (args.team is None) != (args.role is None):
            sys.exit("--team 和 --role 要一起写")
        password = getpass.getpass("密码（至少 10 位）：")
        if len(password) < 10:
            sys.exit("密码太短，至少 10 位")
        add_user(args.email, args.name, password, team_id=args.team, role=args.role)
        print("账号建好了")


if __name__ == "__main__":
    main()
