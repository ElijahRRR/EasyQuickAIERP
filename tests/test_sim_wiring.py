"""接线小样的证明。用真的 PostgreSQL，三个账号和正式系统一样分开。

证明三件事：改坏一块，别的照跑；加一个新功能，不用改旧文件；接错了合不进去。
见 sim/wiring/README.md。

有哪几块、几点跑什么、挂在哪几页，都从登记卡上收，加一块不用改这个文件。
想看量出来的数字：uv run pytest tests/test_sim_wiring.py -s
"""

import asyncio
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

import procrastinate
import psycopg
import pytest
from fastapi.testclient import TestClient

from sim.wiring import checks, database, impact, links
from sim.wiring import map as picture
from sim.wiring.core import db, events, queue, registry, runtime, switches, web
from sim.wiring.core.card import Card, Do, Event
from sim.wiring.platforms import limits
from sim.wiring.platforms.find import find

ADMIN = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
NAME = f"wiring_{os.getpid()}"
REPO = Path(__file__).resolve().parents[1]
CARDS = [c for c in registry.read() if not c.gone]
MODULES = [c.name for c in CARDS]
#: 小样自己的六块。写死的结果只对它们说，后来加的不管
BASE = {"shops", "collect", "catalog", "submit", "library", "orders"}
#: 登记“种类”的表是迁移写的，清数据时不清
KEEP = {"library.metrics", "shops.platforms", *(t for c in CARDS for t in c.open_lists)}
TIMED = [f"{c.name}.{e.run}" for c in CARDS for e in c.every]
PAGES = sorted({b.page for c in CARDS for b in c.blocks})
#: 平常的一天里：采到的，加进商品库的，有订单的
SEEN, LISTED, SOLD = list(range(1, 34)), list(range(1, 31)), [*range(1, 11), 31]

METRICS = "select code, owner from library.metrics"

type Shot = dict[str, list[dict[str, Any]]]


@dataclass
class World:
    """一套干净的数据，和常用的几个动作。"""

    urls: dict[db.Account, str]
    owner: psycopg.Connection[Any]
    client: TestClient
    app: procrastinate.App
    teams: list[int] = field(default_factory=list)
    shops: int = 0

    def collected(self, codes: list[int], cents: int, stock: int = 9, day: int = 1) -> None:
        """采集交来一份，写入者写进去。"""
        self.deliver(codes, cents, stock, day)
        registry.code("collect", "public").write_all()

    def deliver(self, codes: list[int], cents: int, stock: int = 9, day: int = 1) -> None:
        body = [
            {
                "code": f"B{n:09}",
                "title": f"示例 {n}",
                "price_cents": cents + n,
                "stock": stock,
                "seen_at": f"2026-01-{day:02}T00:00:00Z",
                "parser": 1,
            }
            for n in codes
        ]
        parcel = {"parcel": str(uuid.uuid4()), "kind": "offer", "body": body}
        assert self.client.post("/api/collect/parcels", json=parcel).is_success

    def shop(self, team: int, enabled: bool = True) -> int:
        with db.tx(db.team(team)) as conn:
            ops = registry.code("shops", "operations")
            self.shops += 1
            shop: int = ops.add(conn, team, f"示例店 {self.shops}")
            if enabled:
                ops.enable(conn, team, shop)
        return shop

    def reprice(self, shop: int, cents: int) -> None:
        """人点了改价。"""
        price = {"action": "price", "about": "listing:1", "body": {"cents": cents}}
        assert self.client.post("/api/submit/sends", json={"shop_id": shop, **price}).is_success

    def work(self) -> None:
        """把排着的都做完。一件会引出下一件，所以要做到真的没有了。"""
        self.app.periodic_registry.periodic_tasks.clear()
        todo = "select exists (select 1 from jobs.procrastinate_jobs where status = 'todo')"
        while self.owner.execute(todo).fetchone()[0]:  # type: ignore[index]
            asyncio.run(runtime.work(self.app, wait=False))

    def tick(self, *names: str) -> None:
        """到点了。"""
        with db.tx(db.shared()) as conn:
            queue.put(conn, [(f"{n}.all", "normal", {"timestamp": 0}) for n in names])

    def rows(self, sql: str) -> list[Any]:
        return self.owner.execute(sql).fetchall()

    def switch(self, module: str, on: bool, team: int | None = None) -> None:
        with db.tx(db.shared()) as conn:
            if on:
                switches.turn_on(conn, module, "示例管理员", team)
            else:
                switches.turn_off(conn, module, "试一下", "示例管理员", team)

    def wipe(self) -> None:
        """各块的表都清空，编号从头来。团队留着。"""
        tables = {t for c in registry.current().cards.values() for t in c.tables} - KEEP
        self.owner.execute(
            f"truncate {', '.join(sorted(tables))}, core.failures, jobs.procrastinate_jobs"
            " restart identity cascade"
        )
        self.shops = 0

    def shot(self) -> Shot:
        """每张表现在的样子。自动编号、时间只看有没有：几个任务一起做，谁先谁后每次不一样。

        商品库列表上别的模块算的数，单独拿出来，名字是“谁 的数 哪一个”。
        """
        out: Shot = {}
        dull = set(self.rows(DULL))
        cards = registry.current().cards.values()
        for table in sorted(t for c in cards for t in c.tables):
            rows = self.rows(f"select to_jsonb(t) from {table} t")
            out[table] = [
                {k: v is not None if (table, k) in dull else _no_id(v) for k, v in r[0].items()}
                for r in rows
            ]
        for code, owner in self.rows(METRICS):
            out[f"{owner} 的数 {code}"] = [
                {"product_id": r["product_id"], "team_id": r["team_id"], code: r.pop(code)}
                for r in out["library.items"]
            ]
        for rows in out.values():
            rows.sort(key=lambda r: json.dumps(r, sort_keys=True))
        return out


#: 每次不一样的列。采到的时间是测试自己给的，照样比
DULL = """
select attrelid::regclass::text, attname::text from pg_attribute
 where attidentity <> '' or atttypid = 'uuid'::regtype
    or atttypid = 'timestamptz'::regtype and attname <> 'seen_at'
"""


def _no_id(value: Any) -> Any:
    """账本里写的“对着什么”，后面也是自动编号：ad_plan:9。"""
    return re.sub(r"\b([a-z_]+:)\d+", r"\1几", value) if isinstance(value, str) else value


@pytest.fixture(scope="module")
def urls() -> Iterator[dict[db.Account, str]]:
    database.drop(ADMIN, NAME)
    urls, all_role = database.create(ADMIN, NAME)
    db.open_pools(urls, all_role)
    yield urls
    db.close_pools()
    database.drop(ADMIN, NAME)


@pytest.fixture
def world(urls: dict[db.Account, str]) -> Iterator[World]:
    registry.use(None)
    # 队列的触发器要靠 search_path 找自己的表，管理员动它的表也一样
    with psycopg.connect(
        database.at(ADMIN, NAME), autocommit=True, options="-c search_path=jobs"
    ) as owner:
        tables = checks.facts(owner).tables - KEEP
        owner.execute(
            f"truncate {', '.join(sorted(tables))}, jobs.procrastinate_jobs,"
            " jobs.procrastinate_workers restart identity cascade"
        )
        app = runtime.build(urls["team"], procrastinate.RetryStrategy(max_attempts=1, wait=0))
        client = TestClient(web.make_app(), raise_server_exceptions=False)
        w = World(urls, owner, client, app)
        for n in (1, 2, 3):
            row = owner.execute(
                "insert into core.teams (name) values (%s) returning id", (f"示例团队 {n}",)
            ).fetchone()
            assert row
            w.teams.append(row[0])
        client.headers["X-Team"] = str(w.teams[0])
        yield w
    registry.use(None)


def background(module: str) -> list[tuple[Any, str]]:
    """这个模块在后台做的每件事：任务、听事件、定时、替收件箱写。"""
    card = registry.current().cards[module]
    found = [(registry.code(module, "jobs"), run) for run in card.jobs]
    return found + [(registry.code(module, "public"), fn) for fn in card.handles.values()]


def wait_for(done: Callable[[], bool], what: str) -> None:
    until = time.monotonic() + 30
    while not done():
        assert time.monotonic() < until, f"等了 30 秒，还没有{what}"
        time.sleep(0.01)


def say(text: str) -> None:
    """量出来的数字。加 -s 才看得到。"""
    sys.stdout.write(f"\n{text}")


def owns(module: str, shot: Shot) -> set[str]:
    """哪些是它写的：自己的表，和放在商品库列表上的数。"""
    tables = registry.current().cards[module].tables
    return {name for name in shot if name in tables or name.startswith(f"{module} 的数")}


def boom(*_: Any, **__: Any) -> None:
    raise RuntimeError("故意弄坏的")


# ---- 1. 弄坏一块，别的照跑；修好了点重做，补齐 ----


def before(w: World) -> None:
    """平常的一天：三个团队，各一家店，商品库、订单、账本里都有东西。"""
    w.collected(SEEN, cents=500)
    for team in w.teams:
        shop = w.shop(team)
        w.client.headers["X-Team"] = str(team)
        assert w.client.post("/api/library/items", json=LISTED).is_success
        w.reprice(shop, 1999)
        with db.tx(db.team(team)) as conn:
            for product in SOLD:
                registry.code("orders", "operations").add(conn, team, shop, product, 1000)
    w.client.headers["X-Team"] = str(w.teams[0])
    w.work()
    w.owner.execute("update collect.inbox set at = now() - interval '30 days'")


def busy(w: World, prices: bool = True) -> None:
    """坏的时候发生的事：全部涨价，又启用三家店、改三次价，定时都到点了。"""
    if prices:
        w.collected(SEEN, cents=900, stock=2, day=2)
    for team in w.teams:
        w.client.headers["X-Team"] = str(team)
        w.reprice(w.shop(team), 2999)
    w.client.headers["X-Team"] = str(w.teams[0])
    w.tick(*TIMED)
    w.work()


def hear(module: str) -> set[str]:
    """听它喊的，和听了又接着喊的。"""
    found = {module}
    for _ in CARDS:
        found |= {c.name for c in CARDS if any(e.split(".")[0] in found for e in c.listens)}
    return found - {module}


@pytest.fixture(scope="module")
def healthy() -> dict[str, Shot]:
    return {}


