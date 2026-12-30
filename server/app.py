"""接口进程的入口。"""

import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from server.api import auth, orders, rules, shops
from server.api.deps import same_origin
from server.core import db
from server.core.errors import BadForm, UserError

logger = logging.getLogger("server")

#: 网页打包好放在这里，由接口进程一起送出，不用另开一个网页服务器
WEB = Path(__file__).resolve().parents[1] / "web" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.open_pool()
    yield
    db.close_pool()


app = FastAPI(
    title="EasyQuickAIERP",
    lifespan=lifespan,
    dependencies=[Depends(same_origin)],
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
for part in (auth, shops, rules, orders):
    app.include_router(part.router)


def _say(status: int, code: str, message: str, field: str | None = None) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "field": field}, status_code=status)


@app.exception_handler(UserError)
def user_error(_: Request, e: UserError) -> JSONResponse:
    return _say(e.status, e.code, e.message, e.field)


@app.exception_handler(RequestValidationError)
def bad_form(request: Request, e: RequestValidationError) -> JSONResponse:
    return user_error(request, BadForm(e.errors()))


@app.exception_handler(Exception)
def bug(request: Request, e: Exception) -> JSONResponse:
    number = secrets.token_hex(4)
    logger.error("编号 %s：%s %s", number, request.method, request.url.path, exc_info=e)
    return _say(500, "bug", f"出错了，编号 {number}。把编号发给写程序的人就能查到")


@app.get("/api/health")
def health() -> dict[str, bool]:
    with db.tx(db.Scope()) as conn:
        conn.execute("select 1")
    return {"ok": True}


@app.api_route(
    "/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False
)
def no_such_api(path: str) -> JSONResponse:
    return _say(404, "not_found", "没有这个接口")


if WEB.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        """除了接口和静态文件，都交给网页自己决定显示哪一页。"""
        file = (WEB / path).resolve()
        return FileResponse(
            file if file.is_file() and file.is_relative_to(WEB) else WEB / "index.html"
        )
