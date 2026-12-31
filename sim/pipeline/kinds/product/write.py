"""商品页怎么写进库。语句全在 docs/plan/schema/apply.sql，这里只翻译和排次序。"""

import hashlib
import json
from typing import Any

from psycopg.types.json import Jsonb

from sim.pipeline.base import SQL, Conn, Pack, Shout, run

#: 翻译改对了要重放，加一就盖得上旧的
VERSION = 1


def _hash(row: dict[str, Any], names: tuple[str, ...]) -> str | None:
    """有一样这次没看到，就给空，留着上一次看全了的。

    拿缺了一样的去算，这次少一样、下次又有了，一个字没变也会被当成变了两次，重新审核两次。
    """
    if any(row.get(n) is None for n in names):
        return None
    return hashlib.md5(  # 只用来看变没变
        json.dumps([row[n] for n in names]).encode(), usedforsecurity=False
    ).hexdigest()


def translate(item: dict[str, Any]) -> dict[str, Any]:
    if item["outcome"] != "ok":
        return item
    row = dict(item)
    if brand := row.get("brand"):
        row["brand_key"] = " ".join(brand.lower().split())
    review = ("title", "brand", "manufacturer", "category_id", "bullets", "description")
    row["review_hash"] = _hash(row, review)
    row["content_hash"] = _hash(row, (*review, "specs", "images", "category_path"))
    return row


def write(pack: Pack, items: list[dict[str, Any]], ver: int) -> list[Shout]:
    given = {
        "rows": Jsonb([translate(i) for i in items]),
        "site": pack.site,
        "team": pack.team_id,
        "ver": ver,
    }
    products, details = run(pack, "products", given), run(pack, "details", given)
    run(pack, "rank_roots", given)
    run(pack, "signals", given)
    offers = run(pack, "offers_seen", given) + run(pack, "offers_tried", given)
    run(pack, "obs", given)
    # 资料变没变看三处。一直没有描述的商品，指纹一直是空，它的卖点变了只有长资料那一条看得出来
    told = {p["product_id"] for p in products if p["changed"] or p["review_changed"]}
    told |= {d["product_id"] for d in details if d["changed"]}
    return [
        ("catalog.offers_changed", [o["product_id"] for o in offers if o["changed"]]),
        ("catalog.content_changed", sorted(told)),
    ]


def not_got(pack: Pack, rows: list[dict[str, Any]]) -> None:
    """没有回音、整份解不开、写不进去的：商品页的没有别处要记，进度那一条管着。"""


def fresh(conn: Conn, given: dict[str, Any]) -> dict[str, Any]:
    """排队前问：哪几个刚采过、要的几样都有，直接用。返回编号和几点采的。"""
    return {r["code"]: r["seen_at"] for r in conn.execute(SQL["reuse"], given)}