@pytest.mark.parametrize("module", [c.name for c in CARDS if c.jobs or c.handles])
def test_break_one(
    module: str, world: World, healthy: dict[str, Shot], monkeypatch: pytest.MonkeyPatch
) -> None:
    if not healthy:  # 先好好地跑一遍，记下该是什么样
        for name, prices in (("no new prices", False), ("after", True)):
            before(world)
            healthy["before"] = world.shot()
            busy(world, prices)
            healthy[name] = world.shot()
            assert runtime.failed() == []
            world.wipe()
    before(world)
    assert world.shot() == healthy["before"]

    with monkeypatch.context() as broken:
        for file, fn in background(module):
            broken.setattr(file, fn, boom)
        busy(world)
    now = world.shot()
    # catalog 坏了，新价格进不来，别的块就和没来过新价格一样。别的坏了，听它的可能还在等，不比
    whole = healthy["no new prices" if module == "catalog" else "after"]
    waits = set() if module == "catalog" else hear(module)
    skip = {"collect.inbox"}.union(*(owns(m, now) for m in {module, *waits}))
    for table in now.keys() - skip:
        assert now[table] == whole[table], f"{module} 坏了，连累了 {table}"
    if now == healthy["after"] and module not in BASE:
        pytest.skip("平常的一天里没有它的活，弄坏了看不出来")
    assert now != healthy["after"], "没有真的弄坏"

    # 坏的留下记录：哪个模块，什么参数，什么错
    failed = runtime.failed()
    assert {f["module"] for f in failed} <= {module}
    assert all("故意弄坏的" in f["error"] for f in failed)
    stuck = world.rows("select error from collect.inbox where state = 'failed'")
    assert bool(stuck) == ("offer" in registry.current().cards[module].handles)
    assert failed or stuck

    # 修好了，点重做，一个不多一个不少
    n = world.client.post("/api/core/redo").json()
    assert n == len(failed)
    if stuck:
        assert registry.code("collect", "public").redo() == len(stuck)
        registry.code("collect", "public").write_all()
    world.work()
    assert world.shot() == healthy["after"]
    assert runtime.failed() == []
    say(f"弄坏 {module}：失败 {len(failed) + len(stuck)} 个，别的模块不变，重做后补齐")


# ---- 2. 40 家店坏 3 家 ----


def test_shops_three_of_forty_fail_orders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    shops = [world.shop(world.teams[i % 3]) for i in range(40)]
    bad = set(random.Random(1).sample(shops, 3))
    world.work()
    jobs = registry.code("orders", "jobs")
    real = jobs.check

    def check(team_id: int, shop_id: int) -> None:
        if shop_id in bad:
            raise RuntimeError(f"店铺 {shop_id} 连不上")
        real(team_id, shop_id)

    with monkeypatch.context() as m:
        m.setattr(jobs, "check", check)
        world.tick("orders.check")
        world.work()
    done = {
        r[0] for r in world.rows("select shop_id from orders.pulls where checked_at is not null")
    }
    assert done == set(shops) - bad
    failed = runtime.failed("orders")
    assert {f["args"]["shop_id"] for f in failed} == bad
    assert all(str(f["args"]["shop_id"]) in f["error"] for f in failed)
    assert {f["times"] for f in failed} == {2}  # 自动又试过一次

    assert runtime.redo("orders") == 3
    world.work()
    assert world.rows("select count(*) from orders.pulls where checked_at is not null") == [(40,)]
    say(f"40 家店：做完 {len(done)} 家，失败的 3 家点名 {sorted(bad)}，修好重做后 40 家")


