from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId

from . import service

router = APIRouter()


class NoteIn(BaseModel):
    words: str


class NoteOut(BaseModel):
    id: int
    words: str


@router.get("/products/{product_id}")
def notes(team_id: TeamId, product_id: int) -> list[NoteOut]:
    with db.tx(db.team(team_id)) as conn:
        return [NoteOut(**r) for r in service.of(conn, team_id, product_id)]


@router.post("/products/{product_id}")
def add(team_id: TeamId, product_id: int, note: NoteIn) -> int:
    with db.tx(db.team(team_id)) as conn:
        return service.add(conn, team_id, product_id, note.words)
