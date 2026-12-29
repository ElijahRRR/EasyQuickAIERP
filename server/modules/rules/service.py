"""读搬砖规则。"""

from typing import Any

from server.core.actor import Actor
from server.core.db import Conn, tx
from server.core.errors import NotFound
from server.core.permissions import read_scope


def listing(actor: Actor, team_id: int | None = None) -> list[dict[str, Any]]:
    with tx(read_scope(actor, team_id)) as conn:
        return conn.execute(
            "select h.id, h.team_id, h.name, h.body, h.version, h.updated_at,"
            " (select count(*) from shop_rules r join shops s on s.id = r.shop_id"
            "   where r.rule_id = h.id and s.status <> 'closed') as shops"
            " from haul_rules h order by h.name"
        ).fetchall()


def body_of(conn: Conn, rule_id: int) -> dict[str, Any]:
    row = conn.execute("select body from haul_rules where id = %s", (rule_id,)).fetchone()
    if row is None:
        raise NotFound("没找到这套搬砖规则")
    body: dict[str, Any] = row["body"]
    return body
