"""登记店铺、启用、拉订单和在线商品。从接口走到数据库，中间只有沃尔玛是假的。"""

import itertools
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from server.core import db
from server.modules.orders import operations as orders
from tests.conftest import Team
from tests.fakes import walmart as fakes
from tests.fakes.walmart import FakeShop, FakeWalmart

NOW = datetime.now(UTC).replace(microsecond=0)
Work = Callable[[], None]
LINK = {"clientId": "c1", "clientSecret": "secret-example", "proxy": None}
RULE = {
    "bands": [{"channel": "FBA", "from": 30, "to": 70, "rate": 130}],
    "days": 5,
}


@pytest.fixture
def shop(walmart: FakeWalmart) -> FakeShop:
    one = FakeShop(partner_id=str(secrets.randbelow(10**11)))
    one.orders = [
        fakes.order(f"P{i}", NOW - timedelta(days=i * 3, minutes=5), sku=f"S{i}") for i in range(50)
    ]
    one.items = [fakes.item(f"S{i}") for i in range(30)]
    one.stock = {f"S{i}": {"700000001": 5} for i in range(29)}
    walmart.shops["c1"] = one
    return one


def create(c: TestClient, **more: Any) -> dict[str, Any]:
    body = {"name": f"示例店 {secrets.token_hex(3)}", "sellerName": "Example Seller", "link": LINK}
    r = c.post("/api/shops", json=body | more)
    assert r.status_code == 201, r.text
    return dict(r.json())


def enabled(c: TestClient, **more: Any) -> dict[str, Any]:
    s = create(c, **more)
    assert c.post(f"/api/shops/{s['id']}/test-link").json()["ok"]
    r = c.post(f"/api/shops/{s['id']}/enable", headers={"X-Request-Id": secrets.token_hex(8)})
    assert r.status_code == 200, r.text
    return dict(r.json())


def count(team: int, sql: str, *args: Any) -> int:
    with db.tx(db.team(team)) as conn:
        row = conn.execute(f"select count(*) as n from {sql}", args).fetchone()
    assert row
    return int(row["n"])


def test_register_test_enable_and_pull(one: Team, shop: FakeShop, work: Work) -> None:
    s = create(one.admin)
    assert (s["status"], s["linkState"], s["clientIdHint"]) == ("draft", "untested", "c1")
    assert "secret-example" not in str(s)

    r = one.admin.post(f"/api/shops/{s['id']}/test-link").json()
    assert (r["ok"], r["partnerId"], len(r["nodes"])) == (True, shop.partner_id, 1)
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert s["shipNode"] == "700000001"  # 只有一个仓库就不用人选

    url = f"/api/shops/{s['id']}/enable"
    first = one.admin.post(url, headers={"X-Request-Id": "request-1"})
    again = one.admin.post(url, headers={"X-Request-Id": "request-1"})  # 网络重发
    assert first.json()["runs"].keys() == again.json()["runs"].keys() == {"orders", "listings"}
    assert first.json()["runs"]["orders"]["id"] == again.json()["runs"]["orders"]["id"]
    assert one.admin.post(url, headers={"X-Request-Id": "request-2"}).status_code == 409
    assert len([h for h in again.json()["history"] if "启用" in h["what"]]) == 1

    work()
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert s["runs"]["orders"] | {"state": "done", "done": 50, "total": 50} == s["runs"]["orders"]
    assert s["runs"]["listings"]["state"] == "done"
    assert (s["orders"], s["listed"], s["live"], s["unknown"]) == (50, 30, 30, 30)
    # 一个 SKU 没读到库存：是不知道，不是 0
    assert count(one.id, "listings where shop_id = %s and stock is null", s["id"]) == 1
    assert count(one.id, "listings where shop_id = %s and stock = 0", s["id"]) == 0


