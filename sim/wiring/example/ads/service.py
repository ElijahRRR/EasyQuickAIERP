"""读写广告。"""

from typing import Any

from psycopg.types.json import Jsonb

from sim.wiring.core.db import Conn


def save(conn: Conn, team_id: int, shop_id: int, rows: list[dict[str, Any]]) -> list[int]:
    """平台说的原样盖上去，重做一遍结果一样。返回碰到了哪几个商品。"""
    done = conn.execute(
        "insert into ads.plans as p"
        " (team_id, shop_id, code, product_id, spent_cents, sold_cents)"
        " select %s, %s, r.plan, o.product_id, r.spent_cents, r.sold_cents"
        " from jsonb_to_recordset(%s)"
        " as r(plan text, product text, spent_cents integer, sold_cents integer)"
        " join catalog.pub_offers o on o.code = r.product order by r.plan"
        " on conflict (team_id, shop_id, code) do update"
        " set spent_cents = excluded.spent_cents, sold_cents = excluded.sold_cents"
        " returning product_id",
        (team_id, shop_id, Jsonb(rows)),
    )
    return [r["product_id"] for r in done]


def spent(conn: Conn, team_id: int, ids: list[int]) -> dict[int, int]:
    """各花了多少。没投过广告的不给数，列表上就是空，不写 0。"""
    rows = conn.execute(
        "select product_id, sum(spent_cents)::int as cents from ads.plans"
        " where team_id = %s and product_id = any(%s) group by product_id",
        (team_id, ids),
    )
    return {r["product_id"]: r["cents"] for r in rows}


_PLANS = (
    "select p.id, p.shop_id, s.platform, p.product_id, p.spent_cents, p.sold_cents, p.bid_state,"
    " p.bid_why from ads.plans p join shops.pub_shops s on s.team_id = p.team_id"
    " and s.id = p.shop_id where p.team_id = %(team)s"
)


def plans(
    conn: Conn, team_id: int, shop_id: int | None, product_id: int | None
) -> list[dict[str, Any]]:
    return conn.execute(
        _PLANS + " and (%(shop)s::bigint is null or p.shop_id = %(shop)s)"
        " and (%(product)s::bigint is null or p.product_id = %(product)s) order by p.id limit 50",
        {"team": team_id, "shop": shop_id, "product": product_id},
    ).fetchall()


def todo(conn: Conn, team_id: int) -> list[dict[str, Any]]:
    """花了 10 块以上、一单都没有的。改过出价的不算，平台没收的又回来。"""
    return conn.execute(
        _PLANS + " and p.spent_cents > 1000 and p.sold_cents = 0"
        " and coalesce(p.bid_state, 'refused') = 'refused' order by p.id limit 50",
        {"team": team_id},
    ).fetchall()


def platform(conn: Conn, team_id: int, shop_id: int) -> str:
    row = conn.execute(
        "select platform from shops.pub_shops where team_id = %s and id = %s", (team_id, shop_id)
    ).fetchone()
    assert row is not None
    return str(row["platform"])


# 下面三个给“从头算一遍”用：听的每一件事，各要重做哪几个


def never_pulled(conn: Conn, team_id: int) -> list[int]:
    """在用、一个广告计划都没有的店。"""
    rows = conn.execute(
        "select s.id from shops.pub_shops s where s.team_id = %s and s.status = 'active'"
        " and not exists (select 1 from ads.plans p where p.team_id = s.team_id"
        " and p.shop_id = s.id)",
        (team_id,),
    )
    return [r["id"] for r in rows]


def products(conn: Conn, team_id: int) -> list[int]:
    """在商品库里的商品。"""
    sql = "select product_id as id from library.pub_items where team_id = %s"
    return [r["id"] for r in conn.execute(sql, (team_id,))]


def asked(conn: Conn, team_id: int) -> list[int]:
    """改出价还没听到结果的，账本里是哪几条。"""
    sql = "select bid_send as id from ads.plans where team_id = %s and bid_state = 'asked'"
    return [r["id"] for r in conn.execute(sql, (team_id,))]
