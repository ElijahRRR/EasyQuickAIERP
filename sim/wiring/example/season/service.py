"""算当季。"""

from sim.wiring.core.db import Conn


def mark(conn: Conn, team_id: int, ids: list[int]) -> dict[int, int]:
    """记下来，返回每个商品当不当季。重做一遍结果一样。没采到库存的不判。"""
    rows = conn.execute(
        "insert into season.marks as m (team_id, product_id, hot)"
        " select %s, product_id, stock < 5 from catalog.pub_offers"
        " where product_id = any(%s) and stock is not null order by product_id"
        " on conflict (team_id, product_id) do update set hot = excluded.hot"
        " returning product_id, hot",
        (team_id, ids),
    )
    return {r["product_id"]: int(r["hot"]) for r in rows}


def hot(conn: Conn, team_id: int, product_id: int) -> bool | None:
    row = conn.execute(
        "select hot from season.marks where team_id = %s and product_id = %s", (team_id, product_id)
    ).fetchone()
    return row["hot"] if row else None
