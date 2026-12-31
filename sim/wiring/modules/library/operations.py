"""写商品库。"""

from collections.abc import Mapping

from sim.wiring.core import events, queue
from sim.wiring.core.db import Conn


def add(conn: Conn, team_id: int, product_ids: list[int]) -> None:
    """加进商品库。

    价格不在这里抄：两边同时提交会漏，排一个自己的任务，提交以后再抄。
    别的模块放在列表上的数，新加的这几个还没有，喊一声让它们来补。
    """
    rows = conn.execute(
        "insert into library.items (team_id, product_id) select %s, unnest(%s::bigint[])"
        " on conflict do nothing returning product_id",
        (team_id, product_ids),
    ).fetchall()
    new = [r["product_id"] for r in rows]
    queue.put_ids(conn, "library.on_offers_changed", team_id=team_id, ids=new)
    events.emit(conn, "library.products_added", team_id=team_id, ids=new)


def copy_prices(conn: Conn, team_id: int, product_ids: list[int]) -> None:
    """先锁自己的行，再读对方最新的。

    合成一句不行：两个任务撞上时，后拿到锁的那个用的是等锁之前读到的旧价，会把新价盖掉。
    """
    conn.execute(
        "select 1 from library.items where team_id = %s and product_id = any(%s)"
        " order by product_id for update",
        (team_id, product_ids),
    )
    conn.execute(
        "update library.items i set cost_cents = o.price_cents, stock = o.stock,"
        " seen_at = o.seen_at, parser = o.parser from catalog.pub_offers o"
        " where i.team_id = %s and i.product_id = any(%s) and o.product_id = i.product_id"
        " and (i.seen_at, i.parser) is distinct from (o.seen_at, o.parser)",
        (team_id, product_ids),
    )


def put_metric(conn: Conn, code: str, values: Mapping[int, int]) -> None:
    """别的模块往列表上放一个数，只放得进自己这个事务的团队。

    code 要先在自己的迁移里 call library.add_metric 登记。不在商品库里的编号不管。
    """
    conn.execute(
        "select library.put_metric(%s, %s::bigint[], %s::int[])",
        (code, list(values), list(values.values())),
    )
