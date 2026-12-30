"""读采集：某个商品送到某个邮编现在什么样、排着的采到哪了。"""

from typing import Any

from server.core.db import Conn

type Pair = tuple[str, str]  # (ASIN, 邮编)


def offers(conn: Conn, pairs: set[Pair]) -> dict[Pair, dict[str, Any]]:
    asins, zips = _split(pairs)
    rows = conn.execute(
        "select o.*, p.title, p.image from product_offers o join products p using (asin)"
        " where (o.asin, o.zip) in (select * from unnest(%s::text[], %s::text[]))",
        (asins, zips),
    )
    return {(r["asin"], r["zip"]): r for r in rows}


def latest(conn: Conn, purpose: str, pairs: set[Pair]) -> dict[Pair, dict[str, Any]]:
    """每个组合最近一次采到什么结果，或者排到哪了。只看自己团队的。"""
    asins, zips = _split(pairs)
    rows = conn.execute(
        "select distinct on (asin, zip) asin, zip, state, reason_code, tries, created_at,"
        " finished_at from collect_items"
        " where purpose = %s and (asin, zip) in (select * from unnest(%s::text[], %s::text[]))"
        " order by asin, zip, id desc",
        (purpose, asins, zips),
    )
    return {(r["asin"], r["zip"]): r for r in rows}


def images(conn: Conn, asins: set[str]) -> dict[str, str | None]:
    rows = conn.execute("select asin, image from products where asin = any(%s)", (list(asins),))
    return {r["asin"]: r["image"] for r in rows}


def _split(pairs: set[Pair]) -> tuple[list[str], list[str]]:
    both = sorted(pairs)
    return [a for a, _ in both], [z for _, z in both]
