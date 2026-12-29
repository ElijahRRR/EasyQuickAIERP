"""采集：谁要采什么、采集进程来领、采完写回来。

采集进程本身是第 3 步。这里是它和其他几块之间的接口，先做了审单要用的部分。
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from server.core import db, queue
from server.core.db import Conn
from server.modules.collect.service import Pair

#: 领走这么久没回音，就当那个采集进程没了，别的进程可以接着领
LEASE = timedelta(minutes=3)
#: 一轮连着试 3 次，隔 5 分钟再来一轮，一共 3 轮
TRIES_A_ROUND, ROUNDS, REST = 3, 3, timedelta(minutes=5)
#: 换个时间、换个线路可能就好了的
WORTH_RETRY = {
    "network",
    "timeout",
    "blocked",
    "captcha",
    "zip_switch_failed",
    "zip_not_effective",
    "session_not_ready",
    "unknown",
}
#: 人在等的先采
REVIEW_FIRST = 100


@dataclass(frozen=True)
class Job:
    id: int
    team_id: int
    asin: str
    zip: str


@dataclass(frozen=True)
class Found:
    """采到的。空是没采到，不许写 0。"""

    title: str | None = None
    brand: str | None = None
    image: str | None = None
    price: Decimal | None = None
    shipping: Decimal | None = None
    stock: int | None = None
    days: int | None = None
    channel: Literal["FBA", "FBM"] | None = None
    seller: str | None = None
    availability: Literal["in_stock", "out_of_stock", "unavailable", "no_buybox"] | None = None


@dataclass(frozen=True)
class Result:
    job: Job
    #: got 采到，gone 亚马逊上没有，variant 打开的是别的规格，failed 没采到
    state: Literal["got", "partial", "gone", "variant", "failed"]
    reason_code: str | None = None
    found: Found | None = None
    seen_at: datetime | None = None


def want(conn: Conn, team_id: int, pairs: set[Pair]) -> int:
    """审单要这些组合的价格。已经在排队的不重复排。返回新排了几个。"""
    asins, zips = [a for a, _ in sorted(pairs)], [z for _, z in sorted(pairs)]
    return conn.execute(
        "insert into collect_items (team_id, asin, zip, purpose, priority)"
        " select %s, asin, zip, 'review', %s from unnest(%s::text[], %s::text[]) as w(asin, zip)"
        " on conflict do nothing",
        (team_id, REVIEW_FIRST, asins, zips),
    ).rowcount


def claim(worker: str, limit: int = 50) -> list[Job]:
    """采集进程来领活。几个进程同时领，不会领到同一个。"""
    with db.tx(db.all_teams()) as conn:
        teams = conn.execute(
            "select team_id from collect_items"
            " where state = 'waiting' and not_before <= now()"
            " or state = 'running' and lease_until < now()"
            " group by team_id order by max(priority) desc, min(id)"
        ).fetchall()
    jobs: list[Job] = []
    for t in teams:
        if len(jobs) >= limit:
            break
        with db.tx(db.team(t["team_id"])) as conn:
            rows = conn.execute(
                "update collect_items set state = 'running', worker = %s, tries = tries + 1,"
                " lease_until = now() + %s where id in ("
                "  select id from collect_items"
                "   where state = 'waiting' and not_before <= now()"
                "      or state = 'running' and lease_until < now()"
                "   order by priority desc, id limit %s for update skip locked)"
                " returning id, team_id, asin, zip",
                (worker, LEASE, limit - len(jobs)),
            ).fetchall()
            jobs += [Job(**r) for r in rows]
    return jobs


def finish(results: list[Result]) -> None:
    """采完一批写回来，并接着做下一件：审单要的，马上去机审。一个团队一个事务。"""
    for team_id in sorted({r.job.team_id for r in results}):
        # 按商品排好再写。几个进程同时写同一批商品时，顺序一样就不会互相等死
        mine = sorted(
            (r for r in results if r.job.team_id == team_id), key=lambda r: (r.job.asin, r.job.zip)
        )
        with db.tx(db.team(team_id)) as conn:
            for r in mine:
                _finish(conn, r)
            queue.enqueue(
                conn, "orders.review", lock=f"team:{team_id}:review", lane="urgent", team_id=team_id
            )


def _finish(conn: Conn, r: Result) -> None:
    if r.found and r.state in ("got", "partial"):
        _store(conn, r.job, r.found, r.seen_at or datetime.now(UTC))
        r = replace(r, state="got" if _whole(r.found) else "partial")
    row = conn.execute(
        "select tries from collect_items where id = %s and state = 'running' for update",
        (r.job.id,),
    ).fetchone()
    if row is None:
        return  # 太久没回音，已经被别的进程接走了。采到的价格照样有用，上面已经存了
    if (
        r.state == "failed"
        and r.reason_code in WORTH_RETRY
        and row["tries"] < TRIES_A_ROUND * ROUNDS
    ):
        rest = REST if row["tries"] % TRIES_A_ROUND == 0 else timedelta()
        conn.execute(
            "update collect_items set state = 'waiting', reason_code = %s, not_before = now() + %s"
            " where id = %s",
            (r.reason_code, rest, r.job.id),
        )
        return
    conn.execute(
        "update collect_items set state = %s, reason_code = %s, finished_at = now() where id = %s",
        (r.state, r.reason_code, r.job.id),
    )


def _whole(f: Found) -> bool:
    return None not in (f.price, f.shipping, f.days, f.channel)


def _store(conn: Conn, job: Job, f: Found, seen_at: datetime) -> None:
    # 商品资料：这次没采到的，留着上次的
    conn.execute(
        "insert into products (asin, title, brand, image) values (%s, %s, %s, %s)"
        " on conflict (asin) do update set title = coalesce(excluded.title, products.title),"
        " brand = coalesce(excluded.brand, products.brand),"
        " image = coalesce(excluded.image, products.image), updated_at = now()",
        (job.asin, f.title, f.brand, f.image),
    )
    # 价格：整份换掉。这次没采到运费就是空，不能拿上次的顶，那是两个时间的价
    conn.execute(
        "insert into product_offers (asin, zip, price, shipping, stock, days, channel, seller,"
        " availability, seen_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " on conflict (asin, zip) do update set price = excluded.price,"
        " shipping = excluded.shipping, stock = excluded.stock, days = excluded.days,"
        " channel = excluded.channel, seller = excluded.seller,"
        " availability = excluded.availability, seen_at = excluded.seen_at"
        " where product_offers.seen_at <= excluded.seen_at",
        (
            job.asin,
            job.zip,
            f.price,
            f.shipping,
            f.stock,
            f.days,
            f.channel,
            f.seller,
            f.availability,
            seen_at,
        ),
    )
