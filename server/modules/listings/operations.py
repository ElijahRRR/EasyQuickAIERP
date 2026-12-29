"""拉在线商品：先拉商品，再拉库存，完整拉完才把没见到的标出来。"""

from datetime import datetime

from psycopg.types.json import Jsonb

from server.core import db, queue, runs
from server.core.actor import Actor
from server.core.db import Conn
from server.core.runs import RunFailed
from server.modules.shops import link
from server.platforms.walmart import items as walmart
from server.platforms.walmart.items import Item

KIND = "listings"


def start_pull(
    conn: Conn, actor: Actor, team_id: int, shop_id: int, *, lane: queue.Lane = "normal"
) -> int:
    """排一次。已经在拉就返回那一次。调用前要先锁住店铺那一行。"""
    if going := runs.active(conn, shop_id, KIND):
        return going
    run_id = runs.create(conn, actor, team_id=team_id, shop_id=shop_id, kind=KIND)
    queue.enqueue(
        conn,
        "listings.pull",
        lock=f"shop:{shop_id}:listings",
        lane=lane,
        team_id=team_id,
        shop_id=shop_id,
        run_id=run_id,
    )
    return run_id


def pull(team_id: int, shop_id: int, run_id: int, *, retry_in: int | None = None) -> None:
    with (
        runs.track(team_id, run_id, retry_in=retry_in) as progress,
        link.session(team_id, shop_id) as shop,
    ):
        with db.tx(db.team(team_id)) as conn:
            row = conn.execute(
                "select now() as at, (select count(*) from listings"
                " where shop_id = %s and missing_since is null) as before",
                (shop_id,),
            ).fetchone()
        assert row is not None
        started, before = row["at"], row["before"]

        total: int | None = None
        seen: set[str] = set()
        for page in walmart.pages(shop):
            total = page.total if total is None else total
            seen.update(i.sku for i in page.items)
            goal = max(total or 0, len(seen))
            with db.tx(db.team(team_id)) as conn:
                store(conn, team_id, shop_id, page.items, started)
                # 商品和库存各算一半，进度条不会到一半就满
                progress.update(conn, done=len(seen), total=goal * 2, phase="商品", goods=len(seen))
        if not seen and before:
            # 沃尔玛偶尔会对有货的店说“一个都没有”。信了它，整家店都会被标成见不到
            raise RunFailed(
                "odd_reply",
                f"沃尔玛说一个商品都没有，上次有 {before} 个，这次不算数",
                worth_retry=True,
            )

        stocked = 0
        for stock in walmart.stock_pages(shop):
            stocked += len(stock)
            with db.tx(db.team(team_id)) as conn:
                store_stock(conn, shop_id, stock, started)
                progress.update(
                    conn, done=len(seen) + min(stocked, len(seen)), phase="库存", stocked=stocked
                )

        with db.tx(db.team(team_id)) as conn:
            gone = conn.execute(
                "update listings set missing_since = %s, updated_at = now()"
                " where shop_id = %s and missing_since is null and last_seen_at < %s",
                (started, shop_id, started),
            ).rowcount
            progress.update(conn, done=len(seen) * 2, total=len(seen) * 2, gone=gone)


_COLS = (
    "wpid",
    "upc",
    "gtin",
    "title",
    "shelf",
    "product_type",
    "price",
    "currency",
    "published",
    "lifecycle",
    "reasons",
)
_SQL = (
    f"insert into listings (team_id, shop_id, sku, last_seen_at, {', '.join(_COLS)})"
    f" values (%s, %s, %s, %s, {', '.join(['%s'] * len(_COLS))})"
    " on conflict (shop_id, sku) do update set"
    " last_seen_at = excluded.last_seen_at, missing_since = null,"
    + ", ".join(f" {c} = excluded.{c}" for c in _COLS)
    # 每次都会动 last_seen_at，但内容真的变了才动 updated_at
    + ", updated_at = case when ("
    + ", ".join(f"listings.{c}" for c in _COLS)
    + ") is distinct from ("
    + ", ".join(f"excluded.{c}" for c in _COLS)
    + ") or listings.missing_since is not null then now() else listings.updated_at end"
)


def store(conn: Conn, team_id: int, shop_id: int, items: list[Item], at: datetime) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            _SQL,
            [(team_id, shop_id, i.sku, at, *(getattr(i, c) for c in _COLS)) for i in items],
        )


def store_stock(conn: Conn, shop_id: int, stock: dict[str, dict[str, int]], at: datetime) -> None:
    """合计和每个仓库的数一起写。没读到的 SKU 不在 stock 里，保留上次的。"""
    with conn.cursor() as cur:
        cur.executemany(
            "update listings set stock = %s, node_stock = %s, stock_seen_at = %s"
            " where shop_id = %s and sku = %s",
            [(sum(n.values()), Jsonb(n), at, shop_id, sku) for sku, n in stock.items()],
        )
