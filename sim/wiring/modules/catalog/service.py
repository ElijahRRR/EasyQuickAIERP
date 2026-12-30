"""读商品。"""

from typing import Any

from sim.wiring.core.db import Conn


def titles(conn: Conn, ids: list[int]) -> dict[int, str | None]:
    """一次取一页的标题。"""
    rows = conn.execute("select id, title from catalog.products where id = any(%s)", (ids,))
    return {r["id"]: r["title"] for r in rows}


def product(conn: Conn, product_id: int) -> dict[str, Any] | None:
    return conn.execute(
        "select product_id, code, title, price_cents, stock from catalog.pub_offers"
        " where product_id = %s",
        (product_id,),
    ).fetchone()
