"""每个接口都要用到的：认人、查来源、说明白返回什么。"""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Cookie, Depends, Header, Request

from server.core import auth
from server.core.actor import Actor
from server.core.errors import NotAllowed
from server.core.settings import get_settings

COOKIE = "eqe_session"


def current(session: Annotated[str | None, Cookie(alias=COOKIE)] = None) -> Actor:
    return auth.who(session)


def same_origin(request: Request, origin: Annotated[str | None, Header()] = None) -> None:
    """改数据的请求只认自己的网页。别的网页就算借到了你的登录，也做不了事。"""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    host = request.headers.get("host", "")
    if origin and urlsplit(origin).netloc != host and origin not in get_settings().extra_origins:
        raise NotAllowed("这个请求不是从运营系统的网页发出来的")


Me = Annotated[Actor, Depends(current)]
#: 页面每次点按钮生成一个新的，网络重发时用同一个，后台就只做一次
RequestId = Annotated[str, Header(alias="X-Request-Id", min_length=8, max_length=100)]
