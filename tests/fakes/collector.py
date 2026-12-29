"""假的采集进程，给演示用：领走要采的，过一两秒写回一个编出来的结果。

各种情况都有一点：采到了、标题不像、亚马逊不卖了、被拦了要再试、没采到运费。
真的采集进程是第 3 步。
"""

import logging
import random
import time
import zlib
from decimal import Decimal
from typing import Any

from server.core import db
from server.modules.collect import operations as collect
from server.modules.collect.operations import Found, Job, Result
from server.modules.orders import review

logger = logging.getLogger(__name__)


def forever() -> None:
    while True:
        try:
            _give_sources()
            collect.finish([_look(j) for j in collect.claim("demo", 8)])
        except Exception as e:  # 演示用的，出错就等下一轮
            logger.warning("假采集出错：%s", e)
        time.sleep(1.5)


def _give_sources() -> None:
    """真的系统里，货源是上架时记下来的。演示的店没上过架，这里替它编。留几个不知道的。"""
    with db.tx(db.all_teams()) as conn:
        rows = conn.execute(
            "select id, team_id, sku from order_lines"
            " where source_asin is null and machine_verdict is not null"
        ).fetchall()
    known = [r for r in rows if _number(r["sku"]) % 14]
    for team_id in {r["team_id"] for r in known}:
        with db.tx(db.team(team_id)) as conn:
            for r in known:
                if r["team_id"] == team_id:
                    asin = f"B0{zlib.crc32(r['sku'].encode()):08X}"
                    conn.execute(
                        "update order_lines set source_asin = %s where id = %s", (asin, r["id"])
                    )
            review.start(conn, team_id)


def _number(text: str) -> int:
    return zlib.crc32(text.encode())


def _look(job: Job) -> Result:
    with db.tx(db.team(job.team_id)) as conn:
        row: dict[str, Any] = conn.execute(
            "select title, amount from order_lines where source_asin = %s limit 1", (job.asin,)
        ).fetchone() or {"title": "Example product", "amount": Decimal(40)}
    kind = _number(job.asin) % 20
    rng = random.Random(job.asin + job.zip)  # noqa: S311
    if kind == 1:
        return Result(job, "gone", "gone")
    if kind == 2:
        return Result(job, "failed", "blocked")
    title = row["title"] or ""
    price = (row["amount"] * Decimal(rng.randint(48, 84)) / 100).quantize(Decimal("0.01"))
    if kind == 3:
        return Result(job, "got", found=Found(title=title, availability="unavailable"))
    found = Found(
        title=title.replace("Example", "Sample Home Decorative") if kind in (4, 5) else title,
        price=price,
        shipping=None if kind == 6 else Decimal(rng.choice(["0", "0", "0", "5.99"])),
        stock=rng.randint(1, 40),
        days=rng.choice([2, 2, 3, 4, 5, 6, 10 if kind == 7 else 3]),
        channel=rng.choice(["FBA", "FBA", "FBM"]),  # type: ignore[arg-type]
        seller="Example Seller Co",
        availability="in_stock",
    )
    return Result(job, "got", found=found)
