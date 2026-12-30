"""读订单。"""

from typing import Any

from sim.wiring.core.db import Conn
from sim.wiring.modules.shops.public import active
from sim.wiring.platforms import read


def lines(conn: Conn, team_id: int, shop_id: int | None = None) -> list[dict[str, Any]]:
    """店名用公开视图连一下，一条查询出来。"""
    return conn.execute(
        "select l.id, s.name as shop, l.product_id, l.sold_cents, l.cost_cents, l.verdict"
        " from orders.lines l join shops.pub_shops s on s.team_id = l.team_id and s.id = l.shop_id"
        " where l.team_id = %(team)s and (%(shop)s::bigint is null or l.shop_id = %(shop)s)"
        " order by l.id desc limit 50",
        {"team": team_id, "shop": shop_id},
    ).fetchall()


def count(conn: Conn, team_id: int, product_id: int) -> int:
    row = conn.execute(
        "select count(*) as n from orders.lines where team_id = %s and product_id = %s",
        (team_id, product_id),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def sold(conn: Conn, team_id: int, product_ids: list[int]) -> dict[int, int]:
    """各卖过几单。没卖过就是 0，这个 0 是真的数出来的。"""
    rows = conn.execute(
        "select p as product_id, count(l.id) as n from unnest(%s::bigint[]) p"
        " left join orders.lines l on l.team_id = %s and l.product_id = p group by p",
        (product_ids, team_id),
    )
    return {r["product_id"]: r["n"] for r in rows}


def to_pull(conn: Conn) -> list[dict[str, Any]]:
    """要拉订单的店，全部团队的。平台没有订单这件事的，不排。"""
    return [s for s in active(conn) if read.can(s["platform"], "pull_orders")]


# 下面三个给“从头算一遍”用：听的每一件事，各要重做哪几个


def ordered(conn: Conn, team_id: int) -> list[int]:
    """有订单的商品。"""
    sql = "select distinct product_id as id from orders.lines where team_id = %s"
    return [r["id"] for r in conn.execute(sql, (team_id,))]


def never_pulled(conn: Conn, team_id: int) -> list[int]:
    """在用、还没拉过单的店。"""
    rows = conn.execute(
        "select s.id, s.platform from shops.pub_shops s where s.team_id = %s"
        " and s.status = 'active' and not exists (select 1 from orders.pulls p"
        " where p.team_id = s.team_id and p.shop_id = s.id)",
        (team_id,),
    )
    return [r["id"] for r in rows if read.can(r["platform"], "pull_orders")]


def in_library(conn: Conn, team_id: int) -> list[int]:
    """在商品库里的商品。"""
    sql = "select product_id as id from library.pub_items where team_id = %s"
    return [r["id"] for r in conn.execute(sql, (team_id,))]
