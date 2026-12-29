"""订单接口和解析。搬自 WalmartAPI-Contral 的 api/orders.py 和 services/order_lines.py。

官方限制（文档 2026-10-17 的版本）：只给最近 180 天，一次查询最多 10,000 单，超过直接报错。
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from server.platforms.errors import OddReply, PlatformFault
from server.platforms.walmart.client import Walmart
from server.platforms.walmart.values import as_dict, as_list, money, text, when, whole

logger = logging.getLogger(__name__)

HISTORY_DAYS = 180
MAX_PER_QUERY = 10_000
_PAGE = 200
_MAX_PAGES = 500


class TooMany(Exception):
    """这段时间的订单超过一次能查的数，要切短一点。"""


@dataclass(frozen=True)
class OrderLine:
    line_no: str
    sku: str
    title: str | None
    qty: int | None
    #: 沃尔玛的状态原文，比如 Created、Acknowledged、Shipped、Cancelled
    status: str | None
    status_at: datetime | None
    amount: Decimal | None
    shipping: Decimal | None
    refund: Decimal | None
    refund_note: str | None
    cancel_reason: str | None
    carrier: str | None
    tracking_no: str | None
    tracking_url: str | None
    shipped_at: datetime | None
    raw: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class Order:
    po: str
    customer_order_no: str | None
    ordered_at: datetime | None
    ship_by: datetime | None
    deliver_by: datetime | None
    # 收件信息：不进日志
    ship_name: str | None = field(repr=False)
    phone: str | None = field(repr=False)
    address1: str | None = field(repr=False)
    address2: str | None = field(repr=False)
    city: str | None
    state: str | None
    zip: str | None
    country: str | None
    lines: list[OrderLine] = field(repr=False)


@dataclass(frozen=True)
class Page:
    orders: list[Order]
    #: 只有第一页有，是这次查询一共多少单
    total: int | None


def pages(
    shop: Walmart, start: datetime, end: datetime, *, changed_since: datetime | None = None
) -> Iterator[Page]:
    """start 到 end 之间下的单，一页一页给，拿到一页就能先存一页。

    changed_since：只要这个时间以后变过的。这时 start 也必须给，不给的话沃尔玛默认
    只看最近 7 天下的单，老订单的状态变化就漏了。
    订单太多就抛 TooMany，由调用的地方把时间切短。
    """
    window: dict[str, Any] = {
        "limit": _PAGE,
        "createdStartDate": _iso(start),
        "createdEndDate": _iso(end),
    }
    if changed_since:
        window["lastModifiedStartDate"] = _iso(changed_since)
    params: dict[str, Any] | None = window
    tail = ""
    seen: set[str] = set()
    for number in range(1, _MAX_PAGES + 1):
        r = shop.get(f"/v3/orders{tail}", bucket="orders.list", params=params)
        if r.status == 404:  # 这段时间一单都没有
            yield Page([], 0 if number == 1 else None)
            return
        if r.status != 200:
            raise PlatformFault(r.status)
        body = as_dict(as_dict(r.data).get("list"))
        meta = as_dict(body.get("meta"))
        if number == 1:
            total = whole(meta.get("totalCount"))
            if total is None:
                raise OddReply("订单列表里没有总数")
            if total > MAX_PER_QUERY:
                raise TooMany(total)
        raw = as_list(as_dict(body.get("elements")).get("order"))
        yield Page([o for o in map(parse, raw) if o], total if number == 1 else None)
        # 翻页位置是一整段地址参数，带问号，原样接在后面，不能拆开重拼
        tail = str(meta.get("nextCursor") or "")
        params = None
        if not tail or not raw:
            return
        if tail in seen:
            logger.warning("订单翻页位置重复，第 %d 页停下", number)
            return
        seen.add(tail)
    raise OddReply(f"翻了 {_MAX_PAGES} 页还没完")


def one(shop: Walmart, po: str) -> Order | None:
    """一张订单的详情。列表接口给的下单时间约 2% 是错的，以这里的为准。"""
    r = shop.get(
        f"/v3/orders/{po}",
        bucket="orders.get",
        params={"replacementInfo": "true", "productInfo": "false"},
    )
    if r.status == 404:
        return None
    if r.status != 200:
        raise PlatformFault(r.status)
    return parse(as_dict(r.data).get("order"))


def parse(raw: Any) -> Order | None:
    o = as_dict(raw)
    po = text(o.get("purchaseOrderId"))
    if po is None:
        # 没有 PO 就没有身份，存了会让几张不同的订单挤成一张
        logger.warning("有一张订单没有 PO 号，跳过")
        return None
    info = as_dict(o.get("shippingInfo"))
    address = as_dict(info.get("postalAddress"))
    raw_lines = [as_dict(x) for x in as_list(as_dict(o.get("orderLines")).get("orderLine"))]
    done = [as_dict(x.get("fulfillment")) for x in raw_lines]
    return Order(
        po=po,
        customer_order_no=text(o.get("customerOrderId")),
        ordered_at=_ordered_at(o.get("orderDate")),
        ship_by=_first([f.get("estimatedShipDate") for f in done], info.get("estimatedShipDate")),
        deliver_by=_first(
            [f.get("estimatedDeliveryDate") for f in done], info.get("estimatedDeliveryDate")
        ),
        ship_name=text(address.get("name")),
        phone=_phone(info.get("phone")),
        address1=text(address.get("address1")),
        address2=text(address.get("address2")),
        city=text(address.get("city")),
        state=text(address.get("state")),
        zip=text(address.get("postalCode")),
        country=text(address.get("country")),
        lines=[_line(x) for x in raw_lines],
    )


def _line(x: dict[str, Any]) -> OrderLine:
    item = as_dict(x.get("item"))
    states = as_list(as_dict(x.get("orderLineStatuses")).get("orderLineStatus"))
    state = as_dict(states[0]) if states else {}
    track = as_dict(state.get("trackingInfo"))
    carrier = as_dict(track.get("carrierName"))
    amount, shipping = _charges(x.get("charges"))
    refund, note = _refund(x.get("refunds"))
    return OrderLine(
        line_no=text(x.get("lineNumber")) or "",
        sku=text(item.get("sku")) or "",
        title=text(item.get("productName")),
        qty=whole(as_dict(x.get("orderLineQuantity")).get("amount")),
        status=text(state.get("status")),
        status_at=when(x.get("statusDate") or state.get("statusSetDate")),
        amount=amount,
        shipping=shipping,
        refund=refund,
        refund_note=note,
        cancel_reason=text(x.get("cancellationReason")),
        carrier=text(carrier.get("carrier") or carrier.get("otherCarrier")),
        tracking_no=text(track.get("trackingNumber")),
        tracking_url=text(track.get("trackingURL")),
        shipped_at=when(track.get("shipDateTime")),
        raw=x,
    )


def _charges(v: Any) -> tuple[Decimal | None, Decimal | None]:
    """(商品金额, 运费)。商品金额一条都没有就是没读到；运费没有这一项就是 0。"""
    charges = [as_dict(c) for c in as_list(as_dict(v).get("charge"))]
    goods = _sum(charges, "PRODUCT")
    if not charges:
        return None, None
    return goods, _sum(charges, "SHIPPING") or Decimal(0)


def _sum(charges: list[dict[str, Any]], kind: str) -> Decimal | None:
    found = [
        money(as_dict(c.get("chargeAmount")).get("amount"))
        for c in charges
        if c.get("chargeType") == kind
    ]
    known = [a for a in found if a is not None]
    return sum(known, Decimal(0)) if known else None


def _refund(v: Any) -> tuple[Decimal | None, str | None]:
    """没有退款就是空，不写 0。"""
    lines = as_list(as_dict(as_dict(v).get("refundLines")).get("refundLine"))
    if not lines:
        return None, None
    first = as_dict(lines[0])
    amounts = [
        money(as_dict(as_dict(as_dict(c).get("charge")).get("chargeAmount")).get("amount"))
        for c in as_list(as_dict(first.get("refundCharges")).get("refundCharge"))
    ]
    known = [a for a in amounts if a is not None]
    return (sum(known, Decimal(0)) if known else None), text(first.get("refundComment"))


def _ordered_at(v: Any) -> datetime | None:
    at = when(v)
    if at and at > datetime.now(UTC) + timedelta(hours=1):
        return None  # 下单时间不可能在将来
    return at


def _phone(v: Any) -> str | None:
    p = text(v)
    # 平台有时把电话遮成一串 0
    return None if p is None or not p.replace("-", "").strip("0 ()+") else p


def _first(candidates: list[Any], last: Any) -> datetime | None:
    return next((at for at in map(when, [*candidates, last]) if at), None)


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
