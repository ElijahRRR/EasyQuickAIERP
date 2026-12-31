from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId
from sim.wiring.modules.catalog import service

router = APIRouter()


class ProductOut(BaseModel):
    product_id: int
    code: str
    title: str | None
    price_cents: int | None
    stock: int | None


@router.get("/products/{product_id}")
def product(team_id: TeamId, product_id: int) -> ProductOut | None:
    with db.tx(db.team(team_id)) as conn:
        row = service.product(conn, product_id)
    return ProductOut(**row) if row else None
