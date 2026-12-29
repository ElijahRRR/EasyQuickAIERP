"""店铺连得上连不上。连接的结果只由这里写进店铺，别的块不直接改。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from server.core import db
from server.core.db import Conn
from server.core.runs import RunFailed, RunStopped
from server.modules.shops import service
from server.platforms.errors import PlatformError
from server.platforms.walmart import account
from server.platforms.walmart.client import Access, Walmart

#: 这几种说明是连接的问题，记到店铺上。平台自己出错（5xx）不算店铺连不上
_LINK_STATES = {"key", "proxy", "proxy_down", "network"}


@dataclass(frozen=True)
class LinkResult:
    state: str
    note: str
    partner_id: str | None = None
    nodes: tuple[account.ShipNode, ...] = ()

    @property
    def ok(self) -> bool:
        return self.state == "ok"


def probe(access: Access) -> LinkResult:
    """试着连一次：换令牌，读 Partner ID 和仓库。不读商品数量，太慢。

    人在页面上等着，所以只自动再试一次。
    """
    shop = Walmart(access, retries=1)
    try:
        partner = account.partner_id(shop)
        nodes = account.ship_nodes(shop)
    except PlatformError as e:
        state = e.code if e.code in _LINK_STATES else "network"
        return LinkResult(state, e.message)
    return LinkResult("ok", "连接正常", partner, tuple(nodes))


def record(conn: Conn, shop_id: int, state: str, note: str) -> None:
    conn.execute(
        "update shops set link_state = %s, link_note = %s, link_checked_at = now() where id = %s",
        (state, note, shop_id),
    )


@contextmanager
def session(team_id: int, shop_id: int) -> Iterator[Walmart]:
    """后台任务连一家店。

    动手前重新看一遍店铺：排队的时候可能被暂停了、凭证可能换了。
    连不上就记到店铺上，并变成一句人能看懂的话。
    """
    with db.tx(db.team(team_id)) as conn:
        row = conn.execute(
            "select status, link_state from shops where id = %s", (shop_id,)
        ).fetchone()
        access = service.access(conn, shop_id)
    if row is None or row["status"] != "active":
        raise RunStopped("店铺已经暂停，没有做")
    if access is None:
        raise RunFailed("key", "这家店还没填凭证")
    try:
        yield Walmart(access)
    except PlatformError as e:
        if e.code in _LINK_STATES:
            with db.tx(db.team(team_id)) as conn:
                record(conn, shop_id, e.code, e.message)
        raise RunFailed(e.code, e.message, worth_retry=e.worth_retry) from e
    if row["link_state"] != "ok":
        with db.tx(db.team(team_id)) as conn:
            record(conn, shop_id, "ok", "连接正常")
