"""操作记录，和“同一个请求只做一次”。都要在改数据的那个事务里调。"""

from typing import Any

from psycopg.types.json import Jsonb

from server.core.actor import Actor
from server.core.db import Conn


def record(
    conn: Conn,
    actor: Actor,
    *,
    team_id: int,
    action: str,
    target: tuple[str, int],
    summary: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    """记一笔。before、after 里不许放密钥，也不许放买家的姓名、电话、地址。"""
    conn.execute(
        "insert into operations (team_id, actor_id, actor_name, action, target_type, target_id,"
        " summary, before, after, request_id) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            team_id,
            actor.user_id,
            actor.name,
            action,
            target[0],
            target[1],
            summary,
            Jsonb(before) if before is not None else None,
            Jsonb(after) if after is not None else None,
            request_id,
        ),
    )


def history(conn: Conn, target: tuple[str, int], limit: int = 50) -> list[dict[str, Any]]:
    return conn.execute(
        "select created_at as at, actor_name as who, summary as what from operations"
        " where target_type = %s and target_id = %s order by id desc limit %s",
        (*target, limit),
    ).fetchall()


class Once:
    """同一个人、同一个动作、同一个 request_id，只做一次。

        once = Once(conn, actor, "shops.enable", request_id, team_id)
        if once.repeated:
            return once.result
        ...做事...
        return once.finish({"runs": [1, 2]})

    两个一样的请求同时来：第二个会等第一个提交，然后拿到第一个的结果。
    """

    def __init__(
        self, conn: Conn, actor: Actor, action: str, request_id: str, team_id: int
    ) -> None:
        self._conn = conn
        self._key = (actor.user_id, action, request_id)
        self.result: Any = None
        added = conn.execute(
            "insert into request_keys (actor_id, action, request_id, team_id)"
            " values (%s, %s, %s, %s) on conflict do nothing returning 1",
            (*self._key, team_id),
        ).fetchone()
        self.repeated = added is None
        if self.repeated:
            row = conn.execute(
                "select result from request_keys"
                " where actor_id = %s and action = %s and request_id = %s",
                self._key,
            ).fetchone()
            self.result = row["result"] if row else None

    def finish[T](self, result: T) -> T:
        self._conn.execute(
            "update request_keys set result = %s"
            " where actor_id = %s and action = %s and request_id = %s",
            (Jsonb(result), *self._key),
        )
        return result
