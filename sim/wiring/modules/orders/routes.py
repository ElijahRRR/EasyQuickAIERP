from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db, queue
from sim.wiring.core.web import TeamId
from sim.wiring.modules.orders import operations, service

router = APIRouter()


class LineOut(BaseModel):
    id: int
    shop: str
    product_id: int
    sold_cents: int
    cost_cents: int | None
    verdict: str | None


class LineIn(BaseModel):
    shop_id: int
    product_id: int
    sold_cents: int


@router.get("/lines")
def lines(team_id: TeamId, shop_id: int | None = None) -> list[LineOut]:
    with db.tx(db.team(team_id)) as conn:
        return [LineOut(**r) for r in service.lines(conn, team_id, shop_id)]


@router.get("/products/{product_id}/count")
def count(team_id: TeamId, product_id: int) -> int:
    with db.tx(db.team(team_id)) as conn:
        return service.count(conn, team_id, product_id)


@router.post("/lines")
def add(team_id: TeamId, line: LineIn) -> int:
    with db.tx(db.team(team_id)) as conn:
        return operations.add(conn, team_id, line.shop_id, line.product_id, line.sold_cents)


@router.post("/products/{product_id}/review")
def review_now(team_id: TeamId, product_id: int) -> int:
    with db.tx(db.team(team_id)) as conn:
        return queue.put_ids(conn, "orders.review_now", team_id=team_id, ids=[product_id])
