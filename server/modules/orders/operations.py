"""拉订单。三种拉法，写进去的是同一段代码：

- 启用店铺时拉全部。沃尔玛最多给最近 180 天。
- 每 10 分钟拉变过的。
- 每天整段核对最近 45 天，看有没有漏的。
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from server.core import db, queue, runs
from server.core.actor import SYSTEM, Actor
from server.core.db import Conn
from server.core.runs import RunFailed, RunStopped
from server.modules.listings import service as listings
from server.modules.orders import review
from server.modules.shops import link
from server.platforms.errors import KeyRejected, PlatformError
from server.platforms.walmart import orders as walmart
from server.platforms.walmart.client import Walmart
from server.platforms.walmart.orders import Order, OrderLine

logger = logging.getLogger(__name__)

#: 离 180 天的边界留一小时，免得算上路上的时间正好超出去
HISTORY = timedelta(days=walmart.HISTORY_DAYS) - timedelta(hours=1)
CHECK = timedelta(days=45)
#: 拉“变过的”时往前多拉一点，防止两边时钟差一点、或者沃尔玛的修改时间晚一点才更新
OVERLAP = timedelta(hours=1)
#: 切到这么短还是超过一万单，就不是切时间能解决的了
SHORTEST = timedelta(hours=1)
#: 同时查几张订单的详情
DETAIL_THREADS = 8


@dataclass
class Tally:
    seen: int = 0
    added: int = 0
    changed: int = 0

    def __iadd__(self, other: "Tally") -> "Tally":
        self.seen += other.seen
        self.added += other.added
        self.changed += other.changed
        return self


def lock_name(shop_id: int) -> str:
    return f"shop:{shop_id}:orders"


def start_pull(conn: Conn, actor: Actor, team_id: int, shop_id: int) -> int:
    """排一次“拉全部订单”。已经在拉就返回那一次。调用前要先锁住店铺那一行。"""
    return _start(conn, actor, team_id, shop_id, "orders", "orders.pull_all", "urgent")


def start_check(conn: Conn, team_id: int, shop_id: int) -> int:
    """每天的整段核对。启用时那次没拉成的店，这里补拉全部，不然 45 天以前的就一直缺着。"""
    if _synced_to(conn, shop_id) is None:
        return start_pull(conn, SYSTEM, team_id, shop_id)
    return _start(conn, SYSTEM, team_id, shop_id, "orders.check", "orders.check", "normal")


def _synced_to(conn: Conn, shop_id: int) -> datetime | None:
    row = conn.execute(
        "select synced_to from order_marks where shop_id = %s", (shop_id,)
    ).fetchone()
    return row["synced_to"] if row else None


def _start(
    conn: Conn, actor: Actor, team_id: int, shop_id: int, kind: str, task: str, lane: queue.Lane
) -> int:
    if going := runs.active(conn, shop_id, kind):
        return going
    run_id = runs.create(conn, actor, team_id=team_id, shop_id=shop_id, kind=kind)
    queue.enqueue(
        conn,
        task,
        lock=lock_name(shop_id),
        lane=lane,
        team_id=team_id,
        shop_id=shop_id,
        run_id=run_id,
    )
    return run_id


def pull_all(team_id: int, shop_id: int, run_id: int, *, retry_in: int | None = None) -> None:
    """拉全部订单，有进度。"""
    _pull_window(team_id, shop_id, run_id, HISTORY, retry_in)


def check(team_id: int, shop_id: int, run_id: int, *, retry_in: int | None = None) -> None:
    """整段核对。stats 里的 added、changed 就是“每 10 分钟那次”漏掉的。"""
    _pull_window(team_id, shop_id, run_id, CHECK, retry_in)


def _pull_window(
    team_id: int, shop_id: int, run_id: int, span: timedelta, retry_in: int | None
) -> None:
    with runs.track(team_id, run_id, retry_in=retry_in) as progress:
        now = datetime.now(UTC)
        tally, total = Tally(), 0

        def on_page(conn: Conn, page_total: int | None, got: Tally) -> None:
            nonlocal total, tally
            total += page_total or 0
            tally += got
            progress.update(
                conn,
                done=tally.seen,
                total=max(total, tally.seen),
                orders=tally.seen,
                added=tally.added,
                changed=tally.changed,
            )

        with link.session(team_id, shop_id) as shop:
            _pull(shop, team_id, shop_id, now - span, now, None, on_page)
        with db.tx(db.team(team_id)) as conn:
            _mark(conn, team_id, shop_id, now, None)


def pull_changes(team_id: int, shop_id: int) -> Tally:
    """拉上次以后变过的。没成也不抛出去：10 分钟后还会再来，原因记在店铺上。"""
    now = datetime.now(UTC)
    with db.tx(db.team(team_id)) as conn:
        last = _synced_to(conn, shop_id)
    # 还没拉过全部的店，先等那一次；停了太久的，最多回到 180 天前
    if last is None:
        return Tally()
    since = max(last - OVERLAP, now - HISTORY)
    tally = Tally()

    def on_page(conn: Conn, total: int | None, got: Tally) -> None:
        nonlocal tally
        tally += got

    try:
        with link.session(team_id, shop_id) as shop:
            _pull(shop, team_id, shop_id, now - HISTORY, now, since, on_page)
    except RunStopped:
        return tally
    except RunFailed as e:
        logger.warning("店铺 %s 这次没拉到变过的订单：%s", shop_id, e.code)
        with db.tx(db.team(team_id)) as conn:
            _mark(conn, team_id, shop_id, None, e.reason)
        return tally
    with db.tx(db.team(team_id)) as conn:
        _mark(conn, team_id, shop_id, now, None)
        # 没有新订单也审一次：等着的价格可能过了一天，要再采
        review.start(conn, team_id)
    return tally


def _mark(
    conn: Conn, team_id: int, shop_id: int, synced_to: datetime | None, problem: str | None
) -> None:
    conn.execute(
        "insert into order_marks (shop_id, team_id, synced_to, problem) values (%s, %s, %s, %s)"
        " on conflict (shop_id) do update set tried_at = now(), problem = excluded.problem,"
        " synced_to = greatest(order_marks.synced_to, excluded.synced_to)",
        (shop_id, team_id, synced_to, problem),
    )


def _pull(
    shop: Walmart,
    team_id: int,
    shop_id: int,
    start: datetime,
    end: datetime,
    changed_since: datetime | None,
    on_page: Callable[[Conn, int | None, Tally], None],
) -> None:
    """拉一页存一页。订单和进度在同一个事务里，断在哪里都不会对不上。"""
    try:
        for page in walmart.pages(shop, start, end, changed_since=changed_since):
            orders = _confirm_dates(shop, team_id, shop_id, page.orders)
            with db.tx(db.team(team_id)) as conn:
                got = store(conn, team_id, shop_id, orders)
                on_page(conn, page.total, got)
                if got.added or got.changed:  # 不等全部拉完，新的单先审起来
                    review.start(conn, team_id)
    except walmart.TooMany as e:
        if end - start <= SHORTEST:
            raise RunFailed("too_many", "一小时里超过一万单，拉不下来") from e
        middle = start + (end - start) / 2
        # 先拉近的，人先看到新订单
        _pull(shop, team_id, shop_id, middle, end, changed_since, on_page)
        _pull(shop, team_id, shop_id, start, middle, changed_since, on_page)


@dataclass(frozen=True)
class Checked:
    order: Order
    #: 下单时间用详情接口核对过
    sure: bool


def _confirm_dates(shop: Walmart, team_id: int, shop_id: int, orders: list[Order]) -> list[Checked]:
    """列表给的下单时间约 2% 是错的，会给成别的订单的时间。没核对过的，用详情接口再取一次。"""
    with db.tx(db.team(team_id)) as conn:
        known = {
            r["po"]
            for r in conn.execute(
                "select po from orders where shop_id = %s and po = any(%s) and date_checked",
                (shop_id, [o.po for o in orders]),
            )
        }

    def confirm(order: Order) -> Checked:
        if order.po in known:
            return Checked(order, True)
        try:
            detail = walmart.one(shop, order.po)
        except KeyRejected:
            raise
        except PlatformError:
            detail = None
        if detail is None or detail.ordered_at is None:
            return Checked(order, False)  # 先存着，下次再核对
        return Checked(replace(order, ordered_at=detail.ordered_at), True)

    if len(known) == len(orders):
        return [Checked(o, True) for o in orders]
    with ThreadPoolExecutor(DETAIL_THREADS) as pool:
        return list(pool.map(confirm, orders))


_ORDER_COLS = [f.name for f in fields(Order) if f.name not in ("po", "lines", "ordered_at")]
_LINE_COLS = [f.name for f in fields(OrderLine) if f.name != "line_no"]


def _upsert(table: str, key: tuple[str, str], fixed: list[str], cols: list[str]) -> str:
    """有就更新、没有就加。空的不盖掉原来有的；一样的整行不写，“更新时间”才是真的更新时间。"""
    names = ["team_id", *key, *fixed, *cols]
    new = {c: f"coalesce(excluded.{c}, {table}.{c})" for c in cols}
    old_side = ", ".join(f"{table}.{c}" for c in cols)
    return (
        f"insert into {table} ({', '.join(names)})"
        f" values ({', '.join(['%s'] * len(names))})"
        f" on conflict ({', '.join(key)}) do update set"
        f" {', '.join(f'{c} = {v}' for c, v in new.items())}, updated_at = now()"
        f" where ({old_side}) is distinct from ({', '.join(new.values())})"
        " returning id, xmax = 0 as added"
    )


_ORDER_SQL = _upsert("orders", ("shop_id", "po"), [], _ORDER_COLS)
_LINE_SQL = _upsert("order_lines", ("order_id", "line_no"), ["shop_id"], _LINE_COLS)


def store(conn: Conn, team_id: int, shop_id: int, checked: list[Checked]) -> Tally:
    """存一页订单。重复存多少次都一样。"""
    if not checked:
        return Tally()
    pos = [c.order.po for c in checked]
    touched: dict[str, bool] = {}  # po -> 是不是新的
    for c in checked:
        row = conn.execute(
            _ORDER_SQL, (team_id, shop_id, c.order.po, *(getattr(c.order, k) for k in _ORDER_COLS))
        ).fetchone()
        if row:
            touched[c.order.po] = row["added"]
    # 下单时间单独写：核对过的定下来就不再改，没核对过的先放着
    with conn.cursor() as cur:
        cur.executemany(
            "update orders set ordered_at = %s, date_checked = %s"
            " where shop_id = %s and po = %s and not date_checked"
            " and (ordered_at, date_checked) is distinct from (%s, %s)",
            [
                (c.order.ordered_at, c.sure, shop_id, c.order.po, c.order.ordered_at, c.sure)
                for c in checked
            ],
        )
    ids = {
        r["po"]: r["id"]
        for r in conn.execute(
            "select id, po from orders where shop_id = %s and po = any(%s)", (shop_id, pos)
        )
    }
    for c in checked:
        for line in c.order.lines:
            row = conn.execute(
                _LINE_SQL,
                (team_id, ids[c.order.po], line.line_no, shop_id, *map(_cell, _values(line))),
            ).fetchone()
            if row:
                touched.setdefault(c.order.po, False)
    _fill_sources(conn, shop_id, list(ids.values()))
    added = sum(touched.values())
    return Tally(seen=len(pos), added=added, changed=len(touched) - added)


def _values(line: OrderLine) -> list[Any]:
    return [getattr(line, c) for c in _LINE_COLS]


def _cell(v: Any) -> Any:
    return Jsonb(v) if isinstance(v, dict) else v


def _fill_sources(conn: Conn, shop_id: int, order_ids: list[int]) -> None:
    """记下这一行的货源。记过就不再改：SKU 以后换了货源，旧订单还是当时那个。"""
    rows = conn.execute(
        "select id, sku from order_lines where order_id = any(%s) and source_asin is null",
        (order_ids,),
    ).fetchall()
    known = listings.sources(conn, shop_id, [r["sku"] for r in rows])
    # 在线商品里不知道的，看看以前的订单有没有人补过
    said = {
        r["sku"]: r["source_asin"]
        for r in conn.execute(
            "select distinct on (sku) sku, source_asin from order_lines"
            " where shop_id = %s and sku = any(%s) and source_asin is not null"
            " order by sku, id desc",
            (shop_id, [r["sku"] for r in rows if r["sku"] not in known]),
        )
    }
    known = said | known
    for r in rows:
        if asin := known.get(r["sku"]):
            conn.execute("update order_lines set source_asin = %s where id = %s", (asin, r["id"]))
