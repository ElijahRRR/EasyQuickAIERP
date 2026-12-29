"""数据库连接。全项目只有这里能开连接、开事务。

开事务必须说明范围，没有“不带范围”的写法：

    with db.tx(db.team(5)) as conn: ...        # 只看得到、只能写团队 5
    with db.tx(db.all_teams()) as conn: ...    # 看得到全部团队，一行都写不了

范围用 set_config(..., is_local => true) 写进这个事务，数据库的行级权限按它判断。
事务结束就没了，不会带进连接池里的下一个请求。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from server.core.settings import get_settings

type Conn = psycopg.Connection[DictRow]

SEARCH_PATH = "app,shared,jobs,public"
CONNECT_KWARGS: dict[str, Any] = {
    "options": f"-c search_path={SEARCH_PATH} -c timezone=UTC",
    "application_name": "eqe",
}

_pool: ConnectionPool[Conn] | None = None


@dataclass(frozen=True)
class Scope:
    team_id: int | None = None
    all_teams: bool = False
    #: 登录这一步还不知道是哪个团队，只有 core/auth 用
    auth: bool = False


def team(team_id: int) -> Scope:
    return Scope(team_id=team_id)


def all_teams() -> Scope:
    return Scope(all_teams=True)


def open_pool(max_size: int = 20) -> None:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            get_settings().database_url.get_secret_value(),
            min_size=1,
            max_size=max_size,
            kwargs={**CONNECT_KWARGS, "row_factory": dict_row},
            open=True,
        )


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def tx(scope: Scope) -> Iterator[Conn]:
    """开一个事务。里面出错就全部退回。"""
    open_pool()
    assert _pool is not None
    with _pool.connection() as conn, conn.transaction():
        conn.execute(
            "select set_config('app.team_id', %s, true),"
            "       set_config('app.all_teams', %s, true),"
            "       set_config('app.auth', %s, true)",
            (
                "" if scope.team_id is None else str(scope.team_id),
                "on" if scope.all_teams else "",
                "on" if scope.auth else "",
            ),
        )
        yield conn
