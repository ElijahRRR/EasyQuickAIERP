"""平台的脾气。每一条都是真接口干过的事。"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from socksio.exceptions import ProtocolError

from server.platforms import errors
from server.platforms.walmart import account, client, items, orders
from server.platforms.walmart.client import Access, Walmart
from tests.fakes import walmart as fakes
from tests.fakes.walmart import FakeShop, FakeWalmart

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def shop(walmart: FakeWalmart) -> FakeShop:
    walmart.shops["c1"] = FakeShop()
    return walmart.shops["c1"]


def connect(proxy: str | None = None, secret: str = "secret-example") -> Walmart:
    return Walmart(Access("c1", secret, proxy))


def test_reads_partner_and_nodes(shop: FakeShop) -> None:
    assert account.partner_id(connect()) == "10000000099"  # 不是旁边的 partnerStoreId
    assert [n.name for n in account.ship_nodes(connect())] == ["默认仓"]


def test_wrong_secret_is_400_and_not_retried(walmart: FakeWalmart, shop: FakeShop) -> None:
    with pytest.raises(errors.KeyRejected):
        account.partner_id(connect(secret="wrong"))
    assert walmart.calls == ["POST /v3/token"]


def test_new_secret_does_not_reuse_old_token(walmart: FakeWalmart, shop: FakeShop) -> None:
    account.partner_id(connect())
    with pytest.raises(errors.KeyRejected):
        account.partner_id(connect(secret="typo"))


def test_empty_node_list_is_a_failure(shop: FakeShop) -> None:
    shop.nodes = []
    with pytest.raises(errors.OddReply):
        account.ship_nodes(connect())


@pytest.mark.parametrize(
    ("proxy", "trouble", "expected"),
    [
        (None, httpx.ConnectError("no route"), errors.Unreachable),
        ("http://p:1", httpx.ConnectError("refused"), errors.ProxyDown),
        ("socks5://p:1", ProtocolError("Malformed reply"), errors.ProxyDown),
        ("http://p:1", httpx.ProxyError("407 Proxy Authentication"), errors.ProxyRejected),
    ],
)
def test_network_trouble_says_who_to_blame(
    walmart: FakeWalmart,
    shop: FakeShop,
    proxy: str | None,
    trouble: Exception,
    expected: type[errors.PlatformError],
) -> None:
    walmart.trouble["/v3/token"] = [trouble]
    with pytest.raises(expected):
        account.partner_id(connect(proxy))
    # 代理连不上，绝不改成直连再试
    assert set(walmart.proxies) == {proxy}


def test_expired_token_is_renewed_once(walmart: FakeWalmart, shop: FakeShop) -> None:
    walmart.trouble["/v3/settings/partnerprofile"] = [(401, {})]
    assert account.partner_id(connect()) == "10000000099"
    assert walmart.calls.count("POST /v3/token") == 2


def test_waits_as_long_as_told(walmart: FakeWalmart, shop: FakeShop) -> None:
    walmart.trouble["/v3/settings/partnerprofile"] = [(429, {"Retry-After": "7"}), (503, {})]
    assert account.partner_id(connect()) == "10000000099"
    assert walmart.slept == [7.0, 2.0]


def test_unlisted_endpoint_is_refused(shop: FakeShop) -> None:
    with pytest.raises(KeyError):
        connect().get("/v3/feeds", bucket="feeds")


def test_rate_limit_waits_per_shop(monkeypatch: pytest.MonkeyPatch, walmart: FakeWalmart) -> None:
    monkeypatch.setitem(client.RATE_LIMITS, "x", (2, 60.0))
    clock = [0.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(client.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    for _ in range(2):
        client.wait_turn("x", "a")
    client.wait_turn("x", "b")  # 别的店不受影响
    assert clock[0] == 0
    client.wait_turn("x", "a")
    assert clock[0] > 60


def test_orders_paging_and_parsing(shop: FakeShop) -> None:
    shop.orders = [fakes.order(f"P{i}", NOW - timedelta(minutes=i + 1)) for i in range(450)]
    pages = list(orders.pages(connect(), NOW - timedelta(days=1), NOW))
    assert [len(p.orders) for p in pages] == [200, 200, 50]
    assert [p.total for p in pages] == [450, None, None]
    first = pages[0].orders[0]
    assert (first.po, first.zip, first.phone) == ("P0", "10001", "5550100")
    assert first.ship_by == NOW - timedelta(minutes=1) + timedelta(days=1)
    line = first.lines[0]
    assert (line.qty, line.amount, line.shipping, line.refund) == (1, Decimal("40.0"), 0, None)


def test_no_orders_is_zero_not_an_error(shop: FakeShop) -> None:
    assert [p.total for p in orders.pages(connect(), NOW - timedelta(days=1), NOW)] == [0]


def test_order_parsing_survives_garbage() -> None:
    raw = fakes.order("P1", NOW, status="Shipped", tracking="1Z1")
    raw["orderDate"] = 907  # 真接口给过，解析出来是 1970 年
    raw["shippingInfo"]["phone"] = "0000000000"
    raw["orderLines"]["orderLine"] = raw["orderLines"]["orderLine"][0]  # 只有一行时不包成列表
    raw["orderLines"]["orderLine"]["charges"] = {}
    o = orders.parse(raw)
    assert o is not None
    assert (o.ordered_at, o.phone, o.ship_by) == (None, None, None)
    assert o.lines[0].amount is None  # 没读到金额不是 0 元
    assert o.lines[0].tracking_no == "1Z1"
    assert orders.parse({**raw, "purchaseOrderId": None}) is None
    late = fakes.order("P2", NOW + timedelta(days=2))
    assert orders.parse(late).ordered_at is None  # type: ignore[union-attr]


def test_items_split_when_over_ten_thousand(walmart: FakeWalmart, shop: FakeShop) -> None:
    shop.items = [fakes.item(f"A{i}") for i in range(9000)]
    shop.items += [fakes.item(f"B{i}", published="UNPUBLISHED") for i in range(3000)]
    shop.items += [fakes.item(f"R{i}", lifecycle="RETIRED") for i in range(10)]
    found = {i.sku for p in items.pages(connect()) for i in p.items}
    assert len(found) == 12010


def test_items_start_over_when_cursor_expires(walmart: FakeWalmart, shop: FakeShop) -> None:
    shop.items = [fakes.item(f"A{i}") for i in range(1500)]
    real = walmart._items
    calls = iter([None, 400])

    def flaky(s: FakeShop, q: dict[str, str]):  # type: ignore[no-untyped-def]
        return (400, {}, None) if next(calls, None) == 400 else real(s, q)

    walmart._items = flaky  # type: ignore[method-assign]
    assert len({i.sku for p in items.pages(connect()) for i in p.items}) == 1500


def test_item_and_stock_parsing(shop: FakeShop) -> None:
    shop.items = [fakes.item("S1", reason="End date passed")]
    one = next(items.pages(connect())).items[0]
    assert (one.title, one.shelf, one.reasons) == (
        "Example & product S1",
        "Home > Decor",
        ["End date passed"],
    )
    shop.stock = {f"S{i}": {"n1": i, "n2": 1} for i in range(60)}
    pages = list(items.stock_pages(connect()))
    assert len(pages) == 2
    assert pages[0]["S3"] == {"n1": 3, "n2": 1}
    # 有仓库但没给数量：是没读到，不是 0
    assert items._nodes({"nodes": [{"shipNode": "n1", "status": "ok"}]}) == {}
