from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId
from sim.wiring.modules.submit.public import can

from . import operations, service

router = APIRouter()


class PlanOut(BaseModel):
    id: int
    shop_id: int
    product_id: int
    spent_cents: int
    sold_cents: int
    #: 这家店的平台会不会改出价。不会的，网页不给按钮
    can_bid: bool
    bid_state: str | None
    bid_why: str | None


class BidIn(BaseModel):
    cents: int


def _out(rows: list[dict[str, Any]]) -> list[PlanOut]:
    return [PlanOut(**r, can_bid=can(r["platform"], "ad_bid")) for r in rows]


@router.get("/plans")
def plans(
    team_id: TeamId, shop_id: int | None = None, product_id: int | None = None
) -> list[PlanOut]:
    with db.tx(db.team(team_id)) as conn:
        return _out(service.plans(conn, team_id, shop_id, product_id))


@router.get("/todo")
def todo(team_id: TeamId) -> list[PlanOut]:
    with db.tx(db.team(team_id)) as conn:
        return _out(service.todo(conn, team_id))


@router.post("/plans/{plan_id}/bid")
def bid(team_id: TeamId, plan_id: int, new: BidIn) -> int:
    """人改了出价。成没成，后台听到了再写回来。"""
    with db.tx(db.team(team_id)) as conn:
        try:
            return operations.bid(conn, team_id, plan_id, new.cents)
        except operations.CannotBid as no:
            raise HTTPException(409, str(no)) from no
