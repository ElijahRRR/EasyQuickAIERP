"""后台：三个听众，加上排活。用后台的账号，队列是 Procrastinate，和 sim/wiring 一样的跑法。

听众只拿到编号，自己去读最新的。所以重做一遍、先后颠倒都没关系。
"""

import argparse
import asyncio
import os
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import procrastinate

from sim.pipeline import ask
from sim.pipeline.base import follow_parent
from sim.pipeline.cards import wire
from sim.wiring.core import db, runtime
from sim.wiring.core.queue import LANES


def teams_with(ids: list[int]) -> list[int]:
    """哪几个团队的商品库里有这几个商品。报价是大家共用的，喊的时候不说是谁的。"""
    with db.tx(db.all_teams()) as conn:
        rows = conn.execute(
            "select distinct team_id from library.team_products where product_id = any(%s)", (ids,)
        )
        return [r["team_id"] for r in rows]


def copy_prices(ids: list[int], **_: Any) -> None:
    """商品库抄价格。一个团队一个事务。"""
    for team in teams_with(ids):
        with db.tx(db.team(team)) as conn:
            conn.execute("select library.copy_offers(%s)", (ids,))


def copy_words(ids: list[int], **_: Any) -> None:
    """资料变了：搜索的词重算，品牌和类目也在列表上，一起抄。"""
    with db.tx(db.shared()) as conn:
        conn.execute("select library.refresh_words(%s)", (ids,))
    copy_prices(ids)


#: 占位的审单。只记已经有结果的；手上的价比库里旧的，换成新的。做几遍、先后颠倒都一样
PRICES = (
    "insert into sim.order_prices as o"
    " (team_id, batch_id, key, outcome, cost_cents, seen_at)"
    " select w.team_id, w.batch_id, w.key, l.outcome, f.cost_cents, f.seen_at"
    " from sim.order_wants w join collect.pub_batch_log l"
    " on l.batch_id = w.batch_id and l.key = w.key and l.scope = w.zip"
    " left join catalog.pub_offers f on f.product_id = w.product_id and f.zip = w.zip"
    " where w.team_id = %(team)s"
    " and (w.batch_id = any(%(batches)s) or w.product_id = any(%(products)s))"
    " order by w.batch_id, w.key on conflict (batch_id, key) do update"
    " set outcome = excluded.outcome, cost_cents = excluded.cost_cents, seen_at = excluded.seen_at"
    " where o.seen_at < excluded.seen_at or o.seen_at is null and excluded.seen_at is not null"
)


def order_price(team_id: int, ids: list[int], **_: Any) -> None:
    """这一批采完了：把要的价记下来。"""
    with db.tx(db.team(team_id)) as conn:
        conn.execute(PRICES, {"team": team_id, "batches": ids, "products": []})


def order_again(ids: list[int], **_: Any) -> None:
    """价格变了：单子上有这几个商品的，换成新价。大多数时候一张都没有。"""
    with db.tx(db.all_teams()) as conn:
        rows = conn.execute(
            "select distinct team_id from sim.order_wants where product_id = any(%s)", (ids,)
        ).fetchall()
    for r in rows:
        with db.tx(db.team(r["team_id"])) as conn:
            conn.execute(PRICES, {"team": r["team_id"], "batches": [], "products": ids})


def note(ids: list[int], **_: Any) -> None:
    """故意会坏的。坏不坏看 sim.flaky 那一行。"""
    with db.tx(db.shared()) as conn:
        row = conn.execute("select broken from sim.flaky").fetchone()
        if row and row["broken"]:
            raise RuntimeError("这个听众坏了")
        conn.execute(
            "insert into sim.flaky_seen (product_id) select unnest(%s::bigint[])"
            " on conflict do nothing",
            (ids,),
        )


def fill(team_id: int, batch_id: int, **_: Any) -> None:
    done = False
    while not done:
        # 别人也在排同一批：这一段它排过了，退回去，从它排到的地方接着
        with suppress(ask.Taken), db.tx(db.team(team_id)) as conn:
            done = ask.fill(conn, team_id, batch_id)


TASKS: dict[str, tuple[str, Callable[..., None]]] = {
    "library.copy": ("normal", copy_prices),
    "library.words": ("normal", copy_words),
    "orders.price": ("urgent", order_price),
    "orders.again": ("normal", order_again),
    "flaky.note": ("slow", note),
    "collect.fill": ("normal", fill),
}


def build(url: str) -> procrastinate.App:
    app = procrastinate.App(
        connector=procrastinate.PsycopgConnector(conninfo=url, kwargs=db.CONNECT)
    )
    for name, (lane, fn) in TASKS.items():
        app.task(name=name, queue=lane, retry=procrastinate.RetryStrategy(max_attempts=2, wait=1))(
            fn
        )
    return app


def redo(conn: db.Conn) -> int:
    """修好了，没做成的重做一遍。"""
    return conn.execute(
        "select jobs.procrastinate_retry_job_v2(id, now(), null, null, null)"
        " from jobs.procrastinate_jobs where status = 'failed'"
    ).rowcount


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--few", action="store_true", help="少开几个线程")
    a = p.parse_args()
    follow_parent()
    wire()
    url = os.environ["EQE_DATABASE_URL"]
    db.open_pools({"team": url}, "eqe_g_all", max_size=12)
    app = build(url)

    async def rescue() -> None:
        """后台自己被杀、数据库重启时做到一半的，重新排队。"""
        while True:
            await asyncio.sleep(2)
            n = await runtime.rescue_stalled(app, seconds=15)  # 活着的每 10 秒报一次到
            if n:
                print(f"接着做上次没做完的 {n} 个", flush=True)

    async with app.open_async():
        helper = asyncio.create_task(rescue())
        lanes = dict.fromkeys(LANES, 2) if a.few else {"urgent": 3, "normal": 4, "slow": 1}
        try:
            await runtime.work(app, lanes)  # type: ignore[arg-type]
        finally:
            helper.cancel()


if __name__ == "__main__":
    asyncio.run(main())
