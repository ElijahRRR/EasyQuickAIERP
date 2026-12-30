from fastapi import APIRouter

from sim.wiring.core import db
from sim.wiring.core.web import TeamId

from . import service

router = APIRouter()


@router.get("/products/{product_id}")
def hot(team_id: TeamId, product_id: int) -> bool | None:
    with db.tx(db.team(team_id)) as conn:
        return service.hot(conn, team_id, product_id)
