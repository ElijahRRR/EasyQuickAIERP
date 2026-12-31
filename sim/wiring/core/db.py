"""数据库连接。只有这里能开连接、开事务。

一个进程用哪个账号，启动时定好。网页和后台用 team，写入者用 apply，采集接口用 collect。
search_path 里只有 jobs，那里面只有队列自己的东西。业务的表不写全“模块.表”，当场就报没有这张表。
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg import sql
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

type Conn = psycopg.Connection[DictRow]
type Account = Literal["team", "apply", "collect"]

CONNECT: dict[str, Any] = {"options": "-c search_path=jobs -c timezone=UTC -c lock_timeout=20s"}

_pools: dict[str, ConnectionPool[Conn]] = {}
_all_role = ""


@dataclass(frozen=True)
class Scope:
    team_id: int | None = None
    all_teams: bool = False


def team(team_id: int) -> Scope:
    return Scope(team_id=team_id)


def all_teams() -> Scope:
    """看得到全部团队，一行都写不了。"""
    return Scope(all_teams=True)


def shared() -> Scope:
    """只碰大家共用的表。团队的表一行都看不到。"""
    return Scope()


def open_pools(urls: Mapping[Account, str], all_role: str, max_size: int = 40) -> None:
    global _all_role
    _all_role = all_role
    for account, url in urls.items():
        _pools[account] = ConnectionPool(
            url,
            min_size=0,
            max_size=max_size,
            kwargs={**CONNECT, "row_factory": dict_row},
            open=True,
        )


def close_pools() -> None:
    while _pools:
        _pools.popitem()[1].close()


@contextmanager
def tx(scope: Scope, account: Account = "team") -> Iterator[Conn]:
    """开一个事务。里面出错就全部退回。"""
    with _pools[account].connection() as conn, conn.transaction():
        if scope.all_teams:
            conn.execute(sql.SQL("set local role {}").format(sql.Identifier(_all_role)))
        conn.execute(
            "select set_config('app.team_id', %s, true)",
            ("" if scope.team_id is None else str(scope.team_id),),
        )
        yield conn
