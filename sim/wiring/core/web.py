"""接口。每个模块的 routes.py 自动收进来，挂在 /api/<模块名> 下面。

样子里没有登录：请求头 X-Team 写团队编号，顶替登录以后才知道的团队。
"""

import logging
from collections.abc import Callable, Mapping
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from sim.wiring.core import db, registry, runtime, switches

logger = logging.getLogger(__name__)

type TeamId = Annotated[int, Header(alias="X-Team")]


class BlockOut(BaseModel):
    name: str
    title: str
    url: str


class FailedOut(BaseModel):
    id: int
    module: str
    task: str
    args: dict[str, Any]
    error: str


def gate(module: str) -> Callable[[Request], None]:
    """接口入口。关着的模块回 409，不是 5xx：这是人关的，不是坏了。"""

    def check(request: Request) -> None:
        if switches.is_off(module, _team(request)):
            raise HTTPException(409, f"“{module}”这一块关着")

    return check


def _team(request: Request) -> int | None:
    team = request.headers.get("X-Team")
    return int(team) if team else None


def make_app() -> FastAPI:
    app = FastAPI(title="接线的小样")
    cards = registry.current().cards
    for name in cards:
        app.include_router(
            registry.code(name, "routes").router,
            prefix=f"/api/{name}",
            tags=[name],
            dependencies=[Depends(gate(name))],
        )

    @app.get("/api/core/page/{page}")
    def blocks_on(page: str, request: Request) -> list[BlockOut]:
        """这一页有哪几块。关着的不给。每块的内容由网页自己去调它的接口，一块坏了只坏一块。"""
        with db.tx(db.shared()) as conn:
            off = switches.off(conn, _team(request))
        ctx = _Blank(request.query_params)
        found = [(b.order, c.name, b) for c in cards.values() for b in c.blocks if b.page == page]
        return [
            BlockOut(name=name, title=b.title, url=b.url.format_map(ctx))
            for _, name, b in sorted(found, key=lambda x: x[:2])
            if name not in off
        ]

    @app.get("/api/core/failed")
    def failed(module: str | None = None) -> list[FailedOut]:
        return [FailedOut(**r) for r in runtime.failed(module)]

    @app.post("/api/core/redo")
    def redo(module: str | None = None) -> int:
        return runtime.redo(module)

    @app.exception_handler(Exception)
    def bug(request: Request, e: Exception) -> JSONResponse:
        logger.error("%s %s", request.method, request.url.path, exc_info=e)
        return JSONResponse({"message": "出错了"}, status_code=500)

    return app


class _Blank(dict[str, str]):
    """页面没给的编号留空，不让整页打不开。"""

    def __init__(self, given: Mapping[str, str]) -> None:
        super().__init__(given)

    def __missing__(self, key: str) -> str:
        return ""
