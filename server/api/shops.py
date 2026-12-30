from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import Field

from server.api.deps import Me, RequestId
from server.core.schema import Model
from server.modules.shops import operations, overview, service
from server.modules.shops.link import LinkResult
from server.modules.shops.operations import BasicForm, LinkForm, PlanForm
from server.modules.teams import service as teams

router = APIRouter(prefix="/api", tags=["店铺"])


class Run(Model):
    id: int
    shop_id: int
    kind: str
    state: Literal["queued", "running", "done", "failed", "stopped"]
    done: int
    total: int | None
    stats: dict[str, Any]
    reason_code: str | None
    reason: str | None
    started_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class Proxy(Model):
    id: int
    kind: str
    host: str
    port: int
    username: str | None
    #: 几家店在用
    shops: int


class Shop(Model):
    id: int
    team_id: int
    team_name: str
    platform: str
    name: str
    seller_name: str
    status: Literal["draft", "active", "paused", "closed"]
    link_state: str
    link_note: str | None
    link_checked_at: datetime | None
    partner_id: str | None
    #: 只有头尾几位，认得出是哪一份就行
    client_id_hint: str | None
    ship_node: str | None
    proxy: Proxy | None
    modes: list[str]
    channels: list[str]
    categories: list[str]
    rule_id: int | None
    rule_name: str | None
    rule_own: dict[str, Any] | None
    enabled_at: datetime | None
    created_at: datetime
    runs: dict[str, Run]
    #: 在卖几个、见得到几个、不知道货源的几个
    live: int
    listed: int
    unknown: int
    orders: int
    orders_synced_to: datetime | None
    orders_problem: str | None


class Node(Model):
    code: str
    name: str
    kind: str
    active: bool


class History(Model):
    at: datetime
    who: str
    what: str


class ShopDetail(Shop):
    nodes: list[Node]
    history: list[History]


class NewShop(BasicForm):
    team_id: int | None = None
    link: LinkForm = Field(default_factory=LinkForm)


class EditShop(BasicForm):
    #: 只有草稿能在这里改凭证和代理；不填就是不动
    link: LinkForm | None = None


class LinkAnswer(Model):
    ok: bool
    state: str
    note: str
    partner_id: str | None
    nodes: list[Node]


@router.get("/shops")
def list_shops(actor: Me, team_id: int | None = Query(None, alias="teamId")) -> list[Shop]:
    return [Shop(**s) for s in overview.listing(actor, team_id)]


@router.get("/shops/{shop_id}")
def get_shop(shop_id: int, actor: Me) -> ShopDetail:
    return ShopDetail(**overview.detail(actor, shop_id))


@router.post("/shops", status_code=201)
def create_shop(form: NewShop, actor: Me) -> ShopDetail:
    shop_id = operations.create(actor, teams.target(actor, form.team_id), form, form.link)
    return get_shop(shop_id, actor)


@router.put("/shops/{shop_id}")
def edit_shop(shop_id: int, form: EditShop, actor: Me) -> ShopDetail:
    operations.edit(actor, shop_id, form, form.link)
    return get_shop(shop_id, actor)


@router.post("/shops/{shop_id}/test-link")
def test_link(shop_id: int, actor: Me) -> LinkAnswer:
    return _answer(operations.test_link(actor, shop_id))


@router.post("/shops/{shop_id}/link")
def change_link(shop_id: int, form: LinkForm, actor: Me) -> LinkAnswer:
    return _answer(operations.change_link(actor, shop_id, form))


@router.put("/shops/{shop_id}/plan")
def set_plan(shop_id: int, form: PlanForm, actor: Me) -> ShopDetail:
    operations.set_plan(actor, shop_id, form)
    return get_shop(shop_id, actor)


@router.post("/shops/{shop_id}/enable")
def enable(shop_id: int, actor: Me, request_id: RequestId) -> ShopDetail:
    operations.enable(actor, shop_id, request_id)
    return get_shop(shop_id, actor)


@router.post("/shops/{shop_id}/pull")
def pull(shop_id: int, actor: Me) -> ShopDetail:
    operations.pull_now(actor, shop_id)
    return get_shop(shop_id, actor)


@router.post("/shops/{shop_id}/pause")
def pause(shop_id: int, actor: Me) -> ShopDetail:
    operations.pause(actor, shop_id)
    return get_shop(shop_id, actor)


@router.post("/shops/{shop_id}/resume")
def resume(shop_id: int, actor: Me) -> ShopDetail:
    operations.resume(actor, shop_id)
    return get_shop(shop_id, actor)


@router.get("/proxies")
def list_proxies(actor: Me, team_id: int | None = Query(None, alias="teamId")) -> list[Proxy]:
    return [
        Proxy(**{k: v for k, v in p.items() if k != "team_id"})
        for p in service.proxies(actor, team_id)
    ]


def _answer(r: LinkResult) -> LinkAnswer:
    return LinkAnswer(
        ok=r.ok,
        state=r.state,
        note=r.note,
        partner_id=r.partner_id,
        nodes=[Node(code=n.code, name=n.name, kind=n.kind, active=n.active) for n in r.nodes],
    )
