"""假的沃尔玛：返回的形状和真的一样，内容全部虚构。

测试里直接接到 httpx 上；演示时当一个小网站开着（./dev demo）。
真接口的怪脾气也照着学：凭证不对回 400、没有订单回 404、翻页位置是一整段地址参数、
列表里有的下单时间是错的、超过一万单直接报错。
"""

import asyncio
import base64
import json
import random
import string
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

import httpx

DAY = timedelta(days=1)


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


@dataclass
class FakeShop:
    secret: str = "secret-example"
    partner_id: str = "10000000099"
    nodes: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {"shipNode": "700000001", "shipNodeName": "默认仓", "nodeType": "PHYSICAL"}
        ]
    )
    orders: list[dict[str, Any]] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    #: SKU -> {仓库: 数量}。不在里面的，库存接口就不返回
    stock: dict[str, dict[str, int]] = field(default_factory=dict)
    #: 列表接口给错时间的 PO，详情接口是对的
    wrong_date: dict[str, datetime] = field(default_factory=dict)
    #: 库存一页几个
    stock_page: int = 50


class FakeWalmart:
    def __init__(self) -> None:
        self.shops: dict[str, FakeShop] = {}
        #: 收到过的请求："GET /v3/orders"
        self.calls: list[str] = []
        self.slept: list[float] = []
        self.proxies: list[str | None] = []
        #: 排在前面的回答，用一个少一个：可以是 (状态码, 头) 或者一个异常
        self.trouble: dict[str, list[tuple[int, dict[str, str]] | Exception]] = {}

    # ── 接到 httpx 上 ──

    def transport(self, proxy: str | None) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.proxies.append(proxy)
            status, headers, body = self.answer(
                request.method,
                request.url.path,
                request.url.query.decode(),
                {k.lower(): v for k, v in request.headers.items()},
            )
            return httpx.Response(status, headers=headers, json=body)

        return httpx.MockTransport(handle)

    # ── 回答 ──

    def answer(
        self, method: str, path: str, query: str, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], Any]:
        self.calls.append(f"{method} {path}")
        if waiting := self.trouble.get(path):
            first = waiting.pop(0)
            if isinstance(first, Exception):
                raise first
            return first[0], first[1], {"error": "fake"}
        if path == "/v3/token":
            login = base64.b64decode(headers["authorization"].removeprefix("Basic ")).decode()
            client_id, _, secret = login.partition(":")
            shop = self.shops.get(client_id)
            if shop is None or shop.secret != secret:
                return 400, {}, {"error": "invalid_client"}  # 真的就是 400，不是 401
            return 200, {}, {"access_token": f"token-{client_id}", "expires_in": 900}
        shop = self.shops.get(headers.get("wm_sec.access_token", "").removeprefix("token-"))
        if shop is None:
            return 401, {}, {"error": "unauthorized"}
        q = {k: v[0] for k, v in parse_qs(query).items()}
        if path == "/v3/settings/partnerprofile":
            partner = {"partnerId": shop.partner_id, "partnerStoreId": "999"}
            return 200, {}, {"partner": partner}
        if path == "/v3/settings/shipping/shipnodes":
            return 200, {}, [{"status": "ACTIVE", **n} for n in shop.nodes]
        if path == "/v3/orders":
            return self._orders(shop, q)
        if path.startswith("/v3/orders/"):
            po = path.rsplit("/", 1)[1]
            found = next((o for o in shop.orders if o["purchaseOrderId"] == po), None)
            return (200, {}, {"order": found}) if found else (404, {}, None)
        if path == "/v3/items":
            return self._items(shop, q)
        if path == "/v3/inventories":
            return self._stock(shop, q)
        return 404, {}, None

    def _orders(self, shop: FakeShop, q: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        start = datetime.fromisoformat(q["createdStartDate"])
        end = datetime.fromisoformat(q["createdEndDate"])
        since = q.get("lastModifiedStartDate")
        rows = [o for o in shop.orders if ms(start) <= o["orderDate"] < ms(end)]
        if since:
            floor = ms(datetime.fromisoformat(since))
            rows = [
                o
                for o in rows
                if max([o["orderDate"], *(x["statusDate"] for x in _lines(o))]) >= floor
            ]
        if not rows:
            return 404, {}, None
        offset, limit = int(q.get("offset", 0)), int(q["limit"])
        page = [self._listed(shop, o) for o in rows[offset : offset + limit]]
        meta: dict[str, Any] = {"totalCount": len(rows), "limit": limit}
        if offset + limit < len(rows):
            keep = "&".join(f"{k}={v}" for k, v in q.items() if k != "offset")
            meta["nextCursor"] = f"?{keep}&offset={offset + limit}"
        return 200, {}, {"list": {"meta": meta, "elements": {"order": page}}}

    @staticmethod
    def _listed(shop: FakeShop, order: dict[str, Any]) -> dict[str, Any]:
        wrong = shop.wrong_date.get(order["purchaseOrderId"])
        return {**order, "orderDate": ms(wrong)} if wrong else order

    def _items(self, shop: FakeShop, q: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        rows = [
            i
            for i in shop.items
            if q.get("lifecycleStatus") in (None, i["lifecycleStatus"])
            and q.get("publishedStatus") in (None, i["publishedStatus"])
        ]
        if not rows:
            return 404, {}, None
        offset = int(q["offset"])
        page = rows[offset : offset + int(q["limit"])]
        return 200, {}, {"ItemResponse": page, "totalItems": len(rows), "nextCursor": "abc"}

    def _stock(self, shop: FakeShop, q: dict[str, str]) -> tuple[int, dict[str, str], Any]:
        rows = list(shop.stock.items())
        at = int(q.get("nextCursor", 0))
        page = [
            {
                "sku": sku,
                "nodes": [
                    {"shipNode": n, "availToSellQty": {"unit": "EACH", "amount": a}}
                    for n, a in nodes.items()
                ],
            }
            for sku, nodes in rows[at : at + shop.stock_page]
        ]
        after = at + shop.stock_page
        meta = {"totalCount": len(rows)} | ({"nextCursor": str(after)} if after < len(rows) else {})
        return 200, {}, {"meta": meta, "elements": {"inventories": page}}


def _lines(o: dict[str, Any]) -> list[dict[str, Any]]:
    lines = o["orderLines"]["orderLine"]
    return lines if isinstance(lines, list) else [lines]


# ── 造数据 ──


def order(
    po: str,
    at: datetime,
    *,
    sku: str = "SKU-1",
    status: str = "Created",
    status_at: datetime | None = None,
    amount: float = 40.0,
    qty: int = 1,
    zip_code: str = "10001",
    line_no: str = "1",
    tracking: str | None = None,
) -> dict[str, Any]:
    state: dict[str, Any] = {"status": status}
    if tracking:
        state["trackingInfo"] = {
            "carrierName": {"carrier": "UPS"},
            "trackingNumber": tracking,
            "shipDateTime": ms(status_at or at),
        }
    shipping: dict[str, Any] = {
        "phone": "5550100",
        "postalAddress": {
            "name": "Sample Buyer",
            "address1": "1 Example St",
            "city": "Example City",
            "state": "NY",
            "postalCode": zip_code,
            "country": "USA",
        },
    }
    if status in ("Created", "Acknowledged"):  # 发货以后沃尔玛就不给预计时间了
        shipping |= {"estimatedShipDate": ms(at + DAY), "estimatedDeliveryDate": ms(at + 6 * DAY)}
    return {
        "purchaseOrderId": po,
        "customerOrderId": f"2{po}",
        "orderDate": ms(at),
        "shippingInfo": shipping,
        "orderLines": {
            "orderLine": [
                {
                    "lineNumber": line_no,
                    "item": {"sku": sku, "productName": f"Example product {sku}"},
                    "orderLineQuantity": {"unitOfMeasurement": "EACH", "amount": str(qty)},
                    "statusDate": ms(status_at or at),
                    "charges": {
                        "charge": [
                            {
                                "chargeType": "PRODUCT",
                                "chargeAmount": {"currency": "USD", "amount": amount},
                            }
                        ]
                    },
                    "orderLineStatuses": {"orderLineStatus": [state]},
                }
            ]
        },
    }


def item(
    sku: str,
    *,
    price: float = 39.0,
    published: str = "PUBLISHED",
    lifecycle: str = "ACTIVE",
    reason: str | None = None,
) -> dict[str, Any]:
    return {
        "sku": sku,
        "wpid": f"W{sku}",
        "upc": "000000000000",
        "productName": f"Example &amp; product <b>{sku}</b>",
        "shelf": json.dumps(["Home", "Decor"]),
        "productType": "Decorative Boxes",
        "price": {"currency": "USD", "amount": price},
        "publishedStatus": published,
        "lifecycleStatus": lifecycle,
        **({"unpublishedReasons": {"reason": [reason]}} if reason else {}),
    }


def demo() -> FakeWalmart:
    """演示用的三家店。每次开都一样。"""
    rng = random.Random(7)  # noqa: S311  # 只是造样例
    fake = FakeWalmart()
    now = datetime.now(UTC)
    names = ["storage box", "wall shelf", "desk lamp", "picture frame", "throw blanket", "door mat"]
    for n, (goods, sales) in enumerate([(128, 36), (2300, 640), (5400, 2100)], start=1):
        shop = FakeShop(
            partner_id=f"1000000010{n}",
            nodes=[
                {"shipNode": f"70000000{n}{k}", "shipNodeName": name, "nodeType": "PHYSICAL"}
                for k, name in enumerate(["默认仓", "示例仓 1"][: 1 if n == 1 else 2], start=1)
            ],
        )
        skus = [
            "".join(rng.choices(string.ascii_uppercase + string.digits, k=12)) for _ in range(goods)
        ]
        for sku in skus:
            bad = rng.random() < 0.04
            i = item(
                sku,
                price=round(rng.uniform(32, 160), 2),
                published="UNPUBLISHED" if bad else "PUBLISHED",
                reason="Your item is unpublished because the end date has passed." if bad else None,
            )
            i["productName"] = f"Example {rng.choice(names)} {sku[:4]}"
            shop.items.append(i)
            if rng.random() > 0.01:
                shop.stock[sku] = {shop.nodes[0]["shipNode"]: rng.choice([0, 1, 3, 5, 5, 5])}
        for k in range(sales):
            at = now - timedelta(days=rng.random() ** 1.5 * 179)
            days = (now - at).days
            status = "Created" if days < 1 else "Shipped" if days < 6 else "Delivered"
            if rng.random() < 0.03:
                status = "Cancelled"
            shipped = status in ("Shipped", "Delivered")
            shop.orders.append(
                order(
                    f"10{n}{k:09d}",
                    at,
                    sku=rng.choice(skus),
                    status=status,
                    status_at=min(now, at + timedelta(days=min(days, 5))),
                    amount=round(rng.uniform(32, 160), 2),
                    zip_code="99950"
                    if k % 29 == 7
                    else rng.choice(["10001", "75001", "98101", "33101"]),
                    tracking=f"1Z999EXAMPLE{k:06d}" if shipped else None,
                )
            )
        shop.orders.sort(key=lambda o: o["orderDate"], reverse=True)
        fake.shops[f"demo-client-{n}"] = shop
    return fake


async def site(scope: Any, receive: Any, send: Any, fake: FakeWalmart) -> None:
    """当成一个小网站开着，给演示用。"""
    if scope["type"] != "http":
        return
    await asyncio.sleep(0.3)  # 真的沃尔玛也不是马上回话，留点时间看进度
    status, headers, body = fake.answer(
        scope["method"],
        scope["path"],
        scope["query_string"].decode(),
        {k.decode().lower(): v.decode() for k, v in scope["headers"]},
    )
    out = [(k.encode(), v.encode()) for k, v in headers.items()]
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), *out],
        }
    )
    await send({"type": "http.response.body", "body": json.dumps(body).encode()})
