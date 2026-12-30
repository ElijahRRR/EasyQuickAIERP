"""机审规则。每一条都是用户在旧系统里定下来的，旧测试 tests/test_order_audit.py 里有原样的例子。"""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from server.modules.orders.judge import Line, Offer, OrderRules, Supplier, judge, similarity, zip5

LINE = Line("10001", "B0EXAMPLE1", "SKU-1", "Acme storage box, 12 pack", 1, D("50.00"))
OFFER = Offer(
    title="Acme Storage Box 12 Pack",
    price=D("20.00"),
    shipping=D("0.00"),
    days=3,
    channel="FBA",
    availability="in_stock",
)


def supplier(
    name: str = "采购方甲", low: str = "0", to: str | None = None, rate: str = "1"
) -> Supplier:
    return Supplier(name=name, channel="FBA", from_=D(low), to=to and D(to), rate=D(rate))


RULES = OrderRules(suppliers=[supplier()], zips=["75001"])


@pytest.mark.parametrize(
    ("line", "offer", "failed", "said", "code", "again"),
    [
        ({}, {}, None, "pass", "ok", False),
        # 黑名单邮编最先看，不用等采集
        ({"zip": "75001-1234"}, None, None, "reject", "zip_blocked", False),
        ({"zip": "123"}, {}, None, "unsure", "no_zip", False),
        ({"asin": None}, {}, None, "unsure", "no_source", False),
        # 没采到：能再采的等着，采多少次都一样的建议拒绝
        ({}, None, None, "waiting", "waiting", True),
        ({}, None, "timeout", "waiting", "waiting", True),
        ({}, None, "gone", "reject", "dead", False),
        ({}, None, "variant", "reject", "dead", False),
        # 采到了但缺东西
        ({}, {"days": None}, None, "unsure", "missing", True),
        ({}, {"price": None, "availability": "unavailable"}, None, "unsure", "no_offer", True),
        # 标题不像，别的都算完，结论还是拿不准
        ({"title": "Garden hose reel"}, {}, None, "unsure", "title", False),
        ({"title": None}, {}, None, "unsure", "title", False),
        # 满 9 天就不买，8 天可以
        ({}, {"days": 9}, None, "reject", "slow", False),
        ({}, {"days": 8}, None, "pass", "ok", False),
        # 当天到是 0 天，不是没采到
        ({}, {"days": 0}, None, "pass", "ok", False),
        # 没采到运费，不能当免运费
        ({}, {"shipping": None}, None, "unsure", "no_shipping", True),
        ({}, {"channel": "FBM"}, None, "unsure", "no_supplier", False),
        ({"amount": None}, {}, None, "unsure", "no_amount", False),
        # 限价 50 × 0.75 = 37.50。成本正好 37.50 能买，多一分不能买
        ({}, {"price": D("34.72")}, None, "pass", "ok", False),
        ({}, {"price": D("34.73")}, None, "reject", "over_cap", False),
        # 件数算进成本
        ({"qty": 2}, {}, None, "reject", "over_cap", False),
    ],
)
def test_order_of_checks(
    line: dict, offer: dict | None, failed: str | None, said: str, code: str, again: bool
) -> None:
    v = judge(
        replace(LINE, **line), None if offer is None else replace(OFFER, **offer), RULES, failed
    )
    assert (v.said, v.code, v.again) == (said, code, again), v.reason


def test_cost_and_reason_are_shown() -> None:
    v = judge(LINE, replace(OFFER, shipping=D("5.00")), RULES)
    # （20 × 1 件 × 汇率 1 + 运费 5）× 1.08，运费不乘汇率
    assert (v.basis["landed"], v.basis["cost"], v.basis["cap"]) == (
        D("25.00"),
        D("27.00"),
        D("37.50"),
    )
    assert v.reason == "成本 $27.00，没超过限价 $37.50"


def test_doubtful_title_still_shows_the_sums() -> None:
    v = judge(replace(LINE, title="Garden hose reel"), OFFER, RULES)
    assert v.said == "unsure"
    assert v.basis["cost"] == D("21.60")
    assert "仅供参考" in v.reason


def test_supplier_is_chosen_by_landed_price_and_lowest_rate() -> None:
    rules = OrderRules(
        suppliers=[
            supplier("便宜档", "0", "30", "0.8"),
            supplier("贵", "30", "100", "0.95"),
            supplier("便宜", "30", "100", "0.9"),
            supplier("停用的", "30", "100", "0.1").model_copy(update={"on": False}),
        ]
    )
    # 单价 25.99 加运费 12 是 37.99，落在 30 以上那一档，不能按单价挑到便宜档
    v = judge(LINE, replace(OFFER, price=D("25.99"), shipping=D("12.00")), rules)
    assert v.basis["supplier"] == "便宜"
    assert judge(LINE, replace(OFFER, price=D("30.00")), rules).basis["supplier"] == "便宜档"


def test_zip_and_title_details() -> None:
    assert [zip5(z) for z in ("60606-6771", " 60606", "6060", "", None)] == [
        "60606",
        "60606",
        "",
        "",
        "",
    ]
    assert similarity("A", None) is None
    assert similarity("Red mug", "RED, mug!") == 1
