"""待审订单：从拉单、采价格、机审，到人来定。沃尔玛和采集都是假的，其余是真的。"""

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient

from server.core import db
from server.modules.collect import operations as collect
from server.modules.collect.operations import Found, Result
from server.modules.orders import operations as orders
from tests.conftest import Team
from tests.fakes import walmart as fakes
from tests.fakes.walmart import FakeShop, FakeWalmart
from tests.test_shops import RULE, enabled

NOW = datetime.now(UTC).replace(microsecond=0)
Work = Callable[[], None]
GOOD = Found(
    title="Example product BOX",
    price=D("20.00"),
    shipping=D("0.00"),
    days=3,
    channel="FBA",
    availability="in_stock",
)
RULES = {
    "suppliers": [{"name": "采购方甲", "channel": "FBA", "from": "0", "to": None, "rate": "1"}],
    "zips": ["75001"],
}


def rid() -> dict[str, str]:
    return {"X-Request-Id": secrets.token_hex(8)}


def save_rules(c: TestClient, version: int = 0, **more: Any) -> Any:
    return c.put("/api/order-rules", json={"body": RULES | more, "version": version})


@pytest.fixture
def shop(one: Team, walmart: FakeWalmart, work: Work) -> dict[str, Any]:
    """一家启用了的店。BOX 是在待审的，另外几单不用审：发了货的、取消的、太早的。"""
    fake = FakeShop(partner_id=str(secrets.randbelow(10**11)))
    hour = timedelta(hours=1)
    fake.orders = [
        fakes.order("BOX", NOW - hour, sku="BOX"),
        fakes.order("SENT", NOW - hour, sku="BOX", status="Shipped", tracking="1Z999"),
        fakes.order("CANCELLED", NOW - hour, sku="BOX", status="Cancelled"),
        fakes.order("OLD", NOW - timedelta(days=5), sku="BOX"),
    ]
    walmart.shops["c1"] = fake
    assert save_rules(one.admin).status_code == 204
    s = enabled(one.admin)
    work()
    return s | {"fake": fake}


def rows(c: TestClient, tab: str = "all", **q: Any) -> list[dict[str, Any]]:
    r = c.get("/api/orders/review", params={"tab": tab, **q})
    assert r.status_code == 200, r.text
    return list(r.json()["rows"])


def line(c: TestClient, po: str = "BOX") -> dict[str, Any]:
    return dict(next(o for o in rows(c) if o["po"] == po)["lines"][0])


def fill_source(c: TestClient, work: Work, po: str = "BOX", asin: str = "B0EXAMPLE1") -> None:
    r = c.put(f"/api/order-lines/{line(c, po)['id']}/source", json={"asin": asin})
    assert r.status_code == 204, r.text
    work()


def came_back(team: Team, work: Work, found: Found | None = GOOD, code: str | None = None) -> int:
    """采集进程领走排着的，采完写回来。返回领到几个。"""
    jobs = [j for j in collect.claim("test") if j.team_id == team.id]
    collect.finish(
        [Result(j, "got", found=found) if found else Result(j, code, code) for j in jobs]  # type: ignore[arg-type]
    )
    work()
    return len(jobs)


def test_from_new_order_to_your_decision(one: Team, shop: dict[str, Any], work: Work) -> None:
    c = one.member
    # 只有还没发货、没取消、三天以内的要审
    assert [o["po"] for o in rows(c)] == ["BOX"]
    first = line(c)
    assert (first["tab"], first["code"]) == ("decide", "no_source")

    fill_source(c, work)
    assert (line(c)["tab"], line(c)["reason"]) == ("waiting", "正在采亚马逊的价格")
    assert came_back(one, work) == 1
    got = line(c)
    assert (got["tab"], got["machine"], got["basis"]["cost"]) == ("pass", "pass", "21.60")
    assert got["offerSeenAt"]

    # 机审说通过，人可以改成拒绝
    head = rid()
    body = {"lineIds": [got["id"]], "decision": "reject", "note": "客户地址不对"}
    r = c.post("/api/orders/decide", json=body, headers=head)
    assert r.json() == {"done": 1, "skipped": []}
    # 同一次点击重发，不会再记一次
    assert c.post("/api/orders/decide", json=body, headers=head).json()["done"] == 1
    mine = line(c)
    assert (mine["tab"], mine["machine"], mine["note"]) == ("reject", "pass", "客户地址不对")
    # 别人再点，告诉他已经定过了
    r = one.admin.post("/api/orders/decide", json=body | {"decision": "pass"}, headers=rid())
    assert r.json()["done"] == 0
    assert r.json()["skipped"][0]["why"] == "测试员已经定过：建议拒绝"

    r = c.post("/api/orders/undo", json={"lineIds": [got["id"]]}, headers=rid())
    assert r.json()["done"] == 1
    assert line(c)["tab"] == "pass"
    said = [h["what"] for h in c.get(f"/api/orders/{rows(c)[0]['id']}").json()["history"]]
    assert said == [
        "改回等你决定",
        "建议拒绝，备注：客户地址不对",
        "通过：成本 $21.60，没超过限价 $30.00",
        "把 BOX 的货源填成 B0EXAMPLE1",
        "拿不准：不知道 BOX 的货源是哪个亚马逊商品",
        "下单",
    ]


