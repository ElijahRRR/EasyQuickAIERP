"""读在线商品。"""

from typing import Any

from server.core.db import Conn


def counts(conn: Conn, shop_ids: list[int]) -> dict[int, dict[str, Any]]:
    """每家店在卖几个，其中几个不知道货源。"""
    rows = conn.execute(
        "select shop_id, count(*) filter (where published = 'PUBLISHED') as live,"
        " count(*) as total, count(*) filter (where source_kind = 'unknown') as unknown"
        " from listings where shop_id = any(%s) and missing_since is null group by shop_id",
        (shop_ids,),
    )
    return {r["shop_id"]: r for r in rows}


def sources(conn: Conn, shop_id: int, skus: list[str]) -> dict[str, str]:
    """{SKU: 亚马逊 ASIN}。不知道货源的不在里面。"""
    rows = conn.execute(
        "select sku, source_asin from listings"
        " where shop_id = %s and sku = any(%s) and source_asin is not null",
        (shop_id, skus),
    )
    return {r["sku"]: r["source_asin"] for r in rows}
