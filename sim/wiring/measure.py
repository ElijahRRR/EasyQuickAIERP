"""量两个数字，写进 README 用的。不在测试里跑。

    python -m sim.wiring.measure

一，喊一声要多久。二，慢活很吃 CPU 的时候，人在等的要等多久：同一个进程，和分成两个进程。
"""

import json
import os
import statistics
import subprocess
import sys
import time

import psycopg

from sim.wiring import database
from sim.wiring.core import db, events, queue

ADMIN = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
NAME = f"wiring_measure_{os.getpid()}"

#: 后台进程里跑的：慢活是一直算数，人点的记下几点开始做的
WORKER = """
import sys, time
from sim.wiring import run
from sim.wiring.core import db
from sim.wiring.modules.orders import jobs

def burn(team_id, shop_id):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        sum(range(1000))

def clicked(team_id, ids):
    with db.tx(db.shared()) as conn:
        conn.execute("insert into core.clicks values (%s, clock_timestamp())", (ids[0],))

jobs.check, jobs.review_now = burn, clicked
run.main("worker", *sys.argv[1:])
"""


def emit_cost(ids: int) -> float:
    """两个听的人。带上开事务和提交，取中间那个数，毫秒。"""
    took = []
    for _ in range(100):
        t = time.perf_counter()
        with db.tx(db.shared(), account="apply") as conn:
            events.emit(conn, "catalog.offers_changed", team_id=None, ids=list(range(ids)))
        took.append((time.perf_counter() - t) * 1000)
    return statistics.median(took)


def clicks(urls: dict[db.Account, str], split: bool) -> list[float]:
    """灌满吃 CPU 的慢活，隔半秒点一次，点 10 次，各等了多少毫秒。"""
    env = {**os.environ, "WIRING_URLS": json.dumps(urls), "WIRING_ALL_ROLE": f"{NAME}_all"}
    lanes = [["urgent"], ["normal", "slow"]] if split else [["urgent", "normal", "slow"]]
    command = [sys.executable, "-c", WORKER]
    running = [subprocess.Popen([*command, *some], env=env) for some in lanes]  # noqa: S603
    try:
        with psycopg.connect(database.at(ADMIN, NAME), autocommit=True) as owner:
            owner.execute("truncate jobs.procrastinate_jobs, core.clicks cascade")
            with db.tx(db.shared()) as conn:
                slow = [{"team_id": 1, "shop_id": n} for n in range(30)]
                queue.put(conn, [("orders.check", "slow", one) for one in slow])
            time.sleep(4)
            asked = []
            for n in range(10):
                asked.append(time.time())
                with db.tx(db.shared()) as conn:
                    queue.put_ids(conn, "orders.review_now", team_id=1, ids=[n])
                time.sleep(0.5)
            until = time.monotonic() + 40
            rows: list[tuple[int, float]] = []
            while len(rows) < len(asked) and time.monotonic() < until:
                time.sleep(0.5)
                rows = owner.execute("select n, extract(epoch from at) from core.clicks").fetchall()
            return sorted((float(at) - asked[n]) * 1000 for n, at in rows)
    finally:
        for p in running:
            p.kill()
            p.wait()


def main() -> None:
    try:
        urls, all_role = database.create(ADMIN, NAME)
        db.open_pools(urls, all_role)
        with psycopg.connect(database.at(ADMIN, NAME), autocommit=True) as owner:
            owner.execute("create table core.clicks (n int, at timestamptz)")
            owner.execute(f"grant insert on core.clicks to {NAME}_team")
        for n in (1, 100, 500, 5000):
            print(f"喊一声，{n} 个编号，两个听的人：{emit_cost(n):.1f} 毫秒")
        for split in (False, True):
            waits = clicks(urls, split)
            where = "分成两个进程" if split else "三条道在同一个进程"
            print(
                f"慢活吃 CPU，{where}：{len(waits)} 次，中间 {statistics.median(waits):.0f} 毫秒，"
                f"最久 {waits[-1]:.0f} 毫秒"
            )
    finally:
        db.close_pools()
        database.drop(ADMIN, NAME)


if __name__ == "__main__":
    main()