def test_pull_twice_changes_nothing(one: Team, shop: FakeShop, work: Work) -> None:
    s = enabled(one.admin)
    work()
    one.admin.post(f"/api/shops/{s['id']}/pull")
    work()
    run = one.admin.get(f"/api/shops/{s['id']}").json()["runs"]["orders"]
    assert (run["state"], run["stats"]["added"], run["stats"]["changed"]) == ("done", 0, 0)
    assert count(one.id, "orders where shop_id = %s", s["id"]) == 50
    assert count(one.id, "order_lines where shop_id = %s", s["id"]) == 50


def test_changed_orders_are_picked_up(one: Team, shop: FakeShop, work: Work) -> None:
    s = enabled(one.admin)
    work()
    # 60 天前的老订单今天退货；又来了一张新订单
    old = shop.orders[20]
    line = old["orderLines"]["orderLine"][0]
    line["orderLineStatuses"]["orderLineStatus"] = [{"status": "Refund"}]
    line["statusDate"] = fakes.ms(NOW)
    shop.orders.insert(0, fakes.order("NEW", NOW - timedelta(minutes=1)))
    tally = orders.pull_changes(one.id, s["id"])
    assert (tally.added, tally.changed) == (1, 1)
    assert tally.seen < 5  # 没有把全部又拉一遍
    # 发货以后沃尔玛不再给预计时间，原来记下的不能被盖成空
    assert count(one.id, "orders where shop_id = %s and ship_by is null", s["id"]) == 0


def test_wrong_list_date_is_corrected(one: Team, shop: FakeShop, work: Work) -> None:
    shop.wrong_date["P1"] = NOW - timedelta(days=100)
    s = enabled(one.admin)
    work()
    with db.tx(db.team(one.id)) as conn:
        row = conn.execute(
            "select ordered_at, date_checked from orders where shop_id = %s and po = 'P1'",
            (s["id"],),
        ).fetchone()
    assert row == {"ordered_at": NOW - timedelta(days=3, minutes=5), "date_checked": True}


def test_missing_items_are_marked_not_deleted(one: Team, shop: FakeShop, work: Work) -> None:
    s = enabled(one.admin)
    work()
    gone = shop.items.pop()
    one.admin.post(f"/api/shops/{s['id']}/pull")
    work()
    assert one.admin.get(f"/api/shops/{s['id']}").json()["listed"] == 29
    assert count(one.id, "listings where shop_id = %s and missing_since is not null", s["id"]) == 1
    shop.items.append(gone)
    one.admin.post(f"/api/shops/{s['id']}/pull")
    work()
    assert one.admin.get(f"/api/shops/{s['id']}").json()["listed"] == 30


def test_walmart_saying_empty_is_not_believed(one: Team, shop: FakeShop, work: Work) -> None:
    s = enabled(one.admin)
    work()
    shop.items = []
    one.admin.post(f"/api/shops/{s['id']}/pull")
    work()
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert s["listed"] == 30
    assert s["runs"]["listings"]["state"] == "queued"  # 5 分钟后再试
    assert "上次有 30 个" in s["runs"]["listings"]["reason"]


def test_failed_pull_says_why_and_marks_link(
    one: Team, walmart: FakeWalmart, shop: FakeShop, work: Work
) -> None:
    s = enabled(one.admin)
    shop.secret = "changed-at-walmart"
    from server.platforms.walmart import client

    client.reset()  # 旧令牌到期了
    work()
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert s["runs"]["orders"]["state"] == "failed"
    assert s["linkState"] == "key"
    # 换凭证：新的没测通之前不换
    url = f"/api/shops/{s['id']}/link"
    assert not one.admin.post(url, json=LINK).json()["ok"]
    new = LINK | {"clientSecret": "changed-at-walmart"}
    assert one.admin.post(url, json=new).json()["ok"]
    one.admin.post(f"/api/shops/{s['id']}/pull")
    work()
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert (s["linkState"], s["runs"]["orders"]["state"], s["orders"]) == ("ok", "done", 50)


