"""读店铺。"""

from typing import Any

from sim.wiring.core.db import Conn


def active(conn: Conn) -> list[dict[str, Any]]:
    """在用的店，一行一家。定时按店排任务用它，要用“看全部团队”的事务。"""
    return conn.execute(
        "select team_id, id as shop_id, platform from shops.shops"
        " where status = 'active' order by id"
    ).fetchall()


def platform(conn: Conn, team_id: int, shop_id: int) -> str:
    row = conn.execute(
        "select platform from shops.shops where team_id = %s and id = %s", (team_id, shop_id)
    ).fetchone()
    assert row is not None
    return str(row["platform"])


def platforms(conn: Conn) -> list[dict[str, Any]]:
    return conn.execute("select code, label from shops.platforms order by code").fetchall()


def listing(conn: Conn, team_id: int, shop_id: int | None = None) -> list[dict[str, Any]]:
    return conn.execute(
        "select id, name, status, link_checked_at is not null as link_checked from shops.shops"
        " where team_id = %(team)s and (%(id)s::bigint is null or id = %(id)s) order by id",
        {"team": team_id, "id": shop_id},
    ).fetchall()
