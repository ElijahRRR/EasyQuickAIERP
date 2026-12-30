"""在线商品和库存。搬自 WalmartAPI-Contral 的 api/items.py 和 api/inventory.py。"""

import html
import json
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from server.platforms.errors import OddReply, PlatformFault
from server.platforms.walmart.client import Walmart
from server.platforms.walmart.values import as_dict, as_list, money, text, whole

logger = logging.getLogger(__name__)

#: 一次查询最多翻到第一万个，是官方写明的
MAX_OFFSET = 10_000
_PAGE = 1000
LIFECYCLES = ("ACTIVE", "RETIRED", "ARCHIVED")
PUBLISHED = (
    "PUBLISHED",
    "UNPUBLISHED",
    "SYSTEM_PROBLEM",
    "IN_PROGRESS",
    "STAGE",
    "READY_TO_PUBLISH",
)
_TAG = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class Item:
    sku: str
    wpid: str | None
    upc: str | None
    gtin: str | None
    title: str | None
    shelf: str | None
    product_type: str | None
    price: Decimal | None
    currency: str | None
    published: str | None
    lifecycle: str | None
    #: 沃尔玛说的没上架原因，一条一个
    reasons: list[str]


@dataclass(frozen=True)
class ItemPage:
    items: list[Item]
    #: 整家店一共多少个，只有第一页知道
    total: int | None


class _Expired(Exception):
    """翻页位置过期了，要从头来。"""


def pages(shop: Walmart) -> Iterator[ItemPage]:
    """整家店的在线商品，一页一页给。同一个 SKU 可能出现两次，存的时候“有就更新”。

    先不带条件查，每分钟能查 300 次；一共超过一万个，才按生命周期、再按发布状态拆开查。
    已经退役的要单独再查一遍，不带条件时沃尔玛不一定给全。
    """
    done: set[tuple[str | None, str | None]] = set()

    def walk(lifecycle: str | None, published: str | None) -> Iterator[ItemPage]:
        if (lifecycle, published) in done:
            return
        done.add((lifecycle, published))
        can_split = lifecycle is None or published is None
        for page in _again(lambda: _query(shop, lifecycle, published)):
            yield page
            if page.total is not None and page.total > MAX_OFFSET:
                if not can_split:
                    raise OddReply(f"{lifecycle}/{published} 超过一万个，拆不下去了")
                for a, b in (
                    [(x, published) for x in LIFECYCLES]
                    if lifecycle is None
                    else [(lifecycle, x) for x in PUBLISHED]
                ):
                    yield from walk(a, b)
                return

    yield from walk(None, None)
    yield from walk("RETIRED", None)


def _query(shop: Walmart, lifecycle: str | None, published: str | None) -> Iterator[ItemPage]:
    cursor, offset = "*", 0
    params: dict[str, Any] = {"limit": _PAGE}
    if lifecycle:
        params["lifecycleStatus"] = lifecycle
    if published:
        params["publishedStatus"] = published
    bucket = "items.list" if lifecycle or published else "items.list_nofilter"
    while True:
        r = shop.get(
            "/v3/items", bucket=bucket, params={**params, "offset": offset, "nextCursor": cursor}
        )
        first = cursor == "*"
        if r.status == 404:  # 一个都没有
            yield ItemPage([], 0 if first else None)
            return
        if r.status == 400 and not first:
            raise _Expired
        if r.status != 200:
            raise PlatformFault(r.status)
        body = as_dict(r.data)
        total = whole(body.get("totalItems"))
        if total is None:
            raise OddReply("商品列表里没有总数")
        rows = as_list(body.get("ItemResponse"))
        if first:
            cursor = str(body.get("nextCursor") or cursor)
        yield ItemPage([i for i in map(parse, rows) if i], total if first else None)
        offset += len(rows)
        if not rows or offset >= total or offset >= MAX_OFFSET:
            return


def stock_pages(shop: Walmart) -> Iterator[dict[str, dict[str, int]]]:
    """库存，一页一页给：{SKU: {仓库: 可卖数量}}。读不到的 SKU 不在里面，不写成 0。"""
    return _again(lambda: _stock(shop))


def _stock(shop: Walmart) -> Iterator[dict[str, dict[str, int]]]:
    cursor = ""
    while True:
        params: dict[str, Any] = {"limit": 50}
        if cursor:
            params["nextCursor"] = cursor
        r = shop.get("/v3/inventories", bucket="inventory.list", params=params)
        if r.status == 404:
            return
        if r.status == 400 and cursor:
            raise _Expired
        if r.status != 200:
            raise PlatformFault(r.status)
        body = as_dict(r.data)
        found: dict[str, dict[str, int]] = {}
        for entry in map(as_dict, as_list(as_dict(body.get("elements")).get("inventories"))):
            sku, nodes = text(entry.get("sku")), _nodes(entry)
            if sku and nodes:
                found[sku] = nodes
        yield found
        # 有没有下一页只看这个，不看这一页有几条：中间的页也可能不满
        cursor = str(as_dict(body.get("meta")).get("nextCursor") or "")
        if not cursor:
            return


def _nodes(entry: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for n in map(as_dict, as_list(entry.get("nodes"))):
        qty = n.get("availToSellQty")
        amount = whole(qty.get("amount") if isinstance(qty, dict) else qty)
        code = text(n.get("shipNode"))
        if amount is not None and code:
            out[code] = out.get(code, 0) + amount
    return out


def _again[T](start: Callable[[], Iterator[T]]) -> Iterator[T]:
    """翻页位置过期就从头再来一次，只来一次。已经给出去的页会再给一遍，存的时候不受影响。"""
    try:
        yield from start()
        return
    except _Expired:
        logger.info("翻页位置过期，从头再来一次")
    try:
        yield from start()
    except _Expired as e:
        raise PlatformFault(400) from e


def parse(raw: Any) -> Item | None:
    i = as_dict(raw)
    sku = text(i.get("sku"))
    if sku is None:
        return None
    price = as_dict(i.get("price"))
    reasons = i.get("unpublishedReasons")
    if isinstance(reasons, dict):
        reasons = reasons.get("reason")
    return Item(
        sku=sku,
        wpid=text(i.get("wpid")),
        upc=text(i.get("upc")),
        gtin=text(i.get("gtin")),
        title=_plain(i.get("productName")),
        shelf=_shelf(i.get("shelf")),
        product_type=text(i.get("productType")),
        price=money(price.get("amount")),
        currency=text(price.get("currency") or price.get("unit")),
        published=text(i.get("publishedStatus")),
        lifecycle=text(i.get("lifecycleStatus")),
        reasons=[r for r in (_plain(x) for x in as_list(reasons)) if r],
    )


def _plain(v: Any) -> str | None:
    return text(html.unescape(_TAG.sub("", str(v)))) if v is not None else None


def _shelf(v: Any) -> str | None:
    """'["Home","Decor"]' 变成 'Home > Decor'。"""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return text(v)
    return " > ".join(map(str, v)) or None if isinstance(v, list) else None
