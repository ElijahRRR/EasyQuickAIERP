"""改店铺。"""

from sim.wiring.core import events
from sim.wiring.core.db import Conn


def add(conn: Conn, team_id: int, name: str, platform: str = "walmart") -> int:
    row = conn.execute(
        "insert into shops.shops (team_id, name, platform) values (%s, %s, %s) returning id",
        (team_id, name, platform),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def enable(conn: Conn, team_id: int, shop_id: int) -> None:
    """启用。店铺不认识订单和商品，喊一声，谁要接着做谁自己听。"""
    done = conn.execute(
        "update shops.shops set status = 'active'"
        " where team_id = %s and id = %s and status = 'draft' returning id",
        (team_id, shop_id),
    ).fetchone()
    if done:
        events.emit(conn, "shops.enabled", team_id=team_id, ids=[shop_id])