def test_cannot_switch_to_another_shops_key(
    one: Team, walmart: FakeWalmart, shop: FakeShop
) -> None:
    s = enabled(one.admin)
    walmart.shops["c2"] = FakeShop(partner_id="another")
    r = one.admin.post(f"/api/shops/{s['id']}/link", json=LINK | {"clientId": "c2"})
    assert (r.status_code, r.json()["code"]) == (409, "other_shop")


def test_same_walmart_shop_only_once_even_across_teams(
    one: Team, two: Team, shop: FakeShop
) -> None:
    enabled(one.admin)
    s = create(two.admin)
    two.admin.post(f"/api/shops/{s['id']}/test-link")
    r = two.admin.post(f"/api/shops/{s['id']}/enable", headers={"X-Request-Id": "request-1"})
    assert (r.status_code, r.json()["code"]) == (409, "already_there")
    assert "示例团队" not in r.text  # 不透露是谁的


def test_other_teams_shop_does_not_exist(one: Team, two: Team, boss: TestClient) -> None:
    s = create(one.admin)
    url = f"/api/shops/{s['id']}"
    for r in (
        two.admin.get(url),
        two.admin.post(f"{url}/test-link"),
        two.admin.put(f"{url}/plan", json={}),
        two.admin.post(f"{url}/pause"),
        two.admin.get("/api/shops/999999999"),
    ):
        assert (r.status_code, r.json()["message"]) == (404, "没找到这家店")
    assert s["id"] not in [x["id"] for x in two.admin.get("/api/shops").json()]
    assert s["id"] in [x["id"] for x in boss.get("/api/shops").json()]
    # 成员选别的团队也没用
    assert two.admin.get(f"/api/shops?teamId={one.id}").json() == []


def test_member_can_look_but_not_change(one: Team) -> None:
    s = create(one.admin)
    assert one.member.get(f"/api/shops/{s['id']}").status_code == 200
    r = one.member.put(f"/api/shops/{s['id']}/plan", json={})
    assert (r.status_code, r.json()["message"]) == (403, "只有团队管理员能改店铺的经营规则")


def test_superuser_must_pick_a_team(one: Team, boss: TestClient) -> None:
    body = {"name": "示例店", "sellerName": "Example Seller"}
    r = boss.post("/api/shops", json=body)
    assert (r.status_code, r.json()["field"]) == (400, "teamId")
    assert boss.post("/api/shops", json=body | {"teamId": one.id}).json()["teamId"] == one.id


def test_half_filled_proxy_is_refused_and_secret_not_echoed(one: Team) -> None:
    body = {
        "name": "示例店",
        "sellerName": "Example Seller",
        "link": {
            "clientId": "c1",
            "clientSecret": "do-not-echo-me",
            "proxy": {"kind": "http", "host": "203.0.113.1"},
        },
    }
    r = one.admin.post("/api/shops", json=body)
    assert r.status_code == 422
    assert r.json()["message"] == "代理要填齐类型、地址和端口"
    assert "do-not-echo-me" not in r.text
    assert one.admin.get("/api/shops").json() == []


def test_broken_proxy_never_goes_direct(one: Team, walmart: FakeWalmart, shop: FakeShop) -> None:
    proxy = {
        "kind": "http",
        "host": "203.0.113.1",
        "port": 8080,
        "username": "u@x",
        "password": "p:1",
    }
    s = create(one.admin, link=LINK | {"proxy": proxy})
    walmart.trouble["/v3/token"] = [httpx.ConnectError("refused")] * 5
    r = one.admin.post(f"/api/shops/{s['id']}/test-link").json()
    assert (r["ok"], r["state"]) == (False, "proxy_down")
    assert set(walmart.proxies) == {"http://u%40x:p%3A1@203.0.113.1:8080"}
    assert "p:1" not in one.admin.get(f"/api/shops/{s['id']}").text


