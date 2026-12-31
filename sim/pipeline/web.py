"""假装有几十个人在翻网页：用网页账号，每个线程一条连接，一次点击一个事务。

查法照 docs/plan/11-queries.md：先在列表那张表里取这一页的 50 个，再按编号去取标题和几点采的。
"""

import argparse
import json
import os
import random
import threading
import time
from collections import defaultdict
from pathlib import Path

import psycopg

from sim.pipeline.base import Conn, connect, follow_parent

PAGE = (
    "select id, product_id, cost_cents, up_cents, stock, days, state, state_reason, live_shops,"
    " sold_30 from library.team_products where team_id = %(t)s"
)
LISTS = {
    "商品库，刚加的在前": PAGE + " order by added_at desc, id desc limit 50",
    "商品库，卖得多的在前": PAGE + " order by sold_30 desc nulls last, id desc limit 50",
    "商品库，涨价多的在前": PAGE + " and up_cents > 0 order by up_cents desc, id desc limit 50",
    "商品库，便宜的在前": PAGE + " and cost_cents is not null order by cost_cents, id limit 50",
}
TITLES = (
    "select p.id, p.code, p.title, p.image, o.seen_at, o.stock_state, o.missing"
    " from catalog.pub_products p left join catalog.pub_offers o"
    " on o.product_id = p.id and o.zip = '10001' where p.id = any(%s)"
)
SEARCH = (
    "select t.id, t.cost_cents from library.search_titles(%(q)s, 10001) s(id)"
    " join library.team_products t on t.team_id = %(t)s and t.product_id = s.id"
    " order by t.added_at desc, t.id desc limit 50"
)
ORDERS = (
    "select o.id, o.po, o.status, o.stage, o.total_cents, o.sort_at, s.name"
    " from orders.orders o join shops.pub_shops s on s.team_id = o.team_id and s.id = o.shop_id"
    " where o.team_id = %(t)s order by o.sort_at desc, o.id desc limit 50"
)
LINES = "select order_id, sku, title, qty, verdict from orders.order_lines where order_id = any(%s)"


def click(conn: Conn, team: int, rng: random.Random) -> str:
    what = rng.choice((*LISTS, "搜标题", "订单列表", "订单列表"))
    with conn.transaction():
        conn.execute("select set_config('app.team_id', %s, true)", (str(team),))
        if what in LISTS:
            rows = conn.execute(LISTS[what], {"t": team}).fetchall()
            conn.execute(TITLES, ([r["product_id"] for r in rows],)).fetchall()
        elif what == "搜标题":
            word = rng.choice(("folding lamp", "northlake kettle", "soft blanket", "quillon mug"))
            conn.execute(SEARCH, {"t": team, "q": word}).fetchall()
        else:
            rows = conn.execute(ORDERS, {"t": team}).fetchall()
            conn.execute(LINES, ([r["id"] for r in rows],)).fetchall()
    return what


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--people", type=int, default=20)
    p.add_argument("--teams", type=int, required=True)
    p.add_argument("--seconds", type=float, required=True)
    p.add_argument("--think", type=float, default=0.5, help="点两下之间平均隔几秒")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    follow_parent()
    times: dict[str, list[float]] = defaultdict(list)
    errors: list[str] = []
    until = time.monotonic() + a.seconds

    def person(n: int) -> None:
        rng = random.Random(n)
        with connect(os.environ["EQE_DATABASE_URL"], autocommit=True) as conn:
            conn.execute("set statement_timeout = '5s'")
            while time.monotonic() < until:
                time.sleep(rng.expovariate(1 / a.think))
                began = time.perf_counter()
                try:
                    what = click(conn, 1 + n % a.teams, rng)
                except psycopg.Error as e:
                    errors.append(str(e).splitlines()[0])
                else:
                    times[what].append(time.perf_counter() - began)

    crowd = [threading.Thread(target=person, args=(n,)) for n in range(a.people)]
    for t in crowd:
        t.start()
    for t in crowd:
        t.join()
    a.out.write_text(json.dumps({"times": times, "errors": errors}))


if __name__ == "__main__":
    main()
