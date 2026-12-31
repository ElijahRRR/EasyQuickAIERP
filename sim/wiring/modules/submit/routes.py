from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId
from sim.wiring.modules.submit import operations, service

router = APIRouter()


class SendOut(BaseModel):
    id: int
    action: str
    about: str
    state: str
    why: str | None
    receipt: str | None


class SendIn(BaseModel):
    shop_id: int
    action: str
    about: str
    body: dict[str, Any]


@router.get("/sends")
def sends(team_id: TeamId, shop_id: int) -> list[SendOut]:
    with db.tx(db.team(team_id)) as conn:
        return [SendOut(**r) for r in service.sends(conn, team_id, shop_id)]


@router.post("/sends")
def put(team_id: TeamId, one: SendIn) -> int:
    """人点一下。只记账，交由后台交。"""
    with db.tx(db.team(team_id)) as conn:
        return operations.put(conn, team_id, one.shop_id, one.action, one.about, one.body)