def test_changing_key_voids_the_last_test(one: Team, shop: FakeShop) -> None:
    s = create(one.admin)
    one.admin.post(f"/api/shops/{s['id']}/test-link")
    body = {"name": s["name"], "sellerName": s["sellerName"], "link": LINK | {"clientId": "c9"}}
    s = one.admin.put(f"/api/shops/{s['id']}", json=body).json()
    assert s["linkState"] == "untested"
    r = one.admin.post(f"/api/shops/{s['id']}/enable", headers={"X-Request-Id": "request-1"})
    assert r.json()["code"] == "link_key"


def test_paused_shop_is_left_alone(
    one: Team, walmart: FakeWalmart, shop: FakeShop, work: Work
) -> None:
    s = enabled(one.admin)
    one.admin.post(f"/api/shops/{s['id']}/pause")
    walmart.calls.clear()
    work()  # 暂停之前排好的任务
    s = one.admin.get(f"/api/shops/{s['id']}").json()
    assert walmart.calls == []
    assert s["runs"]["orders"]["state"] == "stopped"
    assert one.admin.post(f"/api/shops/{s['id']}/pull").status_code == 409
    one.admin.post(f"/api/shops/{s['id']}/resume")
    work()
    assert one.admin.get(f"/api/shops/{s['id']}").json()["orders"] == 50


def test_plan_template_and_own_changes(one: Team) -> None:
    s = create(one.admin)
    url = f"/api/shops/{s['id']}/plan"
    bad = one.admin.put(url, json={"modes": ["haul_fbm"], "own": RULE})
    assert bad.json()["message"] == "FBM 还没有价格区间"

    plan = {"modes": ["haul_fba"], "categories": ["家居家具"], "own": RULE, "saveAs": "常用"}
    s = one.admin.put(url, json=plan).json()
    assert (s["ruleName"], s["ruleOwn"], s["channels"]) == ("常用", {}, ["FBA"])

    # 只改一项，那一套以后变了，没单独改过的跟着变
    s = one.admin.put(
        url, json={"modes": ["haul_fba"], "ruleId": s["ruleId"], "own": {"days": 7}}
    ).json()
    assert s["ruleOwn"] == {"days": 7}
    assert s["history"][0]["what"] == "大类目改成不限；配送时长从 5 天 改成 7 天"

    rule = next(r for r in one.admin.get("/api/haul-rules").json() if r["id"] == s["ruleId"])
    save = {"name": "常用", "body": rule["body"] | {"stockMax": 5}, "version": rule["version"]}
    assert one.admin.put(f"/api/haul-rules/{rule['id']}", json=save).status_code == 204
    # 别人先改过了：不能盖掉
    late = one.admin.put(f"/api/haul-rules/{rule['id']}", json=save)
    assert late.status_code == 409


def test_rule_in_use_cannot_be_deleted(one: Team, two: Team) -> None:
    body = RULE | {"days": 5}
    made = one.admin.post("/api/haul-rules", json={"name": "旧的一套", "body": body}).json()["id"]
    url = f"/api/haul-rules/{made}"
    shop = create(one.admin)
    plan = f"/api/shops/{shop['id']}/plan"
    assert one.admin.put(plan, json={"modes": ["haul_fba"], "ruleId": made}).status_code == 200
    assert one.admin.delete(url).json()["code"] == "in_use"

    # 换掉以后才能删。别的团队和成员都删不了
    other = one.admin.post("/api/haul-rules", json={"name": "新的一套", "body": body}).json()["id"]
    s = one.admin.put(plan, json={"modes": ["haul_fba"], "ruleId": other}).json()
    assert s["history"][0]["what"] == "搬砖规则用“新的一套”"
    assert two.admin.delete(url).status_code == 404
    assert two.admin.get(f"{url}/history").status_code == 404
    assert one.member.delete(url).status_code == 403
    assert one.admin.get(f"{url}/history").json()[0]["what"] == "新写一套搬砖规则“旧的一套”"
    assert one.admin.delete(url).status_code == 204
    assert made not in [r["id"] for r in one.admin.get("/api/haul-rules").json()]