def test_your_decision_survives_and_says_what_changed(
    one: Team, shop: dict[str, Any], work: Work
) -> None:
    fill_source(one.admin, work)
    came_back(one, work)
    body = {"lineIds": [line(one.admin)["id"]], "decision": "pass"}
    one.admin.post("/api/orders/decide", json=body, headers=rid())
    # 你点了通过以后，这个邮编进了黑名单
    assert save_rules(one.admin, 1, zips=["10001"]).status_code == 204
    work()
    now = line(one.admin)
    assert (now["tab"], now["machine"], now["code"]) == ("pass", "reject", "zip_blocked")
    assert now["changed"] == "你定的时候是“成本 $21.60，没超过限价 $30.00”"
    # 机审重跑几次，结论没变就不再加记录
    assert save_rules(one.admin, 2, zips=["10001", "10002"]).status_code == 204
    work()
    order = one.admin.get(f"/api/orders/{rows(one.admin)[0]['id']}").json()
    assert sum("黑名单" in h["what"] for h in order["history"]) == 1


def test_price_from_before_the_order_does_not_count(
    one: Team, shop: dict[str, Any], work: Work
) -> None:
    """用户定的：每一单都要用它进来以后采的价格。"""
    fill_source(one.admin, work)
    came_back(one, work)
    shop["fake"].orders.append(fakes.order("NEXT", NOW - timedelta(minutes=5), sku="BOX"))
    orders.pull_changes(one.id, shop["id"])
    work()
    # 货源跟着上一单补上了，但价格要重新采
    assert (line(one.admin, "NEXT")["asin"], line(one.admin, "NEXT")["tab"]) == (
        "B0EXAMPLE1",
        "waiting",
    )
    assert line(one.admin)["tab"] == "pass"
    assert came_back(one, work) == 1
    assert line(one.admin, "NEXT")["tab"] == "pass"


def test_what_cannot_be_collected(one: Team, shop: dict[str, Any], work: Work) -> None:
    fill_source(one.admin, work)
    assert came_back(one, work, None, "gone") == 1
    assert (line(one.admin)["tab"], line(one.admin)["reason"]) == (
        "reject",
        "亚马逊上没有这个商品了",
    )
    # 点“重新采”，上一次的结果不算数，重新排一次
    ids = {"lineIds": [line(one.admin)["id"]]}
    assert one.admin.post("/api/orders/recheck", json=ids, headers=rid()).json()["done"] == 1
    work()
    assert line(one.admin)["tab"] == "waiting"
    # 被拦了会自己再试，这时不算没采到
    jobs = collect.claim("test")
    collect.finish([Result(j, "failed", "blocked") for j in jobs])
    work()
    assert line(one.admin)["reason"] == "被亚马逊拦了，正在再试（第 2 次）"
    assert came_back(one, work, Found(title="Example product BOX", availability="unavailable")) == 1
    last = line(one.admin)
    assert (last["tab"], last["code"]) == ("decide", "no_offer")


def test_never_collected_ends_up_with_you(one: Team, shop: dict[str, Any], work: Work) -> None:
    fill_source(one.admin, work, asin="B0NEVERGOT")  # 价格是大家共用的，别的测试没采过这个
    with db.tx(db.team(one.id)) as conn:
        conn.execute("update order_lines set price_after = now() - interval '80 hours'")
        conn.execute(
            "update collect_items set state = 'failed', reason_code = 'timeout',"
            " finished_at = now()"
        )
    orders.pull_changes(one.id, shop["id"])
    work()
    assert (line(one.admin)["tab"], line(one.admin)["code"]) == ("decide", "not_got")


