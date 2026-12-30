"""评分页怎么写进库。只写 catalog.product_signals，不碰报价和资料。"""

from typing import Any

from psycopg.types.json import Jsonb

from sim.pipeline.base import Conn, Pack, Shout

VERSION = 1


def write(pack: Pack, items: list[dict[str, Any]], ver: int) -> list[Shout]:
    given = {"rows": Jsonb(items), "site": pack.site, "ver": ver}
    with pack.spent.of("ratings"):
        # 旧的盖不了新的，由表上的触发器拦
        pack.conn.execute(
            "insert into catalog.product_signals as g"
            " (product_id, rating, reviews, seen_at, parser_ver)"
            " select p.id, x.rating, x.reviews, x.at, %(ver)s"
            " from jsonb_to_recordset(%(rows)s) as x(key text, at timestamptz, outcome text,"
            " rating numeric, reviews integer)"
            " join catalog.products p on p.site = %(site)s and p.code = x.key"
            " where x.outcome = 'ok' and num_nonnulls(x.rating, x.reviews) > 0 order by p.id"
            " on conflict (product_id) do update set rating = coalesce(excluded.rating, g.rating),"
            " reviews = coalesce(excluded.reviews, g.reviews), seen_at = excluded.seen_at,"
            " parser_ver = excluded.parser_ver",
            given,
        )
    return []


def not_got(pack: Pack, rows: list[dict[str, Any]]) -> None:
    """没有别处要记。"""


def fresh(conn: Conn, given: dict[str, Any]) -> dict[str, Any]:
    rows = conn.execute(
        "select p.code, g.seen_at from collect.pub_purposes u, catalog.pub_products p"
        " join catalog.product_signals g on g.product_id = p.id"
        " where u.purpose = %(purpose)s and p.site = %(site)s and p.code = any(%(codes)s)"
        " and num_nulls(g.rating, g.reviews) = 0 and g.seen_at >= now() - u.max_age",
        given,
    )
    return {r["code"]: r["seen_at"] for r in rows}
