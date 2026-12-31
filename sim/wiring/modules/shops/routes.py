from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId
from sim.wiring.modules.shops import operations, service
from sim.wiring.platforms import read

router = APIRouter()


class ShopOut(BaseModel):
    id: int
    name: str
    status: str
    link_checked: bool


class CellOut(BaseModel):
    name: str
    label: str
    secret: bool


class PlatformOut(BaseModel):
    code: str
    label: str
    cells: list[CellOut]


@router.get("/platforms")
def platforms(team_id: TeamId) -> list[PlatformOut]:
    """登记一家店时，先选平台，再照它的文件夹里写的那几格画。"""
    with db.tx(db.team(team_id)) as conn:
        rows = service.platforms(conn)
    return [
        PlatformOut(**r, cells=[CellOut(**vars(c)) for c in read.form(r["code"])]) for r in rows
    ]


@router.get("/shops")
def shops(team_id: TeamId) -> list[ShopOut]:
    with db.tx(db.team(team_id)) as conn:
        return [ShopOut(**r) for r in service.listing(conn, team_id)]


@router.get("/shops/{shop_id}")
def shop(team_id: TeamId, shop_id: int) -> ShopOut | None:
    with db.tx(db.team(team_id)) as conn:
        rows = service.listing(conn, team_id, shop_id)
    return ShopOut(**rows[0]) if rows else None


@router.post("/shops/{shop_id}/enable")
def enable(team_id: TeamId, shop_id: int) -> bool:
    with db.tx(db.team(team_id)) as conn:
        operations.enable(conn, team_id, shop_id)
    return True