def test_cancelled_order_leaves_and_cannot_be_decided(
    one: Team, shop: dict[str, Any], work: Work
) -> None:
    seen = line(one.admin)
    fake = shop["fake"]
    fake.orders[0] = fakes.order(
        "BOX", NOW - timedelta(hours=1), sku="BOX", status="Cancelled", status_at=NOW
    )
    orders.pull_changes(one.id, shop["id"])
    assert rows(one.admin) == []
    body = {"lineIds": [seen["id"]], "decision": "pass"}
    r = one.admin.post("/api/orders/decide", json=body, headers=rid()).json()
    assert (r["done"], r["skipped"][0]["why"]) == (0, "客户已经取消")


def test_shop_that_only_wants_the_machine(one: Team, shop: dict[str, Any], work: Work) -> None:
    """另一个团队的单只过机审：不进待审订单，订单列表里照样看得到结论。"""
    plan = {
        "modes": ["haul_fba"],
        "categories": [],
        "ruleId": None,
        "own": RULE | {"review": False},
    }
    assert one.admin.put(f"/api/shops/{shop['id']}/plan", json=plan).status_code == 200
    assert rows(one.admin) == []
    page = one.admin.get("/api/orders", params={"tab": "toconfirm"}).json()
    # 三天以前的没有审过
    assert {o["po"]: o["lines"][0]["machine"] for o in page["rows"]} == {
        "BOX": "unsure",
        "OLD": None,
    }
    assert page["tabs"]["cancelled"] == 1


def test_teams_cannot_touch_each_other(
    one: Team, two: Team, boss: TestClient, shop: dict[str, Any], work: Work
) -> None:
    mine = line(one.admin)["id"]
    order = rows(one.admin)[0]["id"]
    body = {"lineIds": [mine], "decision": "pass"}
    assert rows(two.admin) == []
    assert two.admin.get(f"/api/orders/{order}").status_code == 404
    assert two.admin.post("/api/orders/decide", json=body, headers=rid()).status_code == 404
    source = {"asin": "B0EXAMPLE9"}
    assert two.admin.put(f"/api/order-lines/{mine}/source", json=source).status_code == 404
    # 超级用户看得到，也能定
    assert [o["po"] for o in rows(boss, teamId=one.id)] == ["BOX"]
    assert boss.post("/api/orders/decide", json=body, headers=rid()).json()["done"] == 1


def test_find_orders(one: Team, shop: dict[str, Any], work: Work) -> None:
    def found(**q: Any) -> set[str]:
        r = one.admin.get("/api/orders", params=q)
        assert r.status_code == 200, r.text
        return {o["po"] for o in r.json()["rows"]}

    today = NOW.date()
    assert found() == {"BOX", "SENT", "CANCELLED", "OLD"}
    assert found(keyword="1z999") == {"SENT"}
    assert found(keyword="box", findIn="po") == {"BOX"}
    assert found(keyword="2SENT01, 2OLD0002") == set()  # 几个编号要一模一样
    assert found(to=str(today - timedelta(days=3))) == {"OLD"}
    assert found(shop=[shop["id"]], tab="shipped") == {"SENT"}
    assert found(shop=[shop["id"] + 1]) == set()
    page = one.admin.get("/api/orders").json()
    assert (page["amount"], page["cancelled"], page["total"]) == ("120.00", 1, 4)
    assert [o["po"] for o in rows(one.admin, code="no_source")] == ["BOX"]
    assert rows(one.admin, code="slow") == []


def test_rules_are_versioned_and_checked(one: Team) -> None:
    assert one.member.get("/api/order-rules").json()["version"] == 0
    assert save_rules(one.member).status_code == 403
    assert save_rules(one.admin, zips=["12"]).json()["message"] == "“12”不是 5 位邮编"
    assert save_rules(one.admin).status_code == 204
    assert save_rules(one.admin).json()["code"] == "changed"  # 拿着旧版本存
    now = one.member.get("/api/order-rules").json()
    assert (now["version"], now["body"]["capRate"], now["body"]["zips"]) == (1, "0.75", ["75001"])
    assert now["history"][0]["what"].startswith("加上采购方 采购方甲（FBA $0 以上，汇率 1）")


def test_two_collectors_never_get_the_same(one: Team) -> None:
    with db.tx(db.team(one.id)) as conn:
        pairs = {(f"B0EXAMP{i:03d}", "10001") for i in range(6)}
        assert collect.want(conn, one.id, pairs) == 6
        assert collect.want(conn, one.id, pairs) == 0
    a, b = collect.claim("a", 4), collect.claim("b", 4)
    mine = [j for j in a + b if j.team_id == one.id]
    assert len(mine) == len({j.id for j in mine}) == 6
