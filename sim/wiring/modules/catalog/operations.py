"""写商品。只有写入者会走到这里。"""

from typing import Any

from psycopg.types.json import Jsonb

from sim.wiring.core import events
from sim.wiring.core.db import Conn


def apply_offers(conn: Conn, body: list[dict[str, Any]]) -> None:
    """收件箱里的一份 offer。新旧只比（采到时间，解析版本），晚到的旧结果不盖新的。"""
    rows = Jsonb(body)
    conn.execute(
        "insert into catalog.products (code, title)"
        " select r.code, r.title from jsonb_to_recordset(%s) as r(code text, title text)"
        " order by r.code on conflict (code) do nothing",
        (rows,),
    )
    changed = conn.execute(
        "insert into catalog.offers as o (product_id, price_cents, stock, seen_at, parser)"
        " select p.id, r.price_cents, r.stock, r.seen_at, r.parser from jsonb_to_recordset(%s)"
        " as r(code text, price_cents integer, stock integer, seen_at timestamptz, parser integer)"
        " join catalog.products p on p.code = r.code order by p.id"
        " on conflict (product_id) do update set price_cents = excluded.price_cents,"
        " stock = excluded.stock, seen_at = excluded.seen_at, parser = excluded.parser"
        " where (o.seen_at, o.parser) < (excluded.seen_at, excluded.parser) returning product_id",
        (rows,),
    ).fetchall()
    events.emit(
        conn, "catalog.offers_changed", team_id=None, ids=[r["product_id"] for r in changed]
    )
