from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.core.web import TeamId
from sim.wiring.modules.catalog.public import titles
from sim.wiring.modules.library import operations, service

router = APIRouter()


class ItemOut(BaseModel):
    product_id: int
    title: str | None
    cost_cents: int | None
    stock: int | None
    metrics: dict[str, int | None]


def _items(team_id: int, product_id: int | None = None, **only: Any) -> list[ItemOut]:
    with db.tx(db.team(team_id)) as conn:
        rows = service.items(conn, team_id, product_id, **only)
        names = titles(conn, [r["product_id"] for r in rows])
    return [ItemOut(**r, title=names.get(r["product_id"])) for r in rows]


@router.get("/items")
def items(team_id: TeamId, metric: str | None = None, least: int = 1) -> list[ItemOut]:
    """metric 是登记过的一个数，只要它不小于 least 的。"""
    try:
        return _items(team_id, metric=metric, least=least)
    except service.NotFilterable as e:
        raise HTTPException(422, f"没有能按它筛的数：{e}") from e


@router.get("/products/{product_id}")
def product(team_id: TeamId, product_id: int) -> ItemOut | None:
    return next(iter(_items(team_id, product_id)), None)


@router.post("/items")
def add(team_id: TeamId, product_ids: list[int]) -> bool:
    with db.tx(db.team(team_id)) as conn:
        operations.add(conn, team_id, product_ids)
    return True
