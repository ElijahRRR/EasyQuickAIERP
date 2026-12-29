from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from server.api.deps import Me, RequestId
from server.core.schema import Model
from server.modules.orders import decisions, service, settings
from server.modules.orders.judge import OrderRules
from server.modules.teams import service as teams

router = APIRouter(prefix="/api", tags=["订单"])

Tab = Literal["decide", "waiting", "reject", "pass"]
Stage = Literal["toconfirm", "toship", "shipped", "delivered", "cancelled"]


class Line(Model):
    id: int
    line_no: str
    sku: str
    asin: str | None
    title: str | None
    image: str | None
    qty: int | None
    amount: Decimal | None
    shipping: Decimal | None
    refund: Decimal | None
    #: 沃尔玛的状态原文
    status: str | None
    cancel_reason: str | None
    carrier: str | None
    tracking_no: str | None
    tracking_url: str | None
    shipped_at: datetime | None
    #: 还没发货、没取消，能定
    open: bool
    tab: Tab | None
    #: 机审怎么说、为什么、按哪些数算的
    machine: Literal["waiting", "pass", "reject", "unsure"] | None
    code: str | None
    reason: str | None
    basis: dict[str, Any] | None
    #: 亚马逊的价格是什么时候采的
    offer_seen_at: datetime | None
    audited_at: datetime | None
    decision: Literal["pass", "reject"] | None
    decided_by: str | None
    decided_at: datetime | None
    note: str | None
    #: 你定过以后机审的说法变了，这里写你定的时候是怎么说的
    changed: str | None


class Order(Model):
    id: int
    team_id: int
    shop_id: int
    shop_name: str
    po: str
    customer_order_no: str | None
    ordered_at: datetime
    ship_by: datetime | None
    deliver_by: datetime | None
    city: str | None
    state: str | None
    zip: str | None
    tab: Tab | None
    stage: Stage
    lines: list[Line]


class Address(Model):
    name: str | None
    phone: str | None
    address1: str | None
    address2: str | None
    city: str | None
    state: str | None
    zip: str | None
    country: str | None


class History(Model):
    at: datetime
    who: str
    what: str


class OrderDetail(Order):
    to: Address
    history: list[History]


class ReviewPage(Model):
    rows: list[Order]
    total: int
    tabs: dict[Tab, int]
    #: 等你决定的里面，12 小时内要发货的
    urgent: int


class OrderPage(Model):
    rows: list[Order]
    total: int
    tabs: dict[Stage, int]
    #: 合计，不含取消的
    amount: Decimal
    cancelled: int
    #: 没读到金额、没算进合计的
    blank: int


class Decide(Model):
    line_ids: list[int] = Field(min_length=1)
    decision: Literal["pass", "reject"]
    note: str | None = Field(default=None, max_length=300)


class Lines(Model):
    line_ids: list[int] = Field(min_length=1)


class Skipped(Model):
    line_id: int
    po: str
    why: str


class Done(Model):
    done: int
    skipped: list[Skipped]


class Source(Model):
    asin: str = Field(min_length=1, max_length=20)


class Rules(Model):
    team_id: int
    #: 0 是还没设置过
    version: int
    body: OrderRules
    history: list[History]


class SaveRules(Model):
    team_id: int | None = None
    body: OrderRules
    version: int


def _filter(
    team_id: int | None = Query(None, alias="teamId"),
    shop: Annotated[list[int] | None, Query()] = None,
    keyword: str = Query("", max_length=5000),
    find_in: Literal["", "po", "title", "sku", "asin", "tracking"] = Query("", alias="findIn"),
    day_from: date | None = Query(None, alias="from"),
    day_to: date | None = Query(None, alias="to"),
    code: Annotated[list[str] | None, Query()] = None,
    left: int | None = Query(None, ge=0, le=1000),
    page: int = Query(1, ge=1, le=100_000),
    size: int = Query(20, ge=1, le=200),
) -> service.Filter:
    return service.Filter(
        team_id, shop or [], keyword, find_in, day_from, day_to, code or [], left, page, size
    )


By = Annotated[service.Filter, Depends(_filter)]


@router.get("/orders/review")
def review(actor: Me, by: By, tab: Tab | Literal["all"] = "decide") -> ReviewPage:
    return ReviewPage(**service.review(actor, tab, by))


@router.get("/orders")
def list_orders(actor: Me, by: By, tab: Stage | Literal["all"] = "all") -> OrderPage:
    return OrderPage(**service.listing(actor, tab, by))


@router.get("/orders/{order_id}")
def get_order(order_id: int, actor: Me) -> OrderDetail:
    return OrderDetail(**service.detail(actor, order_id))


@router.post("/orders/decide")
def decide(form: Decide, actor: Me, request_id: RequestId) -> Done:
    return Done(**decisions.decide(actor, form.decision, form.line_ids, form.note, request_id))


@router.post("/orders/undo")
def undo(form: Lines, actor: Me, request_id: RequestId) -> Done:
    return Done(**decisions.undo(actor, form.line_ids, request_id))


@router.post("/orders/recheck")
def recheck(form: Lines, actor: Me, request_id: RequestId) -> Done:
    return Done(**decisions.recheck(actor, form.line_ids, request_id))


@router.put("/order-lines/{line_id}/source", status_code=204)
def set_source(line_id: int, form: Source, actor: Me) -> None:
    decisions.set_source(actor, line_id, form.asin)


@router.get("/order-rules")
def get_rules(actor: Me, team_id: int | None = Query(None, alias="teamId")) -> Rules:
    return Rules(**settings.view(actor, teams.target(actor, team_id)))


@router.put("/order-rules", status_code=204)
def save_rules(form: SaveRules, actor: Me) -> None:
    settings.save(actor, teams.target(actor, form.team_id), form.body, form.version)
