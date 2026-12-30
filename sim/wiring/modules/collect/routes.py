from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from sim.wiring.core import db
from sim.wiring.modules.collect import operations, service

router = APIRouter()


class InboxOut(BaseModel):
    waiting: int
    failed: int


class ParcelIn(BaseModel):
    parcel: UUID
    kind: str
    body: list[dict[str, Any]]


@router.get("/inbox")
def inbox() -> InboxOut:
    with db.tx(db.shared()) as conn:
        n = service.counts(conn)
    # 一份都没有就是 0 份
    return InboxOut(waiting=n.get("waiting", 0), failed=n.get("failed", 0))


@router.post("/parcels")
def parcels(p: ParcelIn) -> bool:
    """采集进程交东西。正式系统里这是另一个进程，只用 collect 账号。"""
    with db.tx(db.shared(), account="collect") as conn:
        return operations.deliver(conn, p.parcel, p.kind, p.body)