def test_one_shop_cannot_be_queued(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """定时排任务的那个循环，也不许因为一家店停下。"""
    shops = [world.shop(world.teams[0]) for _ in range(5)]
    world.work()
    real = queue.put_once

    def put_once(conn: Any, task: str, lane: Any, key: str, **args: Any) -> bool:
        if args.get("shop_id") == shops[1]:
            raise RuntimeError("等锁超时")
        return real(conn, task, lane, key, **args)

    monkeypatch.setattr(queue, "put_once", put_once)
    world.tick("orders.check")
    world.work()
    assert world.rows("select count(*) from orders.pulls where checked_at is not null") == [(4,)]
    assert f"'shop_id': {shops[1]}" in runtime.failed("orders")[0]["error"]


def test_one_team_breaks_library(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """一个任务里要管好几个团队的，一个团队出错，别的团队照做，出错的点名。"""
    before(world)
    ops = registry.code("library", "operations")
    real = ops.copy_prices

    def copy_prices(conn: Any, team: int, ids: list[int]) -> None:
        if team == world.teams[1]:
            raise RuntimeError("这个团队的数据怪")
        real(conn, team, ids)

    monkeypatch.setattr(ops, "copy_prices", copy_prices)
    world.collected([1], cents=700, day=3)
    world.work()
    got = dict(world.rows("select team_id, cost_cents from library.items where product_id = 1"))
    assert got == {world.teams[0]: 701, world.teams[1]: 501, world.teams[2]: 701}
    assert f"1 个没做成：{world.teams[1]}（" in runtime.failed("library")[0]["error"]


# ---- 3. 慢活堵不住人在等的 ----


@pytest.mark.parametrize("fixed", [True, False], ids=["now", "without-own-threads"])
def test_lanes_orders(fixed: bool, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """灌满慢活和平常的活，再来人在等的，量它等了多久。反过来也试：不自己定线程数就会堵。"""
    stop = threading.Event()
    running: list[str] = []
    waited: list[float] = []
    early: list[float] = []
    asked = [0.0]
    jobs = registry.code("orders", "jobs")

    def slow(**_: Any) -> None:
        running.append("x")
        stop.wait(20)

    monkeypatch.setattr(jobs, "check", lambda team_id, shop_id: slow())
    monkeypatch.setattr(jobs, "on_shops_enabled", lambda team_id, ids: slow())
    monkeypatch.setattr(
        jobs, "review_now", lambda team_id, ids: waited.append(time.monotonic() - asked[0])
    )
    if not fixed:
        # 旧代码的样子：线程数用 Python 自带的，核数加 4，这台机器是 8
        real = runtime.ThreadPoolExecutor
        monkeypatch.setattr(runtime, "ThreadPoolExecutor", lambda _: real(8))
    world.collected([1], 500)
    world.work()
    flood = 60
    with db.tx(db.shared()) as conn:
        shops = [{"team_id": 1, "shop_id": n} for n in range(flood)]
        queue.put(conn, [("orders.check", "slow", one) for one in shops])
        heard = {"team_id": 1, "ids": [1]}
        queue.put(conn, [("orders.on_shops_enabled", "normal", heard)] * flood)
    full = queue.LANES["slow"] + queue.LANES["normal"] if fixed else 8

    async def scene() -> None:
        world.app.periodic_registry.periodic_tasks.clear()
        worker = asyncio.create_task(runtime.work(world.app))
        await asyncio.to_thread(wait_for, lambda: len(running) >= full, "灌满")
        for n in range(5 if fixed else 1):
            asked[0] = time.monotonic()
            click = threading.Thread(
                target=world.client.post, args=("/api/orders/products/1/review",)
            )
            click.start()  # 点的人在网页那边，不占后台的线程
            until = time.monotonic() + (5 if fixed else 1)
            while len(waited) <= n and time.monotonic() < until:
                await asyncio.sleep(0.002)
        early.extend(waited)
        world.owner.execute("delete from jobs.procrastinate_jobs where status = 'todo'")
        stop.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

    try:
        asyncio.run(scene())
    finally:
        stop.set()
    if fixed:
        assert len(running) == full
        assert len(early) == 5
        assert max(early) < 1
        most = max(early) * 1000
        say(f"慢活 {full} 个正在做、{flood * 2 - full} 个在排，人点的最久等 {most:.0f} 毫秒")
    else:
        assert early == [], "不自己定线程数，人点的等了 1 秒还没轮到"


def test_one_shop_one_at_a_time_orders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """登记卡上写了锁的：同一家店一个做完才做下一个，店和店照样一起做。"""
    doing: list[int] = []
    seen: list[list[int]] = []

    def check(team_id: int, shop_id: int) -> None:
        doing.append(shop_id)
        seen.append(sorted(doing))
        time.sleep(0.05)
        doing.remove(shop_id)

    monkeypatch.setattr(registry.code("orders", "jobs"), "check", check)
    shops = [{"team_id": 1, "shop_id": n} for n in (1, 2, 3) for _ in range(4)]
    with db.tx(db.shared()) as conn:
        queue.put(conn, [("orders.check", "slow", one) for one in shops])
    world.work()
    assert len(seen) == 12
    assert all(len(set(now)) == len(now) for now in seen), "同一家店有两个一起做"
    assert [1, 2, 3] in seen


# ---- 4. 关掉一块 ----


def reads(client: TestClient) -> dict[str, list[str]]:
    """每个模块的读接口，编号都填 1。"""
    out: dict[str, list[str]] = {}
    api = client.get("/openapi.json").json()
    for path, methods in api["paths"].items():
        if "get" in methods:
            url = re.sub(r"\{\w+\}", "1", path.replace("{page}", "product.detail"))
            asked = methods["get"].get("parameters", [])
            must = [p["name"] for p in asked if p["in"] == "query" and p.get("required")]
            url += "?" + "&".join(f"{name}=1" for name in must)
            out.setdefault(path.split("/")[2], []).append(url)
    return out


def open_page(client: TestClient, page: str) -> dict[str, Any]:
    """网页做的事：先问有哪几块，再各调各的接口。一块坏了只有那一块写“没打开”。"""
    blocks = client.get(f"/api/core/page/{page}?product_id=1&shop_id=1").json()
    out = {}
    for b in blocks:
        got = client.get(b["url"])
        out[f"{b['name']} {b['title']}"] = got.json() if got.is_success else "这块没打开"
    return out


@pytest.mark.parametrize("module", MODULES)
def test_switch_off(module: str, world: World) -> None:
    before(world)
    pages = {p: open_page(world.client, p) for p in PAGES}
    assert "这块没打开" not in [v for p in pages.values() for v in p.values()]
    old = world.shot()
    world.switch(module, on=False)

    count = 0
    for name, urls in reads(world.client).items():
        for url in urls:
            got = world.client.get(url)
            assert got.status_code in ([409] if name == module else [200, 404]), url
            count += 1
    # 它放在商品库列表上的数也一起不见，不留一个停在关之前的旧数；也不能按它筛
    numbers = {code for code, owner in world.rows(METRICS) if owner == module}
    for page, whole in pages.items():
        left = {k: v for k, v in whole.items() if not k.startswith(f"{module} ")}
        for block in left.values():
            if isinstance(block, dict) and "metrics" in block:
                assert numbers <= block["metrics"].keys()
                block["metrics"] = {k: v for k, v in block["metrics"].items() if k not in numbers}
        assert open_page(world.client, page) == left
    for code in numbers:
        got = world.client.get(f"/api/library/items?metric={code}&least=1")
        assert got.status_code == 422

    # 关着的时候外面照样有新东西。它自己不动，别的照做
    if module != "collect":
        world.collected(SEEN, cents=700, day=2)
    world.tick(*TIMED)
    world.work()
    now = world.shot()
    assert all(now[t] == old[t] for t in owns(module, now) - {"collect.inbox"})
    if module not in ("collect", "catalog", "library"):
        assert {r["cost_cents"] for r in now["library.items"]} == {700 + n for n in LISTED}

    # 打开，从头算一遍，补齐
    world.switch(module, on=True)
    if module == "collect":
        world.collected(SEEN, cents=700, day=2)
    registry.code("collect", "public").write_all()
    world.work()
    now = world.shot()
    assert {r["cost_cents"] for r in now["library.items"]} == {700 + n for n in LISTED}
    assert {r["cost_cents"] for r in now["orders.lines"]} == {700 + n for n in SOLD}
    assert runtime.failed() == []
    say(f"关掉 {module}：{count} 个读接口没有 5xx，页面只少它那一块，打开后补齐")


def _each_team(do: Callable[[World, Any, int], object]) -> Callable[[World], None]:
    def happen(w: World) -> None:
        for team in w.teams:
            with db.tx(db.team(team)) as conn:
                do(w, conn, team)

    return happen


def _add_items(w: World, conn: Any, team: int) -> None:
    registry.code("library", "operations").add(conn, team, SEEN[30:])


def _put(w: World, conn: Any, team: int) -> None:
    shop = w.teams.index(team) + 1
    put = registry.code("submit", "public").put
    put(conn, team, shop, "price", "listing:1", {"cents": 2999})


#: 小样会喊的事，怎么让它发生一次。最后一样不是喊的：上面的块直接往账本里记一条。
#: 这几样碰不到自己数据的，或者自己另外会喊的，在自己文件夹的 scene.py 里写一份 HAPPENS
HAPPENS: dict[str, Callable[[World], object]] = {
    "catalog.offers_changed": lambda w: w.collected(SEEN, cents=900, stock=2, day=2),
    "shops.enabled": lambda w: [w.shop(team) for team in w.teams],
    "library.products_added": _each_team(_add_items),
    "submit.settled": _each_team(_put),
    "submit.put": _each_team(_put),
}
HEARD = [(c.name, e) for c in CARDS for e in c.listens]


def _scene(do: Callable[[Any, int], object], _: World, conn: Any, team: int) -> None:
    do(conn, team)


def happening(module: str, event: str) -> tuple[str, Callable[[World], object]]:
    """这件事怎么发生一次：先看这一块自己写的，再看喊它的那一块写的，都没有就用上面现成的。"""
    for one in (module, event.split(".")[0]):
        if (registry.MODULES / one / "scene.py").exists():
            do = registry.code(one, "scene").HAPPENS.get(event)
            if do:
                return f"{one} {event}", _each_team(partial(_scene, do))
    assert event in HAPPENS, f"在 modules/{module}/scene.py 里写清 {event} 怎么发生一次"
    return event, HAPPENS[event]


@pytest.fixture(scope="module")
def never_off() -> dict[str, Shot]:
    return {}


@pytest.mark.parametrize("how", ["all", "one_team", "lost"])
@pytest.mark.parametrize(("module", "event"), [*HEARD, ("submit", "submit.put")])
def test_missed(
    module: str,
    event: str,
    how: str,
    world: World,
    never_off: dict[str, Shot],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """每一块，它听的每一件事，各漏一次：整个关着、只对一个团队关着、任务丢了。

    打开以后（任务丢了的，到了晚上从头算一遍以后），每一张表都要和从没漏过的一样。
    """

    def scene(miss: bool) -> Shot:
        world.wipe()
        before(world)
        if miss and how != "lost":
            world.switch(module, on=False, team=off_for)
        with monkeypatch.context() as m:
            for file, run in background(module) if miss and how == "lost" else ():
                m.setattr(file, run, lambda **_: None)  # 队列以为做了，其实没做
            happen(world)
            world.work()
        return world.shot()

    off_for = world.teams[1] if how == "one_team" else None
    name, happen = happening(module, event)
    if name not in never_off:
        never_off[name] = scene(miss=False)
    whole, now = never_off[name], scene(miss=True)
    wrong = {t for t in whole if now[t] != whole[t]}
    hint = f"什么都没漏，等于没试。在 modules/{module}/scene.py 里写清 {event} 怎么碰到它的数据"
    assert wrong & owns(module, whole), hint
    waits = set().union(*(owns(m, whole) for m in hear(module)))
    assert wrong <= owns(module, whole) | waits, f"{module} 漏了，连累了 {wrong}"
    if off_for:
        for t in wrong:  # 没关的团队照做
            others = [[r for r in s[t] if r["team_id"] != off_for] for s in (whole, now)]
            assert others[0] == others[1]

    if how == "lost":
        world.tick(f"{module}.rebuild")
    else:
        world.switch(module, on=True, team=off_for)
    world.work()
    assert world.shot() == whole
    assert runtime.failed() == []


def test_clicked_while_off_orders(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """人点的，从头算补不回来：关着时存下来，写明“关着，没做”，打开时重新排。"""
    done: list[tuple[int, list[int]]] = []
    jobs = registry.code("orders", "jobs")
    monkeypatch.setattr(jobs, "review_now", lambda team_id, ids: done.append((team_id, ids)))
    one, two, _ = world.teams

    def click(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            queue.put_ids(conn, "orders.review_now", team_id=team, ids=[7])

    def held() -> list[Any]:
        return world.rows("select team_id, error, fixed_by from core.failures order by job_id")

    world.switch("orders", on=False)
    world.switch("orders", on=False, team=two)
    click(one)
    click(two)
    world.work()
    assert done == []
    assert held() == [(one, "关着，没做", None), (two, "关着，没做", None)]
    # 打开“全部”，单独对乙关的不动
    world.switch("orders", on=True)
    world.work()
    assert done == [(one, [7])]
    assert held() == [(one, "关着，没做", "示例管理员"), (two, "关着，没做", None)]
    world.switch("orders", on=True, team=two)
    world.work()
    assert done == [(one, [7]), (two, [7])]


def test_page_of_the_team_switched_off_library(world: World) -> None:
    """只对一个团队关：那个团队的页面少一块，接口回 409；别的团队一样都不少。"""
    before(world)
    whole = open_page(world.client, "product.detail")
    world.switch("library", on=False, team=world.teams[1])
    assert open_page(world.client, "product.detail") == whole
    world.client.headers["X-Team"] = str(world.teams[1])
    assert "library 在商品库里" not in open_page(world.client, "product.detail")
    assert world.client.get("/api/library/items").status_code == 409


def test_number_on_the_list_library(world: World) -> None:
    """列表上别的模块算的数：没算过是空，不是 0；能按它筛；没登记的不让筛。"""
    world.collected(SEEN, cents=500)
    shop = world.shop(world.teams[0])
    line = {"shop_id": shop, "product_id": 2, "sold_cents": 1000}
    assert world.client.post("/api/orders/lines", json=line).is_success
    assert world.client.post("/api/library/items", json=[1, 2]).is_success

    def sold(only: str = "") -> dict[int, int | None]:
        rows = world.client.get(f"/api/library/items{only}").json()
        return {r["product_id"]: r["metrics"]["sold"] for r in rows}

    assert sold() == {1: None, 2: None}
    world.work()
    assert sold() == {1: 0, 2: 1}
    assert sold("?metric=sold&least=1") == {2: 1}
    assert world.client.get("/api/library/items?metric=stock&least=1").status_code == 422
    with pytest.raises(psycopg.errors.RaiseException), db.tx(db.team(1)) as conn:
        registry.code("library", "public").put_metric(conn, "profit", {1: 5})
    # 只有登记过的那个入口写得进，模块自己拿账号直接改也不行
    refused = psycopg.errors.InsufficientPrivilege
    with pytest.raises(refused), db.tx(db.team(1)) as conn:
        conn.execute("update library.items set sold = 9")


def test_broken_block_on_page_library(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """没关，是真坏了：只有那一块写“没打开”。"""
    before(world)
    whole = open_page(world.client, "product.detail")
    monkeypatch.setattr(registry.code("library", "service"), "items", boom)
    broken = open_page(world.client, "product.detail")
    assert broken == {**whole, "library 在商品库里": "这块没打开"}


def test_what_it_is_about_submit(world: World) -> None:
    """账本里每一条都写明对着什么。写成别的样子，或者和这种动作对不上，存不进去。"""
    team = world.teams[0]
    shop = world.shop(team, enabled=False)
    put = registry.code("submit", "public").put

    def ask(action: str, about: str | None) -> int:
        with db.tx(db.team(team)) as conn:
            return int(put(conn, team, shop, action, about, {}))

    assert ask("price", "listing:7") == 1
    for about in ("随便写", "listing:", "listing:0", "listing:7 或 8"):
        with pytest.raises(psycopg.errors.CheckViolation):
            ask("price", about)
    with pytest.raises(psycopg.errors.NotNullViolation):
        ask("price", None)
    # 改价对着的是在卖的商品，不是广告计划；没登记的动作也不行
    for action, about in (("price", "ad_plan:7"), ("pirce", "listing:7")):
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            ask(action, about)
    # 用它的那一块拆了，动作停用：新的记不进来，交过的那一条还查得到
    world.owner.execute("update submit.actions set stopped = true where action = 'price'")
    try:
        with pytest.raises(psycopg.errors.CheckViolation, match="已经停用"):
            ask("price", "listing:7")
        kept = world.client.get(f"/api/submit/sends?shop_id={shop}").json()
        assert [(x["action"], x["about"]) for x in kept] == [("改价", "listing:7")]
    finally:
        world.owner.execute("update submit.actions set stopped = false")


def test_result_comes_back_submit(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """交上去的成没成，放它的那一块问得到：有了结果喊一声，拿编号来问。平台会不会做，先问得到。"""
    team = world.teams[0]
    shop = world.shop(team, enabled=False)
    submit = registry.code("submit", "public")
    knows = next(f for f in find("walmart", "send") if "retire" in f.ACTIONS)
    monkeypatch.delitem(knows.ACTIONS, "retire")
    assert [submit.can("walmart", a) for a in ("price", "retire")] == [True, False]
    said: list[Any] = []
    real = events.emit

    def emit(conn: Any, event: str, **given: Any) -> int:
        said.append((event, given))
        return real(conn, event, **given)

    monkeypatch.setattr(events, "emit", emit)

    def ask(who: int) -> list[Any]:
        with db.tx(db.team(who)) as conn:
            return [tuple(r.values()) for r in submit.results(conn, who, [1, 2])]

    for action in ("price", "retire"):
        with db.tx(db.team(team)) as conn:
            submit.put(conn, team, shop, action, "listing:7", {})
    assert ask(team) == []  # 还没有结果
    world.work()
    no = "这个平台不支持"
    assert ask(team) == [
        (1, "price", "listing:7", True, None),
        (2, "retire", "listing:7", False, no),
    ]
    assert ask(world.teams[1]) == []
    assert sorted(said, key=str) == [
        ("submit.settled", {"team_id": team, "ids": [n]}) for n in (1, 2)
    ]


def test_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """接口没登记限速，或者两个文件夹各登记了一份，当场不许连。"""
    assert limits.limit("walmart", "GET /orders").seconds == 60
    with pytest.raises(LookupError, match="GET /nope 没有登记限速"):
        limits.limit("walmart", "GET /nope")
    for name in links.scan().platforms:  # 每家的 client.py 真的去问了
        (client,) = find(name, "client")
        for go, given in (("get", ["/nope"]), ("change", [1, "/nope", "listing:1", {}])):
            if hasattr(client, go):
                with pytest.raises(LookupError, match=f"{name} 的 /nope 没有登记限速"):
                    getattr(client, go)(*given)
    monkeypatch.setattr(limits, "find", lambda *a: [*find(*a), *find(*a)])
    with pytest.raises(LookupError, match="GET /orders 限速写了两份"):
        limits.limit("walmart", "GET /orders")


# ---- 5. 旧任务，新代码要能接 ----


def test_old_jobs(world: World) -> None:
    """contracts 里存着历来发布过的任务内容，每一条都喂一遍。"""
    before(world)
    old = [job for c in checks.written().values() for job in c["old_jobs"]]
    assert len(old) >= 9
    with db.tx(db.shared()) as conn:
        for job in old:
            module, run = job["task"].split(".")
            lane = registry.current().cards[module].jobs[run]
            queue.put(conn, [(job["task"], lane, job["args"])])
    world.work()
    assert runtime.failed() == []


def test_event_gets_a_new_field(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """给事件加一个字段。排着的旧任务没有它，听的人也还不认识它，两头都要能接。"""
    before(world)
    cards = dict(registry.current().cards)
    catalog = cards["catalog"]
    wider = replace(catalog.emits["catalog.offers_changed"], added={"site_id": None})
    cards["catalog"] = replace(catalog, emits={"catalog.offers_changed": wider})
    registry.use(registry.Registry(cards.values()))
    seen: list[Any] = []
    jobs = registry.code("library", "jobs")
    # library 用上了新字段，orders 没改
    monkeypatch.setattr(
        jobs, "on_offers_changed", lambda team_id, ids, site_id: seen.append(site_id)
    )
    world.app = runtime.build(world.urls["team"])
    with db.tx(db.shared()) as conn:
        for lane, task in (("normal", "library"), ("normal", "orders")):
            old = {"team_id": None, "ids": [1]}
            queue.put(conn, [(f"{task}.on_offers_changed", lane, old)])  # type: ignore[list-item]
        events.emit(conn, "catalog.offers_changed", team_id=None, ids=[1], site_id=7)
    world.work()
    assert sorted(seen, key=str) == [7, None]
    assert runtime.failed() == []


# ---- 6. 加一个新功能，动几个旧文件 ----


def _copy(to: Path) -> Path:
    """一份只有接线小样的仓库。"""
    (to / "sim").mkdir()
    (to / "sim" / "__init__.py").touch()
    skip = shutil.ignore_patterns("__pycache__")
    return Path(shutil.copytree(REPO / "sim/wiring", to / "sim/wiring", ignore=skip))


def _next(root: Path) -> int:
    """下一个迁移号。"""
    return 1 + max(int(f.name[:4]) for f in (root / "migrations").glob("*.sql"))


def _add_migrations(root: Path, given: Path) -> None:
    for i, file in enumerate(sorted(given.glob("*.sql")), _next(root)):
        shutil.copy(file, root / "migrations" / f"{i:04}{file.name[4:]}")


def _add_example(root: Path) -> None:
    """照平常加功能的做法，把例子放进该放的地方。每晚从头算的钟点，挑没人用的。"""
    taken = {c.rebuild for c in registry.read(root / "modules")}
    free = (f"{m} 9 * * *" for m in range(60) if f"{m} 9 * * *" not in taken)
    for name in ("notes", "season", "ads"):
        shutil.copytree(root / "example" / name, root / "modules" / name)
        card = root / "modules" / name / "card.py"
        text = card.read_text()
        if "rebuild=" in text:
            card.write_text(re.sub(r'rebuild="[^"]+"', f'rebuild="{next(free)}"', text))
    shutil.copytree(root / "example/platforms", root / "platforms", dirs_exist_ok=True)
    _add_migrations(root, root / "example/migrations")


def _run(root: Path, module: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(root.parents[1]), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(  # noqa: S603  # 命令是写死的
        [sys.executable, "-m", module, *args],
        cwd=root.parents[1],
        env=env,
        capture_output=True,
        text=True,
    )


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_add_three_features_and_a_platform(tmp_path: Path) -> None:
    """便签、当季、站内广告、第二个平台。加进去，跑一遍，故意接错，再把广告拆掉。"""
    root = _copy(tmp_path)
    old = _files(root)
    _add_example(root)
    # 合同还没写进去，检查要提醒
    first = _run(root, "sim.wiring.checks")
    assert "合同少了新加的" in first.stdout
    done = _run(root, "sim.wiring.checks", "--accept")
    assert done.returncode == 0, done.stdout + done.stderr

    new = _files(root)
    changed = {name for name in old if new.get(name) != old[name]}
    assert changed == {"map.md"}, "手写的旧文件一个都不该动"
    added = sorted(new.keys() - old.keys())
    folders = {re.sub(r"\d{4}", "", "/".join(name.split("/")[:2])) for name in added}
    assert folders == {
        *("modules/notes", "migrations/_notes_base.sql", "contracts/notes.json"),
        *("modules/season", "migrations/_season_base.sql", "contracts/season.json"),
        *("modules/ads", "migrations/_ads_base.sql", "contracts/ads.json"),
        *("platforms/ebay", "migrations/_shops_ebay.sql"),
        "platforms/walmart",
    }
    ours = [name for name in added if name.startswith("platforms/walmart/")]
    assert all(name.startswith("platforms/walmart/ads/") for name in ours)

    story = _run(root, "sim.wiring.example.story")
    assert story.returncode == 0, story.stderr
    got = json.loads(story.stdout)
    first_blocks = ["catalog", "library", "orders", "notes", "ads"]
    assert got["season 关着时的块"] == [*first_blocks, "collect"]
    assert got["season 关着时列表上的数"] == ["ads_spent", "sold"]
    assert got["打开以后的块"] == [*first_blocks, "season", "collect"]
    assert got["打开以后的数"] == {"1": 1}  # 打开之前采到的也补上了
    assert got["后加的也有数"] == {"1": 1, "2": 0}
    assert got["按当季筛"] == {"1": 1}
    assert got["按没登记的数筛"] == 422
    assert got["库存多了以后"] is False
    assert got["便签"] == ["下周再看"]

    # 站内广告：多拉一种东西，多一个动作，列表上多一个数，两页各插一块，一种待办
    assert got["广告费"] == {"1": 700, "2": 1400}
    assert got["广告费 1000 以上的"] == {"2": 1400}
    assert got["店铺页的块"] == ["shops", "orders", "submit", "ads"]
    # 改出价：交了就不在待办里；平台没收的回来，写着为什么；再改一次成了，才真的没了
    assert got["待办"] == [[[2, 1400, 0, True, None]], [], [[2, 1400, 0, True, "出价太低"]], [], []]
    # ad_plan:2 是我们账本里的编号，平台认的是 A-2
    ok = "walmart PUT /ads/bid ad_plan:2 [('cents', 35), ('plan', 'A-2')]"
    bids = [["改广告出价", "ad_plan:2", "done", ok]]
    bids += [["改广告出价", "ad_plan:2", "refused", "出价太低"]]
    assert got["改出价"] == bids
    off = {"列表上的数": ["season_hot", "sold"], "按广告费筛": 422, "还剩广告的页": []}
    assert got["广告关着时"] == off
    assert got["广告打开以后"] == got["广告费"]

    assert got["登记时要填"] == {"ebay": ["卖家账号"], "walmart": ["Client ID", "Client Secret"]}
    paid = "ebay POST /bulk_update_price_quantity listing:1 []"
    assert got["第二个平台"] == {
        "连得上": True,
        "拉过订单": False,  # 它没有订单这件事：不去排，也不算出错
        "交上去的": [
            ["停用", "listing:1", "refused", "这个平台不支持"],
            ["改价", "listing:1", "done", paid],
        ],
    }
    assert got["没做成的"] == []
    assert got["拆掉广告以后"] == {
        "表和那一列都没了": True,
        "列表上的数": ["season_hot", "sold"],
        "交过的还查得到": bids,
    }

    _wrong_in_new_features(root)
    _same_tests(tmp_path)
    _take_out_ads(root)
    platform = [name for name in added if "ebay" in name]
    say(
        f"加三个功能：新文件 {len(added) - len(platform)} 个，其中站内广告"
        f" {len([n for n in added if 'ads' in n])} 个；加一个平台：{len(platform)} 个。"
        f"手写的旧文件改了 0 个，自动重画的 {changed}"
    )


def _wrong_in_new_features(root: Path) -> None:
    """新功能要是接错了，一样拦住。"""
    good = {name: (root / name).read_text() for name in ("modules/ads/jobs.py", ADS_READ)}

    def said(*do: Callable[[Path], None]) -> str:
        for one in do:
            one(root)
        found = "\n".join([*checks.static(root), *checks.lint(root.parents[1])])
        for name, text in good.items():
            (root / name).write_text(text)
        return found

    wrong_name = said(edit("modules/ads/jobs.py", ".pull_ads(", ".pull_adz("))
    assert "问平台要 pull_adz，没有一家的 read.py 写了它" in wrong_name
    assert f"{ADS_READ} 的 pull_ads，没有哪一块问它要" in wrong_name
    # 平台那一头没写
    one_end = said(lambda root: (root / ADS_READ).unlink())
    assert "问平台要 pull_ads，没有一家的 read.py 写了它" in one_end
    # 直接点名沃尔玛的文件：只看的、会改店铺的都不行
    package = "from sim.wiring.platforms.walmart.ads"
    around = said(
        add_to("modules/ads/jobs.py", f"{package}.send import send  # noqa"),
        add_to("modules/ads/jobs.py", f"{package} import read as mine  # noqa"),
        add_to("modules/ads/jobs.py", "from sim.wiring.modules.library import operations  # noqa"),
    )
    assert "modules.ads.jobs->sim.wiring.platforms.walmart.ads.send" in squeeze(around)
    assert "modules.ads.jobs->sim.wiring.platforms.walmart.ads.read" in squeeze(around)
    assert "绕过它就没有账本、总闸和每天上限了" in squeeze(around)
    assert "把要用的函数放进对方的public.py" in squeeze(around)
    # 只看的那一份里偷偷改店铺
    sneaky = said(add_to(ADS_READ, "def x(client): return client.change(1, 'PUT /ads', 'x:1', {})"))
    assert f"{ADS_READ}:" in sneaky
    assert "会改店铺的只写在 send.py 里" in sneaky
    assert said() == ""


ADS_READ = "platforms/walmart/ads/read.py"


def _same_tests(repo: Path) -> None:
    """这个文件一个字不改，拿去试新加的：弄坏、关掉、听的事各漏一次、拆掉，和原来的还对不对。"""
    (repo / "tests").mkdir()
    file = shutil.copy(__file__, repo / "tests")
    new = "ads] or ads- or season] or season- or notes]"
    only = (
        f"({new}) and not one_team and not lost and not lanes or impact"
        " or _submit or _library or test_limit or accounts or database"
    )
    done = _run(repo / "sim/wiring", "pytest", "-vp", "no:cacheprovider", str(file), "-k", only)
    assert done.returncode == 0, done.stdout[-5000:] + done.stderr
    for test in ("break_one[ads", "switch_off[ads", "submit.settled", "take_one_out[ads"):
        assert test in done.stdout, f"{test} 没有拿广告试"


def _take_out_ads(root: Path) -> None:
    """真的拆掉站内广告：文件夹只留一张写着已拆的卡，加两个迁移，别的一个字不改，整套检查都过。"""
    shutil.rmtree(root / "modules/ads")
    assert any("要留一张写着已拆的卡" in p for p in checks.static(root))
    shutil.copytree(root / "example/gone/ads", root / "modules/ads")
    shutil.rmtree(root / "platforms/walmart/ads")
    done = _run(root, "sim.wiring.checks")
    # 库里的还没收拾，一样一样点名
    assert "ads 拆了，库里还有它的 ads.plans" in done.stdout
    assert "列表上的数 ads_spent（ads），没有哪一块往里放" in done.stdout
    assert "动作 ad_bid，没有一个平台的 send.py 写了怎么交" in done.stdout
    before = _files(root)
    _add_migrations(root, root / "example/gone/migrations")
    done = _run(root, "sim.wiring.checks", "--accept")
    assert done.returncode == 0, done.stdout + done.stderr
    after = _files(root)
    assert {name for name in before if after[name] != before[name]} == {"map.md"}


@pytest.mark.parametrize("module", MODULES)
def test_take_one_out(module: str, tmp_path: Path) -> None:
    """拆一块：坏的只有它上面、真的用到它的那几块，和 impact 事先说的一样。别的块一个都不用改。

    没有别的块用它的，再把库里和平台里归它的收拾掉，整套检查都要过。
    """
    root = _copy(tmp_path)
    card = registry.current().cards[module]
    shutil.rmtree(root / "modules" / module)
    for own in (root / "platforms").glob(f"*/{module}"):  # 平台那边只有它用的小文件夹
        shutil.rmtree(own)
    gone = f"Card({module!r}, {card.does!r}, {card.level}, gone='试一下')"
    write(f"modules/{module}/card.py", f"from sim.wiring.core.card import Card\nCARD = {gone}")(
        root
    )
    broken, orphans = set(), set()
    for p in checks.static(root):
        if left := re.match(r"platforms/\w+/read.py 的 (\w+)，没有哪一块问它要", p):
            orphans.add(left[1])
            continue
        said = re.match(r"(?:modules/|migrations/\d{4}_)?([a-z]+)", p)
        assert said, p
        broken.add(said[1])
    assert broken == set(impact.look(module, links.scan()).touched)
    assert orphans == {"shops": {"test_link"}, "orders": {"pull_orders"}, "submit": {"check"}}.get(
        module, set()
    )
    say(f"拆掉 {module}：要跟着改的是 {'、'.join(sorted(broken)) or '没有'}")
    if broken:
        return
    _drop(root, card)
    for read in (root / "platforms").glob("*/read.py"):
        for name in orphans:
            left_ = re.sub(rf"\n\ndef {name}\((?:.|\n)+?(?=\n\n\n|\Z)", "", read.read_text())
            read.write_text(left_)
    if module == "submit":
        for send in (root / "platforms").glob("*/send.py"):
            send.unlink()
    done = _run(root, "sim.wiring.checks", "--accept")
    assert done.returncode == 0, done.stdout + done.stderr


def _drop(root: Path, card: Card) -> None:
    """照它自己的建表文件，写拆掉它的迁移。登记在别人那里的一行，用那一块的名字另写一个。"""
    me = card.name
    made = "".join(f.read_text() for f in (root / "migrations").glob(f"*_{me}_*.sql"))
    drops = [f"drop view {v};" for v in re.findall(r"create view (\S+)", made)]
    drops += [f"call library.drop_metric('{n}');" for n in re.findall(r"add_metric\('(\w+)'", made)]
    drops += [f"drop table {', '.join(card.tables)};"] if card.tables else []
    routines = re.findall(r"create (?:function|procedure) ([\w.]+)", made)
    drops += [f"drop routine {f};" for f in routines]
    files = {me: [*drops, f"drop schema {me};"]}
    if "insert into submit.actions" in made and me != "submit":
        files["submit"] = [f"update submit.actions set stopped = true where put_by = '{me}';"]
    for owner, lines in files.items():
        name = f"migrations/{_next(root):04}_{owner}_{me}_gone.sql"
        write(name, "\n".join(lines))(root)


# ---- 7. 不丢不重 ----


def _probe(conn_table: str) -> dict[str, Callable[..., None]]:
    """三个听的人，写法不同，都会随机崩。崩在提交前，或者崩在提交后、记“做完了”之前。"""
    dice = random.Random(7)

    def listener(name: str, once: bool, upsert: bool) -> Callable[..., None]:
        def run(team_id: int | None, ids: list[int]) -> None:
            with db.tx(db.shared()) as conn:
                if once and not runtime.first_time(conn):
                    return
                tail = " on conflict do nothing" if upsert else ""
                conn.execute(
                    f"insert into {conn_table} (who, id) select %s, unnest(%s::bigint[]){tail}",
                    (name + ("!" if upsert else ""), ids),
                )
                if dice.random() < 0.2:
                    raise RuntimeError("崩在提交之前")
            if dice.random() < 0.2:
                raise RuntimeError("崩在提交之后")

        return run

    return {
        "overwrites": listener("overwrites", once=False, upsert=True),
        "asks_first": listener("asks_first", once=True, upsert=False),
        "careless": listener("careless", once=False, upsert=False),
        "rebuild": lambda: None,
    }


def test_nothing_lost(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """八个线程同时喊，三成退回，听的人随机崩。最后每个听的人收到的，和提交了的一样多。"""
    world.owner.execute("create table core.probe (who text not null, id bigint not null)")
    world.owner.execute("create unique index on core.probe (who, id) where who like '%!'")
    world.owner.execute(f"grant select, insert on core.probe to {NAME}_team")
    runs = _probe("core.probe")
    monkeypatch.setitem(sys.modules, f"{registry.PACKAGE}.loud.jobs", types.ModuleType("loud"))
    ears = types.ModuleType("ears")
    vars(ears).update(runs)
    loud = Card("loud", "喊的", 1, emits={"loud.said": Event("随便什么", per_team=False)})
    cards = [loud]
    for i, run in enumerate(("overwrites", "asks_first", "careless")):
        night = f"{i} 1 * * *"
        name = f"ear{i}"
        listens = {"loud.said": Do(run)}
        cards.append(Card(name, "听的", 2, listens=listens, rebuild=night))
        monkeypatch.setitem(sys.modules, f"{registry.PACKAGE}.{name}.jobs", ears)
    registry.use(registry.Registry(cards))
    never = procrastinate.RetryStrategy(wait=0)
    world.app = runtime.build(world.urls["team"], never)
    committed: set[int] = set()
    guard = threading.Lock()
    numbers = iter(range(1, 10**9))

    def shout(seed: int) -> None:
        dice = random.Random(seed)
        for _ in range(25):
            with guard:
                ids = [next(numbers) for _ in range(dice.choice([1, 3, 40]))]
            try:
                with db.tx(db.shared()) as conn:
                    events.emit(conn, "loud.said", team_id=None, ids=ids)
                    time.sleep(dice.random() * 0.005)
                    if dice.random() < 0.3:
                        raise ZeroDivisionError
            except ZeroDivisionError:
                continue
            with guard:
                committed.update(ids)

    threads = [threading.Thread(target=shout, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):  # 一边喊一边听
        world.work()
    for t in threads:
        t.join()
    world.work()

    got = Counter(world.rows("select who, id from core.probe"))
    by: dict[str, Counter[int]] = {}
    for (who, i), n in got.items():
        by.setdefault(who.rstrip("!"), Counter())[i] = n
    world.owner.execute("drop table core.probe")
    assert set(by["overwrites"]) == set(by["asks_first"]) == set(by["careless"]) == committed
    assert set(by["overwrites"].values()) == set(by["asks_first"].values()) == {1}
    extra = by["careless"].total() - len(committed)
    assert extra > 0  # 不留神的写法真的会多，所以规矩要写“重做一遍不能出错”
    assert runtime.failed() == []
    say(f"提交了 {len(committed)} 个：两种守规矩的写法一个不差，不守的多出 {extra} 个")


def test_power_cut(world: World, tmp_path: Path) -> None:
    """后台进程做到一半被杀掉。真的开一个进程，真的 kill -9。"""
    before(world)
    # 占住一行，让任务停在半路
    with psycopg.connect(database.at(ADMIN, NAME)) as hold:
        hold.execute("select 1 from library.items where product_id = 1 for update")
        world.collected([1, 2], cents=800, day=5)
        env = {
            **os.environ,
            "PYTHONPATH": str(REPO),
            "WIRING_URLS": json.dumps(world.urls),
            "WIRING_ALL_ROLE": f"{NAME}_all",
        }
        worker = subprocess.Popen([sys.executable, "-m", "sim.wiring.run", "worker"], env=env)
        doing = (
            "select count(*) from jobs.procrastinate_jobs"
            " where status = 'doing' and task_name = 'library.on_offers_changed'"
        )
        judged = "select count(*) from orders.lines where cost_cents > 800"
        wait_for(lambda: world.rows(doing) == [(1,)], "开始抄价格")
        wait_for(lambda: world.rows(judged) == [(6,)], "审完订单")
        os.kill(worker.pid, signal.SIGKILL)
        worker.wait()
    assert world.rows(doing) == [(1,)]  # 队列还以为有人在做

    async def rescue() -> int:
        async with world.app.open_async():
            return await runtime.rescue_stalled(world.app, seconds=0)

    assert asyncio.run(rescue()) >= 1
    world.work()
    got = world.rows("select cost_cents from library.items where product_id <= 2 order by 1")
    assert got == [(801,)] * 3 + [(802,)] * 3


# ---- 喊一声的规矩 ----


@pytest.mark.parametrize(
    ("event", "given", "says"),
    [
        (
            "catalog.price_changed",
            {"team_id": None, "ids": [1]},
            "没有登记过 catalog.price_changed",
        ),
        ("catalog.offers_changed", {"team_id": 1, "ids": [1]}, "大家共用的，不带团队"),
        ("shops.enabled", {"team_id": None, "ids": [1]}, "要写明是哪个团队"),
        ("shops.enabled", {"team_id": 1, "ids": [1], "zip": 1}, "没有登记过 zip"),
        ("shops.enabled", {"team_id": 1, "ids": ["店名"]}, "只能带编号"),
    ],
)
def test_emit_refuses(world: World, event: str, given: dict[str, Any], says: str) -> None:
    with pytest.raises(events.BadEvent, match=says), db.tx(db.shared()) as conn:
        events.emit(conn, event, **given)


def test_emit_in_parts(world: World) -> None:
    """每个听的人各一份，每 500 个一段。重复的编号只算一个。事务退回就都没有。"""
    ids = [*range(1, 1202), 1, 2, 3]
    with db.tx(db.shared(), account="apply") as conn:
        n = events.emit(conn, "catalog.offers_changed", team_id=None, ids=ids)
    ears = [task for task, _ in registry.current().listeners["catalog.offers_changed"]]
    assert {"library.on_offers_changed", "orders.on_offers_changed"} <= set(ears)
    sizes = world.rows(
        "select task_name, array_agg(jsonb_array_length(args -> 'ids') order by id)"
        " from jobs.procrastinate_jobs group by 1 order by 1"
    )
    assert sizes == [(task, [500, 500, 201]) for task in sorted(ears)]
    assert n == 3 * len(ears)
    with suppress(ZeroDivisionError), db.tx(db.shared(), account="apply") as conn:
        events.emit(conn, "catalog.offers_changed", team_id=None, ids=[9])
        raise ZeroDivisionError
    assert world.rows("select count(*) from jobs.procrastinate_jobs") == [(n,)]


def test_going_round_in_circles(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """登记卡看不出来的圈：听的人又让喊的人再喊一次。传够六手就停，报出来。"""

    def again(team_id: int, ids: list[int]) -> None:
        with db.tx(db.team(team_id)) as conn:
            events.emit(conn, "shops.enabled", team_id=team_id, ids=ids)

    monkeypatch.setattr(registry.code("orders", "jobs"), "on_shops_enabled", again)
    world.shop(world.teams[0])
    world.work()
    (failed,) = runtime.failed()
    assert "多半是转圈了" in failed["error"]


def test_old_price_never_wins(world: World) -> None:
    """两个任务撞在一起，旧价不许盖掉新价。一条语句的写法会盖掉，也试给你看。"""
    before(world)
    team = world.teams[0]
    naive = (
        "update library.items i set cost_cents = o.price_cents from catalog.pub_offers o"
        " where i.team_id = %s and i.product_id = %s and o.product_id = i.product_id"
    )

    def race(product: int, copy: Callable[[Any], object]) -> int:
        """慢的那个先开始，卡在锁上；这时新价来了，快的那个先写完。"""
        world.collected([product], cents=600, day=2)
        with psycopg.connect(database.at(ADMIN, NAME)) as fast:
            fast.execute(
                "select 1 from library.items where team_id = %s and product_id = %s for update",
                (team, product),
            )

            def late() -> None:
                with db.tx(db.team(team)) as conn:
                    copy(conn)

            slow = threading.Thread(target=late)
            slow.start()
            blocked = (
                "select count(*) from pg_stat_activity"
                f" where wait_event_type = 'Lock' and datname = '{NAME}'"
            )
            wait_for(lambda: world.rows(blocked) == [(1,)], "卡在锁上")
            world.collected([product], cents=700, day=3)
            fast.execute(naive, (team, product))
        slow.join()
        rows = world.rows(
            "select cost_cents from library.items"
            f" where team_id = {team} and product_id = {product}"
        )
        return int(rows[0][0])

    copy_prices = registry.code("library", "operations").copy_prices
    assert race(1, lambda conn: copy_prices(conn, team, [1])) == 701
    assert race(2, lambda conn: conn.execute(naive, (team, 2))) == 602  # 停在旧价上了


def test_added_while_price_changes(world: World) -> None:
    """正在加商品、还没提交，这时价格变了。加的人提交以后，抄到的要是新价。"""
    world.collected([1, 2], cents=500, day=1)
    ops = registry.code("library", "operations")
    team = world.teams[0]
    naive = (
        "insert into library.items (team_id, product_id, cost_cents)"
        " select %s, product_id, price_cents from catalog.pub_offers where product_id = 2"
    )
    with db.tx(db.team(team)) as conn, psycopg.connect(database.at(ADMIN, NAME)) as other:
        ops.add(conn, team, [1])
        other.execute(naive, (team,))  # 顺手在这里抄价的写法
        world.collected([1, 2], cents=600, day=2)
        world.work()
    world.work()
    got = dict(world.rows("select product_id, cost_cents from library.items"))
    assert got == {1: 601, 2: 502}  # 顺手抄的那个停在旧价上了


def test_accounts(world: World) -> None:
    """采集接口碰不到商品，网页写不了商品，表名不写全当场报错。"""
    refused = psycopg.errors.InsufficientPrivilege
    with pytest.raises(refused), db.tx(db.shared(), account="collect") as conn:
        conn.execute("select 1 from catalog.products")
    with pytest.raises(refused), db.tx(db.shared()) as conn:
        conn.execute("update catalog.offers set stock = 0")
    with pytest.raises(psycopg.errors.UndefinedTable), db.tx(db.team(1)) as conn:
        conn.execute("select 1 from items")
    before(world)
    with db.tx(db.team(world.teams[0])) as conn:
        rows = conn.execute("select distinct team_id from shops.pub_shops").fetchall()
    assert [r["team_id"] for r in rows] == [world.teams[0]]


# ---- 检查：现在的接线全过，故意接错的都拦住 ----


def test_wiring_is_fine(world: World) -> None:
    found = links.scan()
    now = checks.facts(world.owner)
    assert checks.static() == []
    assert checks.database_matches(found, now) == []
    new = checks.contracts(found.cards, now)
    assert checks.blocks_work(found.cards, new) == []
    assert checks._contracts_ok(new) == []
    assert (links.ROOT / "map.md").read_text() == picture.draw(found), "跑 checks --accept 重画"
    assert checks.lint() == []


def squeeze(text: str) -> str:
    """import-linter 会按屏幕宽度折行，折了的接回去。"""
    return text.replace("\n", "").replace(" ", "")


def edit(file: str, old: str, new: str) -> Callable[[Path], None]:
    def do(root: Path) -> None:
        text = (root / file).read_text()
        assert old in text, f"{file} 里没有要换的那一句"
        (root / file).write_text(text.replace(old, new, 1))

    return do


def write(file: str, text: str) -> Callable[[Path], None]:
    def do(root: Path) -> None:
        (root / file).parent.mkdir(exist_ok=True)
        (root / file).write_text(text)

    return do


def add_to(file: str, text: str) -> Callable[[Path], None]:
    def do(root: Path) -> None:
        with (root / file).open("a") as f:
            f.write("\n" + text + "\n")

    return do


SQL = 'def x(conn): conn.execute("{}")'
LATE = "select 1 from orders.lines"
WRONG: dict[str, tuple[Callable[[Path], None], str]] = {
    "读别人的内部表": (
        add_to("modules/orders/service.py", SQL.format("select 1 from catalog.offers")),
        "orders 读了 catalog 的内部表 catalog.offers。只能读 catalog.pub_ 开头的视图",
    ),
    "写别人的表": (
        add_to("modules/orders/service.py", SQL.format("update catalog.offers set stock = 0")),
        "orders 写了 catalog 的表 catalog.offers。一张表只有一个模块写。改法：在 catalog/public.py",
    ),
    "写别人的视图": (
        add_to("modules/orders/service.py", SQL.format("delete from catalog.pub_offers")),
        "orders 写了 catalog 的表 catalog.pub_offers",
    ),
    "表名没写全": (
        add_to("modules/orders/service.py", SQL.format("select 1 from lines")),
        "表名 lines 没写全。自己的写 orders.lines",
    ),
    "表名是拼的": (
        add_to("modules/orders/service.py", 'def x(conn, t): conn.execute(f"select 1 from {t}")'),
        "表名不许拼出来",
    ),
    "插入时表名没写全": (
        add_to("modules/orders/service.py", SQL.format("insert into lines (id) values (1)")),
        "表名 lines 没写全。自己的写 orders.lines",
    ),
    "插入时表名是拼的": (
        add_to(
            "modules/orders/service.py",
            'def x(conn, t): conn.execute(f"insert into {t} (id) values (1)")',
        ),
        "表名不许拼出来",
    ),
    "SQL 往上用": (
        add_to("modules/shops/service.py", SQL.format("select 1 from orders.pub_lines")),
        "shops 用了 orders，登记卡的 needs 里没写",
    ),
    "用了没登记": (
        edit("modules/orders/card.py", '"shops", "catalog"', '"shops"'),
        "orders 用了 catalog，登记卡的 needs 里没写",
    ),
    "登记了没用": (
        edit("modules/library/card.py", 'needs=("catalog",)', 'needs=("catalog", "shops")'),
        "needs 写了 shops，代码里没用到。删掉",
    ),
    "要用上面的": (
        edit("modules/shops/card.py", "    emits=", '    needs=("orders",),\n    emits='),
        "shops（第 10 层）不能用 orders（第 80 层），只能用层号比自己小的，不然会成圈。改法：",
    ),
    "听的事没有人喊": (
        lambda root: (
            edit("modules/shops/card.py", "    every=", SHOPS_LISTEN)(root),
            edit("modules/shops/card.py", "import Block", "import Do, Block")(root),
            None,
        )[-1],
        "shops 要听 orders.judged，没有人登记会喊它",
    ),
    "下面的听上面的": (
        lambda root: (
            edit("modules/orders/card.py", "    every=", ORDERS_EMIT)(root),
            edit("modules/shops/card.py", "    every=", SHOPS_LISTEN)(root),
            edit("modules/shops/card.py", "import Block", "import Do, Block")(root),
            edit("modules/orders/card.py", "import Block", "import Event, Block")(root),
            None,
        )[-1],
        "shops（第 10 层）不能听 orders 喊的 orders.judged。喊一声只能往上传，往下要用直接调",
    ),
    "登记了没人喊": (
        edit("modules/shops/operations.py", "events.emit(conn, ", "print("),
        "shops/card.py 登记了事件 shops.enabled，代码里没有人喊",
    ),
    "喊了没登记": (
        add_to("modules/orders/service.py", 'def x(e, c): e.emit(c, "orders.done")'),
        "喊了 orders.done，orders/card.py 的 emits 里没有登记",
    ),
    "替别人喊": (
        add_to("modules/orders/service.py", 'def x(e, c): e.emit(c, "shops.enabled")'),
        "orders 替别人喊了 shops.enabled",
    ),
    "写坏一行": (
        add_to("modules/orders/jobs.py", "def x(:"),
        "这一行写坏了",
    ),
    "把 put_ids 单独拿出来": (
        add_to(
            "modules/collect/jobs.py",
            "from sim.wiring.core.queue import put_ids\n"
            "def x(c): put_ids(c, 'orders.review_now', team_id=1, ids=[1])",
        ),
        "写成 queue.put_ids(…)、events.emit(…)，不要单独拿出来",
    ),
    "把 emit 单独拿出来": (
        add_to(
            "modules/orders/jobs.py",
            "from sim.wiring.core.events import emit\n"
            "def x(c): emit(c, 'shops.enabled', team_id=1, ids=[1])",
        ),
        "写成 queue.put_ids(…)、events.emit(…)，不要单独拿出来",
    ),
    "给 put_ids 换个名字再用": (
        add_to("modules/collect/jobs.py", "again = queue.put_ids"),
        "写成 queue.put_ids(…)、events.emit(…)，不要单独拿出来",
    ),
    "任务名写在后面": (
        add_to("modules/collect/jobs.py", 'def x(q, c): q.put_ids(c, task="orders.review_now")'),
        "任务名要直接写出来，不要拼",
    ),
    "接口里看全部团队": (
        add_to(
            "modules/orders/routes.py",
            "def x():\n    with db.tx(db.all_teams()) as conn: return service.to_pull(conn)",
        ),
        "模块里不许看全部团队",
    ),
    "换个写法看全部团队": (
        add_to("modules/orders/jobs.py", "every = db.Scope(all_teams=True)"),
        "模块里不许看全部团队",
    ),
    "用 urllib 连外面": (
        add_to("modules/orders/jobs.py", "from urllib.request import urlopen"),
        "自己连了外面",
    ),
    "平台里用 urllib 连外面": (
        add_to("platforms/walmart/read.py", "import urllib.request"),
        "自己连了外面",
    ),
    "client.py 里另开一个口子": (
        add_to("platforms/walmart/client.py", "def put(call: str) -> str: ..."),
        "platforms/walmart/client.py 多了 put。client.py 给别人用的只许有 get 和 change",
    ),
    "口子开在 client.py 的类里": (
        add_to("platforms/walmart/client.py", "class Shop:\n    async def put(self) -> None: ..."),
        "platforms/walmart/client.py 多了 put。client.py 给别人用的只许有 get 和 change",
    ),
    "从外面用 client.py 自己的": (
        add_to("platforms/walmart/read.py", "def x() -> str: return client._put('/price')"),
        "client.py 里下划线开头的只给它自己用",
    ),
    "接口没登记限速": (
        edit("platforms/walmart/limits.py", '"GET /orders"', '"GET /order"'),
        "要连 GET /orders，没有登记限速",
    ),
    "动作用的接口没登记限速": (
        edit("platforms/walmart/send.py", '"PUT /price"', '"PUT /prices"'),
        "要连 PUT /prices，没有登记限速",
    ),
    "限速写了两份": (
        lambda root: (
            write("platforms/walmart/more/__init__.py", "")(root),
            write("platforms/walmart/more/limits.py", 'LIMITS = {"PUT /price": 1}')(root),
            None,
        )[-1],
        "walmart 的 PUT /price 限速写了两份：platforms/walmart/limits.py、platforms/walmart/more",
    ),
    "接口名放在变量里": (
        add_to("platforms/walmart/read.py", "def x(call: str): return client.get(call)"),
        "接口名要直接写出来",
    ),
    "登记卡引用了别的代码": (
        add_to("modules/orders/card.py", "from sim.wiring.core import db  # noqa"),
        "登记卡只许引用 core.card",
    ),
    "事件名是拼的": (
        add_to("modules/orders/service.py", 'def x(e, c, n): e.emit(c, f"orders.{n}")'),
        "事件名要直接写出来，不要拼",
    ),
    "替别人排任务": (
        add_to("modules/collect/jobs.py", 'def x(q, c): q.put_ids(c, "orders.review_now")'),
        "collect 替 orders 排了任务 orders.review_now。改法：collect 喊一声",
    ),
    "排了没有的任务": (
        add_to("modules/orders/jobs.py", 'def x(q, c): q.put_ids(c, "orders.reveiw")'),
        "排了任务 orders.reveiw，orders/card.py 上没有这个任务",
    ),
    "听了没有从头算": (
        edit("modules/library/card.py", '    rebuild="0 9 * * *",\n', ""),
        "library 有听来的或自己排的任务，可是没有“从头算一遍”",
    ),
    "自己排的任务没有从头算": (
        edit("modules/submit/card.py", '    rebuild="20 9 * * *",\n', ""),
        "submit 有听来的或自己排的任务，可是没有“从头算一遍”",
    ),
    "两块同一时刻从头算": (
        edit("modules/submit/card.py", '"20 9 * * *"', '"0 9 * * *"'),
        "每晚在同一时刻从头算。错开",
    ),
    "大家共用的事要存下来": (
        edit(
            "modules/library/card.py",
            'Do("on_offers_changed")',
            'Do("on_offers_changed", off="keep")',
        ),
        "library 听 catalog.offers_changed 写了 keep",
    ),
    "任务名是拼的": (
        add_to("modules/orders/jobs.py", 'def x(q, c, n): q.put_ids(c, f"orders.{n}")'),
        "任务名要直接写出来，不要拼",
    ),
    "锁写错了任务名": (
        edit("modules/orders/card.py", 'locks={"check"', 'locks={"chekc"'),
        "orders 的 locks 里写了 chekc，卡上没有这个任务",
    ),
    "抢别人的表": (
        edit("modules/orders/card.py", '"orders.pulls")', '"orders.pulls", "shops.shops")'),
        "orders 登记了表 shops.shops。一张表只有一个主人",
    ),
    "两个人写同一种": (
        edit(
            "modules/library/card.py", "    rebuild=", '    handles={"offer": "x"},\n    rebuild='
        ),
        "收件箱里的 offer 有两个人要写",
    ),
    "名字和文件夹不一样": (
        edit("modules/orders/card.py", 'name="orders"', 'name="order"'),
        "orders/card.py 里写的名字是 order，要和文件夹一样",
    ),
    "一个迁移动两个模块": (
        add_to("migrations/0006_orders_base.sql", "alter table shops.shops add column x int;"),
        "migrations/0006_orders_base.sql orders 写了 shops 的表 shops.shops",
    ),
    "给别人的表直接加列": (
        add_to("migrations/0006_orders_base.sql", "alter table library.items add column x int;"),
        "migrations/0006_orders_base.sql orders 写了 library 的表 library.items。一张表只有一个"
        "模块写。改法：call library 开放的过程（library.add_metric、library.drop_metric）",
    ),
    "登记表只许加行，不许加列": (
        add_to("migrations/0006_orders_base.sql", "alter table collect.kinds add column x int;"),
        "migrations/0006_orders_base.sql orders 写了 collect 的表 collect.kinds",
    ),
    "加列藏在 execute 里": (
        add_to(
            "migrations/0006_orders_base.sql",
            "do $$ begin execute 'alter table library.items add column x int'; end $$;",
        ),
        "migrations/0006_orders_base.sql orders 写了 library 的表 library.items",
    ),
    "直接调别人的数据库函数": (
        add_to(
            "modules/orders/service.py",
            SQL.format("select library.put_metric('sold', '{1}', '{1}')"),
        ),
        "orders 直接调了 library 的数据库函数 library.put_metric",
    ),
    "建表文件里调没开放的函数": (
        add_to(
            "migrations/0006_orders_base.sql", "select library.put_metric('sold', '{1}', '{1}');"
        ),
        "migrations/0006_orders_base.sql orders 直接调了 library 的数据库函数 library.put_metric",
    ),
    "外键没指着开放的那几列": (
        # 不写列就是指着主键 id，甲团队的东西就能挂到乙团队的店上
        add_to(
            "migrations/0006_orders_base.sql",
            "create table orders.x (shop_id bigint references shops.shops);",
        ),
        "migrations/0006_orders_base.sql orders 的外键指着 shops.shops (id)，shops 没有开放这个键。"
        "只许指它写明的：shops.shops (team_id, id)",
    ),
    "外键指着没开放的表": (
        add_to(
            "migrations/0006_orders_base.sql",
            "create table orders.x (team_id bigint, product_id bigint,"
            " foreign key (team_id, product_id) references library.items (team_id, product_id));",
        ),
        "orders 的外键指着 library.items (team_id, product_id)，library 没有开放这个键",
    ),
    "平台的函数名写错": (
        edit("platforms/walmart/read.py", "def pull_orders", "def pull_order"),
        "platforms/walmart/read.py 的 pull_order，没有哪一块问它要",
    ),
    "平台多写了没人要的": (
        add_to("platforms/walmart/read.py", "def pull_ads(shop_id: int): ..."),
        "platforms/walmart/read.py 的 pull_ads，没有哪一块问它要",
    ),
    "问平台要的名字写错": (
        edit("modules/orders/service.py", '"pull_orders")', '"pull_oders")'),
        "问平台要 pull_oders，没有一家的 read.py 写了它",
    ),
    "问平台要的名字放在变量里": (
        add_to("modules/orders/service.py", "def x(p): return getattr(read.of(p), 'pull_orders')"),
        "问平台要东西，写成 read.of(平台).函数名(…)，不要放在变量里",
    ),
    "从总口里单拿一个函数": (
        add_to("modules/orders/jobs.py", "from sim.wiring.platforms.read import of"),
        "问平台要东西，写成 read.of(平台).函数名(…)，不要放在变量里",
    ),
    "会改店铺的写进了 read.py": (
        add_to(
            "platforms/walmart/read.py", "def x(): return client.change(1, 'DELETE', 'x:1', {})"
        ),
        "会改店铺的只写在 send.py 里",
    ),
    "只看的转手去用 send.py": (
        add_to("platforms/walmart/read.py", "from sim.wiring.platforms.walmart.send import send"),
        "会改店铺的只写在 send.py 里",
    ),
    "会改店铺的写进了别的文件": (
        write(
            "platforms/walmart/items.py",
            "from .client import change\ndef retire(): return change(1, 'DELETE', 'x:1', {})",
        ),
        "platforms/walmart/items.py:1 会改店铺的只写在 send.py 里",
    ),
    "同一个动作写了两份": (
        lambda root: (
            write("platforms/walmart/more/__init__.py", "")(root),
            write("platforms/walmart/more/send.py", 'ACTIONS = {"price": ""}\ndef send(): ...')(
                root
            ),
            None,
        )[-1],
        "walmart 的 price 写了两份：platforms/walmart/more/send.py、platforms/walmart/send.py",
    ),
    "平台没写登记时填什么": (
        lambda root: (root / "platforms/walmart/form.py").unlink(),
        "platforms/walmart/ 少了 form.py",
    ),
    "文件夹少了 __init__": (
        write("platforms/walmart/more/read.py", ""),
        "platforms/walmart/more/ 少了 __init__.py，引用检查看不见里面的文件",
    ),
    "新文件夹忘了登记卡": (
        write("modules/ads/__init__.py", ""),
        "modules/ads/ 没有登记卡 card.py",
    ),
    "平台的文件写坏一行": (
        add_to("platforms/walmart/read.py", "def x(:"),
        "platforms/walmart/read.py",
    ),
    "动作名放在变量里": (
        add_to(
            "modules/orders/jobs.py",
            "from sim.wiring.modules.submit import public\n"
            "def x(c, a): public.put(c, 1, 1, a, 'listing:1', {})",
        ),
        "动作的名字要直接写出来，不要拼",
    ),
    "问的动作名放在变量里": (
        add_to(
            "modules/orders/jobs.py",
            "from sim.wiring.modules.submit import public\ndef x(a): public.can('walmart', a)",
        ),
        "问的动作的名字要直接写出来，不要拼",
    ),
    "拆了还留着代码": (
        edit("modules/orders/card.py", "    level=80,", '    level=80,\n    gone="试一下",'),
        "modules/orders/ 已经拆了，只留 card.py。还剩着：__init__.py、jobs.py",
    ),
    "还在用拆掉的": (
        edit("modules/catalog/card.py", "    level=40,", '    level=40,\n    gone="试一下",'),
        "library 写了要用 catalog，catalog 已经拆了（试一下）",
    ),
    "触发器替别人干活": (
        add_to(
            "migrations/0004_catalog_base.sql",
            "create function catalog.f() returns trigger language plpgsql as $$ begin"
            " insert into library.items values (1, 1); return null; end $$;",
        ),
        "catalog 写了 library 的表 library.items",
    ),
    "函数里拼句子": (
        add_to("migrations/0006_orders_base.sql", "do $$ begin execute 'drop table x'; end $$;"),
        "数据库函数里 execute 的句子，表名要写死，而且是自己的表",
    ),
    "函数里表名是拼的": (
        add_to(
            "migrations/0006_orders_base.sql",
            "do $$ begin execute format('update orders.lines set verdict = null from library.%I',"
            " 'items'); end $$;",
        ),
        "数据库函数里 execute 的句子，表名要写死，而且是自己的表",
    ),
    "模块名写死、表名是拼的": (
        add_to("modules/orders/service.py", 'def x(c, t): c.execute(f"select 1 from library.{t}")'),
        "表名不许拼出来",
    ),
    "迁移撞号": (
        write("migrations/0006_shops_more.sql", "select 1;"),
        "0006_orders_base.sql 和 0006_shops_more.sql 用了同一个号",
    ),
    "迁移没写模块": (
        write("migrations/0009_misc.sql", "select 1;"),
        "0009_misc.sql 的名字要写成 四位数_模块名_做什么.sql",
    ),
    "直接碰队列": (
        add_to("modules/orders/jobs.py", SQL.format("delete from jobs.procrastinate_jobs")),
        "不许直接碰队列的表",
    ),
    "按名字找模块": (
        add_to("modules/orders/jobs.py", "import importlib"),
        "不许按名字找模块，检查看不见",
    ),
    "core 认识模块": (
        add_to("core/switches.py", SQL.format(LATE)),
        "core 不许碰 orders.lines。core 不认识任何模块",
    ),
}
ORDERS_EMIT = '    emits={"orders.judged": Event("订单")},\n    every='
SHOPS_LISTEN = '    listens={"orders.judged": Do("check_link")},\n    every='


@pytest.mark.parametrize("name", WRONG)
def test_wrong_wiring(name: str, tmp_path: Path) -> None:
    root = _copy(tmp_path)
    do, says = WRONG[name]
    do(root)
    found = checks.static(root)
    assert any(says in p for p in found), found


#: 会连外面的库，一个都不许漏
DIAL = ("httpx", "requests", "curl_cffi", "aiohttp", "urllib3", "http.client", "socket")
#: 在哪个文件里多写了哪一句，该说什么
WRONG_IMPORT = {
    "绕过 public": (
        "modules/orders/jobs.py",
        "from sim.wiring.modules.catalog import service as other  # noqa",
        "把要用的函数放进对方的 public.py",
    ),
    "绕成圈": (
        "modules/shops/service.py",
        "from sim.wiring.modules.orders import public",
        "两个模块互相要用，说明有一边方向反了",
    ),
    "core 引用模块": (
        "core/db.py",
        "from sim.wiring.modules.shops import public",
        "core 里不许引用 modules",
    ),
    "规则碰数据库": (
        "modules/orders/rules.py",
        "from sim.wiring.core import db",
        "rules.py 只收数字、返回结论",
    ),
    "绕过 submit 发平台": (
        "modules/orders/jobs.py",
        "from sim.wiring.platforms import send",
        "绕过它就没有账本、总闸和每天上限了",
    ),
    "绕过 submit 直接用某个平台的": (
        "modules/library/jobs.py",
        "from sim.wiring.platforms.walmart.send import send",
        "不许点名哪一家平台的文件",
    ),
    "点名某个平台里别的文件": (
        "modules/orders/jobs.py",
        "from sim.wiring.platforms.walmart import client",
        "不许点名哪一家平台的文件",
    ),
    "点名某个平台": (
        "modules/orders/jobs.py",
        "from sim.wiring.platforms import walmart",
        "不许点名哪一家平台的文件",
    ),
    "自己按名字找平台": (
        "modules/shops/jobs.py",
        "from sim.wiring.platforms.find import find",
        "不许点名哪一家平台的文件",
    ),
    "自己连外面": (
        "modules/orders/jobs.py",
        "\n".join(f"import {x}" for x in DIAL),
        "平台的写进那一家的 client.py",
    ),
    "平台里不经过 client 连外面": (
        "platforms/walmart/read.py",
        "import httpx",
        "平台的写进那一家的 client.py",
    ),
}


@pytest.mark.parametrize("name", WRONG_IMPORT)
def test_wrong_import(name: str, tmp_path: Path) -> None:
    root = _copy(tmp_path)
    file, line, says = WRONG_IMPORT[name]
    if name == "绕成圈":
        # 两边都只走 public，照样是圈
        add_to("modules/orders/service.py", "from sim.wiring.modules.shops import public")(root)
        write("modules/orders/public.py", "from sim.wiring.modules.orders import service")(root)
    add_to(file, line)(root)
    found = squeeze("".join(checks.lint(tmp_path)))
    assert squeeze(says) in found, found
    # 说得出是哪个文件。绕圈的只说得出是哪两块
    where = file.removesuffix(".py").replace("/", ".") if name != "绕成圈" else "shops"
    assert where in found, found
    if name == "自己连外面":
        assert all(f"orders.jobs->{x.split('.')[0]}(" in found for x in DIAL), found


def test_right_import(tmp_path: Path) -> None:
    """不许误伤：经过 submit 的 public.py 间接用到 send，平台的 client.py 连外面，都是对的。

    飞书放在 outside/，文件名叫 send.py，哪一块都能引用，不会被当成一家平台。
    """
    root = _copy(tmp_path)
    add_to("modules/orders/jobs.py", "from sim.wiring.modules.submit.public import put")(root)
    edit("modules/orders/card.py", '"catalog", "library")', '"catalog", "library", "submit")')(root)
    add_to("platforms/walmart/client.py", "import httpx, socket\nfrom urllib import request")(root)
    # 换令牌不改店铺。写明了是例外，就放行
    token = 'EXCEPT = {"new_token": "换令牌"}\ndef new_token(): return _post()\ndef _post(): ...'
    add_to("platforms/walmart/client.py", token)(root)
    add_to("modules/orders/jobs.py", "from urllib.parse import quote")(root)
    write("outside/feishu/__init__.py", "")(root)
    write("outside/feishu/send.py", "import httpx\n\ndef push(words: str) -> None: ...")(root)
    add_to("modules/orders/jobs.py", "from sim.wiring.outside.feishu.send import push")(root)
    assert checks.static(root) == []
    assert checks.lint(tmp_path) == []
    assert links.scan(root).platforms.keys() == links.scan().platforms.keys()


def test_wrong_end_to_end(tmp_path: Path) -> None:
    """真的跑一遍检查命令。装不上的点名；改坏合同的，加了 --accept 也不收。"""
    root = _copy(tmp_path)
    add_to("modules/orders/jobs.py", "x = not_there")(root)
    done = _run(root, "sim.wiring.checks")
    assert done.returncode == 1
    assert "orders/jobs.py 装不上：NameError" in done.stdout

    edit("modules/orders/jobs.py", "x = not_there", "")(root)
    edit(
        "migrations/0002_shops_base.sql",
        "id, name, status, platform from",
        "id, name, platform from",
    )(root)
    was = (root / "contracts/shops.json").read_bytes()
    done = _run(root, "sim.wiring.checks", "--accept")
    assert done.returncode == 1
    assert "合同里的“视图 shops.pub_shops 列 status”没有了" in done.stdout
    assert (root / "contracts/shops.json").read_bytes() == was


def test_wrong_database(world: World) -> None:
    """视图没写 security_invoker，会把所有团队的行露出来；库里有没人认领的表。"""
    before(world)
    world.owner.execute("create view orders.pub_lines as select * from orders.lines")
    world.owner.execute("create table orders.extra (id int)")
    world.owner.execute(f"grant select on orders.pub_lines to {NAME}_team")
    world.owner.execute("insert into collect.kinds values ('review', '评价')")
    world.owner.execute("insert into shops.platforms values ('temu', '示例', false, 'app')")
    world.owner.execute("create table orders.leaky (team_id bigint)")
    added = "insert into submit.actions (action, label, destroys, put_by) values"
    world.owner.execute(f"{added} ('match', '跟卖', false, 'publish')")
    world.owner.execute("update submit.actions set stopped = true where action = 'retire'")
    world.owner.execute("insert into library.metrics values ('hot', '热', 'orders', 'count', true)")
    world.owner.execute("update library.metrics set owner = 'catalog' where code = 'sold'")
    try:
        with db.tx(db.team(world.teams[0])) as conn:
            seen = conn.execute("select distinct team_id from orders.pub_lines").fetchall()
        assert len(seen) == 3  # 真的露了
        wired = links.scan()
        wired.said["动作", "pirce", "orders"] = "modules/orders/routes.py:1"
        wired.said["问的动作", "pirce", "orders"] = "modules/orders/routes.py:2"
        wired.said["动作", "price", "orders"] = "modules/orders/routes.py:3"
        found = "\n".join(checks.database_matches(wired, checks.facts(world.owner)))
    finally:
        world.owner.execute("drop view orders.pub_lines")
        world.owner.execute("drop table orders.extra, orders.leaky")
        world.owner.execute("delete from collect.kinds where kind = 'review'")
        world.owner.execute("delete from shops.platforms where code = 'temu'")
        world.owner.execute("delete from submit.actions where action = 'match'")
        world.owner.execute("update submit.actions set stopped = false")
        world.owner.execute("delete from library.metrics where code = 'hot'")
        world.owner.execute("update library.metrics set owner = 'orders' where code = 'sold'")
    assert "视图 orders.pub_lines 没写 security_invoker" in found
    assert "库里有表 orders.extra，没有哪个模块登记它" in found
    assert "收件箱里的种类 review，没有模块写 handles 认领" in found
    assert "平台 temu，platforms/ 下面没有它的文件夹" in found
    assert "表 orders.leaky 有 team_id，没装团队隔离" in found
    assert "routes.py:1 要做动作 pirce，没有登记进 submit.actions" in found
    assert "routes.py:2 要做动作 pirce，没有登记进 submit.actions" in found
    assert "routes.py:3 orders 往账本里放了 price，登记的是只归 submit 放" in found
    assert "动作 match 登记的是归 publish 放，没有这一块" in found
    assert "列表上的数 hot（orders），没有哪一块往里放" in found
    assert "列表上的数 sold（orders），没有登记进 library.metrics" in found
    assert "动作 match，没有一个平台的 send.py 写了怎么交" in found
    assert "动作 retire，没有登记进 submit.actions" in found


def test_contract() -> None:
    """加可以，删、改名、改类型、加必填的都不行。"""
    old = {
        "视图 catalog.pub_offers 列 title": "text",
        "任务 orders.check 收 shop_id": "必填",
        "接口 GET /api/orders/lines 返回 [].verdict": "null|string",
    }
    assert checks.contract_kept(old, old, {}) == []
    more = {
        **old,
        "视图 catalog.pub_offers 列 brand": "text",
        "任务 orders.check 收 deep": "可不给",
    }
    assert checks.contract_kept(old, more, {}) == []

    def says(new: dict[str, str], retired: dict[str, str] | None = None) -> str:
        return "\n".join(checks.contract_kept(old, new, retired or {}))

    renamed = {k.replace("title", "name"): v for k, v in old.items()}
    assert "“视图 catalog.pub_offers 列 title”没有了" in says(renamed)
    assert "旧的留着，另加一个新的" in says(renamed)
    assert says(renamed, {"视图 catalog.pub_offers 列 title": "换成 name，没人读了"}) == ""
    assert "从“text”变成了“integer”" in says({**old, "视图 catalog.pub_offers 列 title": "integer"})
    assert "是新加的必填项" in says({**old, "任务 orders.check 收 deep": "必填"})


@pytest.mark.parametrize(
    ("name", "touched"),
    [
        ("catalog", ["library", "orders"]),
        ("catalog.offers", ["library", "orders"]),
        ("catalog.offers_changed", ["library", "orders"]),
        ("catalog.pub_offers", ["library", "orders"]),
        ("shops.enabled", ["orders"]),
        ("shops.shops", ["orders", "submit"]),
        ("collect.inbox", []),
        ("library", ["orders"]),
        ("library.products_added", ["orders"]),
        ("submit", []),
        ("orders.lines", []),
    ],
)
def test_impact(name: str, touched: list[str]) -> None:
    found = impact.look(name, links.scan())
    assert [m for m in found.touched if m in BASE] == touched
    said = impact.show(name, found)
    assert "改完至少跑：uv run pytest" in said
    assert "会用到的页面：" in said
    cards = registry.current().cards
    assert all(b.title in said for m in touched for b in cards[m].blocks)
    assert all(t in found.tests for t in [name.split(".")[0], *touched])
