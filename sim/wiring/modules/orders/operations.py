"""写订单。"""

from sim.wiring.core import db, queue
from sim.wiring.core.db import Conn
from sim.wiring.modules.orders.rules import verdict
from sim.wiring.platforms import NO, read


def pull(team_id: int, shop_id: int, checked: bool = False) -> None:
    """拉一家店的订单，记下拉过了。等平台的时候不占着事务。小样只记时间，不存单。"""
    with db.tx(db.team(team_id)) as conn:
        row = conn.execute(
            "select platform from shops.pub_shops where team_id = %s and id = %s",
            (team_id, shop_id),
        ).fetchone()
    assert row is not None
    if read.of(row["platform"]).pull_orders(shop_id) == NO:
        return
    with db.tx(db.team(team_id)) as conn:
        conn.execute(
            "insert into orders.pulls as p (team_id, shop_id, checked_at)"
            " values (%s, %s, case when %s then now() end) on conflict (team_id, shop_id)"
            " do update set checked_at = coalesce(excluded.checked_at, p.checked_at)",
            (team_id, shop_id, checked),
        )


def add(conn: Conn, team_id: int, shop_id: int, product_id: int, sold_cents: int) -> int:
    """来了一单。判不判得出来、卖过几单，提交以后由自己的任务去算。"""
    row = conn.execute(
        "insert into orders.lines (team_id, shop_id, product_id, sold_cents)"
        " values (%s, %s, %s, %s) returning id",
        (team_id, shop_id, product_id, sold_cents),
    ).fetchone()
    assert row is not None
    queue.put_ids(conn, "orders.on_offers_changed", team_id=team_id, ids=[product_id])
    queue.put_ids(conn, "orders.count_sold", team_id=team_id, ids=[product_id])
    return int(row["id"])


def judge(conn: Conn, team_id: int, product_ids: list[int]) -> None:
    """先锁自己的行，再读对方最新的，理由见 library 的 copy_prices。"""
    mine = conn.execute(
        "select id, product_id, sold_cents from orders.lines"
        " where team_id = %s and product_id = any(%s) order by id for update",
        (team_id, product_ids),
    ).fetchall()
    if not mine:
        return
    offers = {
        r["product_id"]: r
        for r in conn.execute(
            "select product_id, price_cents, stock from catalog.pub_offers"
            " where product_id = any(%s)",
            ([m["product_id"] for m in mine],),
        )
    }
    none = {"price_cents": None, "stock": None}
    seen = [offers.get(m["product_id"], none) for m in mine]
    conn.execute(
        "update orders.lines l set verdict = v.verdict, cost_cents = v.cost"
        " from unnest(%s::bigint[], %s::text[], %s::int[]) as v(id, verdict, cost)"
        " where l.team_id = %s and l.id = v.id"
        " and (l.verdict, l.cost_cents) is distinct from (v.verdict, v.cost)",
        (
            [m["id"] for m in mine],
            [
                verdict(m["sold_cents"], o["price_cents"], o["stock"])
                for m, o in zip(mine, seen, strict=True)
            ],
            [o["price_cents"] for o in seen],
            team_id,
        ),
    )
