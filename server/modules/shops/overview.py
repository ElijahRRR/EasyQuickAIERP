"""店铺列表和详情要看的，不只是店铺自己的表：还有卖几个、多少订单、拉到什么时候。"""

from typing import Any

from server.core.actor import Actor
from server.core.db import tx
from server.core.permissions import read_scope
from server.modules.listings import service as listings
from server.modules.orders import service as orders
from server.modules.shops import service


def listing(actor: Actor, team_id: int | None = None) -> list[dict[str, Any]]:
    return _with_counts(actor, service.listing(actor, team_id))


def detail(actor: Actor, shop_id: int) -> dict[str, Any]:
    return _with_counts(actor, [service.detail(actor, shop_id)])[0]


def _with_counts(actor: Actor, shops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [s["id"] for s in shops]
    with tx(read_scope(actor)) as conn:
        goods, sales = listings.counts(conn, ids), orders.counts(conn, ids)
    for s in shops:
        g, o = goods.get(s["id"], {}), sales[s["id"]]
        # 一行都没有就是 0 个，这里的空真的等于 0
        s |= {"live": g.get("live", 0), "listed": g.get("total", 0), "unknown": g.get("unknown", 0)}
        s |= {
            "orders": o["orders"],
            "orders_synced_to": o["synced_to"],
            "orders_problem": o["problem"],
        }
    return shops
