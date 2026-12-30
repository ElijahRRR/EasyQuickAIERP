"""改出价。"""

from sim.wiring.core.db import Conn
from sim.wiring.modules.submit.public import can, put, results

from . import service


class CannotBid(Exception):
    """没有这个计划，或者这个平台不会改出价。"""


def bid(conn: Conn, team_id: int, plan_id: int, cents: int) -> int:
    """只往账本里记一条，由 submit 去交。先锁住这个计划，点两下就是先后两条。"""
    plan = conn.execute(
        "select shop_id, code from ads.plans where team_id = %s and id = %s for update",
        (team_id, plan_id),
    ).fetchone()
    if plan is None:
        raise CannotBid("没有这个广告计划")
    if not can(service.platform(conn, team_id, plan["shop_id"]), "ad_bid"):
        raise CannotBid("这个平台不支持")
    # about 是给我们自己的账本看的。平台只认它自己的编号，写在内容里
    body = {"plan": plan["code"], "cents": cents}
    send = put(conn, team_id, plan["shop_id"], "ad_bid", f"ad_plan:{plan_id}", body)
    conn.execute(
        "update ads.plans set bid_send = %s, bid_state = 'asked', bid_why = null"
        " where team_id = %s and id = %s",
        (send, team_id, plan_id),
    )
    return send


def settled(conn: Conn, team_id: int, ids: list[int]) -> None:
    """改出价成没成。别的块交的，账本编号对不上，碰不到。后来又改过的，只认最后一条。"""
    for r in results(conn, team_id, ids):
        conn.execute(
            "update ads.plans set bid_state = %s, bid_why = %s"
            " where team_id = %s and bid_send = %s",
            ("done" if r["done"] else "refused", r["why"], team_id, r["id"]),
        )
