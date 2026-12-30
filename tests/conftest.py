"""每次测试新建一个库。测试连的是程序账号，和真跑时一样，不用管理员。"""

import asyncio
import os
import secrets
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tests.fakes.walmart import FakeWalmart

ADMIN = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
DB = f"eqe_test_{os.getpid()}"

os.environ["EQE_DATA_DIR"] = tempfile.mkdtemp(prefix="eqe-test-")
os.environ["EQE_SECRET_KEY"] = Fernet.generate_key().decode()
PASSWORD = secrets.token_hex(8)


def _url(user: str, password: str) -> str:
    info = psycopg.conninfo.conninfo_to_dict(ADMIN)
    host = info.get("host") or ""
    port = info.get("port") or 5432
    if str(host).startswith("/") or not host:
        return f"postgresql://{user}:{password}@/{DB}?host={host}&port={port}"
    return f"postgresql://{user}:{password}@{host}:{port}/{DB}"


os.environ["EQE_DATABASE_URL"] = _url(f"{DB}_app", PASSWORD)
os.environ["EQE_OWNER_DATABASE_URL"] = _url(f"{DB}_owner", PASSWORD)


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    from server import cli

    with psycopg.connect(ADMIN, autocommit=True) as admin:
        cli.create_database(admin, DB, PASSWORD, PASSWORD)
    cli.migrate()
    yield
    from server.core import db

    db.close_pool()
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        cli.drop_database(admin, DB)


@pytest.fixture
def walmart(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeWalmart]:
    """假的沃尔玛。所有请求都进它，不会连到外面。"""
    from server.platforms.walmart import client

    fake = FakeWalmart()
    client.reset()
    monkeypatch.setattr(client, "build_transport", fake.transport)
    monkeypatch.setattr(client.time, "sleep", fake.slept.append)
    yield fake
    client.reset()


@dataclass
class Team:
    id: int
    admin: TestClient
    member: TestClient


@pytest.fixture
def boss() -> TestClient:
    """超级用户。"""
    return _client(None, None)


@pytest.fixture
def one() -> Team:
    return _team()


@pytest.fixture
def two() -> Team:
    return _team()


def _team() -> Team:
    from server import cli

    team_id = cli.add_team(f"示例团队 {secrets.token_hex(3)}")
    return Team(team_id, _client(team_id, "admin"), _client(team_id, "member"))


def _client(team_id: int | None, role: str | None) -> TestClient:
    from server import cli
    from server.app import app

    email = f"{secrets.token_hex(4)}@example.com"
    cli.add_user(email, "测试员", "test-password", team_id=team_id, role=role)
    c = TestClient(app, headers={"Origin": "http://testserver"})
    assert c.post("/api/sign-in", json={"email": email, "password": "test-password"}).is_success
    return c


@pytest.fixture
def work(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """把排着的后台任务做完。时间表不跑，要测它就直接调。"""
    from server import cli
    from server.core import queue
    from server.jobs import worker

    monkeypatch.setattr(queue.app.periodic_registry, "periodic_tasks", {})

    with cli._owner() as conn:  # 别的测试剩下的不算
        conn.execute("delete from jobs.procrastinate_jobs")

    def all_done() -> None:
        # 一件做完会接着排下一件，可能排到已经收工的那条道上，所以要做到真的没有了
        left = True
        while left:
            asyncio.run(worker.run(wait=False))
            with cli._owner() as conn:
                row = conn.execute(
                    "select exists (select 1 from jobs.procrastinate_jobs where status = 'todo'"
                    " and (scheduled_at is null or scheduled_at <= now()))"
                ).fetchone()
            left = bool(row and row[0])

    return all_done