def test_change_of_proxy_is_written_down(one: Team, shop: FakeShop) -> None:
    url = f"/api/shops/{enabled(one.admin)['id']}"

    def said() -> list[str]:
        assert one.admin.get(url).json()["linkState"] == "ok"
        return [h["what"] for h in one.admin.get(url).json()["history"] if "换" in h["what"]]

    proxy = {"kind": "http", "host": "203.0.113.1", "port": 8080}
    assert one.admin.post(f"{url}/link", json={"proxy": proxy}).json()["ok"]
    assert said() == ["从直连换成代理 203.0.113.1:8080，连接测试通过"]
    # 什么都没换，就不记
    same = {"id": one.admin.get(url).json()["proxy"]["id"]}
    assert one.admin.post(f"{url}/link", json={"proxy": same}).json()["ok"]
    assert len(said()) == 1
    # 只换凭证，代理没动
    assert one.admin.post(f"{url}/link", json=LINK | {"proxy": same}).json()["ok"]
    assert said()[0] == "换了一份新的凭证，连接测试通过"


def test_must_sign_in_and_come_from_our_page(one: Team) -> None:
    from server.app import app

    nobody = TestClient(app)
    assert nobody.get("/api/shops").status_code == 401
    r = one.admin.post("/api/shops", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert one.admin.get("/api/nothing").json()["code"] == "not_found"


def test_timetable(one: Team, shop: FakeShop, work: Work) -> None:
    from server.jobs import schedule

    s = enabled(one.admin)

    def queued() -> list[str]:
        with db.tx(db.team(one.id)) as conn:
            return [
                r["kind"]
                for r in conn.execute(
                    "select kind from runs where shop_id = %s and state = 'queued'", (s["id"],)
                )
            ]

    schedule.order_check.func(0)
    assert sorted(queued()) == ["listings", "orders"]  # 已经在排的不再排一次
    work()
    schedule.order_check.func(0)
    assert queued() == ["orders.check"]
    work()
    run = one.admin.get(f"/api/shops/{s['id']}").json()["runs"]["orders.check"]
    assert (run["state"], run["stats"]["added"]) == ("done", 0)
    assert run["done"] == 15  # 只核对最近 45 天

    # 一天里每家店轮到四次，每次隔 6 小时
    turns = []
    for hour in range(24):
        schedule.listing_pulls.func(hour * 3600)
        if queued():
            turns.append(hour)
            work()
    assert len(turns) == 4
    assert {b - a for a, b in itertools.pairwise(turns)} == {6}


def test_shop_that_never_finished_gets_everything_at_night(
    one: Team, walmart: FakeWalmart, shop: FakeShop, work: Work
) -> None:
    from server.jobs import schedule

    s = enabled(one.admin)
    walmart.trouble["/v3/orders"] = [(500, {})] * 20
    walmart.shops["c1"].items = []
    work()
    with db.tx(db.team(one.id)) as conn:
        conn.execute("update runs set state = 'failed' where shop_id = %s", (s["id"],))
    walmart.trouble.clear()
    schedule.order_check.func(0)
    assert one.admin.get(f"/api/shops/{s['id']}").json()["runs"]["orders"]["state"] == "queued"


def test_interrupted_job_starts_over(one: Team, shop: FakeShop, work: Work) -> None:
    """做到一半电脑重启：任务还写着“正在做”，但做它的进程已经没了。"""
    import asyncio

    from server import cli
    from server.core.queue import app
    from server.jobs import schedule

    s = enabled(one.admin)
    with cli._owner() as conn:
        conn.execute("update procrastinate_jobs set status = 'doing'")

    async def rescue() -> None:
        async with app.open_async():
            await schedule.rescue.func(None, 0)

    asyncio.run(rescue())
    work()
    assert one.admin.get(f"/api/shops/{s['id']}").json()["orders"] == 50
