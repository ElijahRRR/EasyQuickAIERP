"""读搬砖规则。"""

from typing import Any

from server.core import oplog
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


def get(conn: Conn, rule_id: int) -> tuple[str, dict[str, Any]]:
    """名字和内容。"""
    row = conn.execute("select name, body from haul_rules where id = %s", (rule_id,)).fetchone()
    if row is None:
        raise NotFound("没找到这套搬砖规则")
    return row["name"], row["body"]


def team_of(actor: Actor, rule_id: int) -> int:
    """看不到就是“没找到”，不透露别的团队有没有。"""
    with tx(read_scope(actor)) as conn:
        row = conn.execute("select team_id from haul_rules where id = %s", (rule_id,)).fetchone()
    if row is None:
        raise NotFound("没找到这套搬砖规则")
    return int(row["team_id"])


def history(actor: Actor, rule_id: int) -> list[dict[str, Any]]:
    team_of(actor, rule_id)
    with tx(read_scope(actor)) as conn:
        return oplog.history(conn, ("haul_rule", rule_id))


def users(conn: Conn, rule_id: int) -> int:
    """几家店在用。登记到一半的也算；连已经解绑的也算，因为它们还指着这一套。"""
    row = conn.execute(
        "select count(*) as n from shop_rules where rule_id = %s", (rule_id,)
    ).fetchone()
    assert row is not None
    return int(row["n"])
