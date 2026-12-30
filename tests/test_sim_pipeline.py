"""采集整条线的小场：真的数据库、真的进程、真的 HTTP，随机杀，最后对账。

大场用 python -m sim.pipeline.run 手动跑，见 sim/pipeline/README.md。
"""

import asyncio
import contextlib
import dataclasses
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
import uuid
import zlib
from argparse import Namespace
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from cryptography.fernet import Fernet
from psycopg.types.json import Jsonb

from sim.collect.control import Door, Gate, Tally, Trouble
from sim.pipeline import amazon, api, base, parser, scenes
from sim.pipeline.applier import SOON, Applier, Broke
from sim.pipeline.ask import Taken, ask, fill, resume
from sim.pipeline.base import ROOT, SQL, connect
from sim.pipeline.field import ZIPS, Field, codes
from sim.pipeline.kinds.product.write import translate
from sim.pipeline.stage import Plan, Stage
from sim.pipeline.worker import Api, Worker
from tests.conftest import ADMIN

#: 这两个场面多半时间在等，另开两个程序，和大场同时跑，省时间
APART = {
    "deadly": "--teams 2 --asins 200 --workers 2 --speed 12 --warm 20",
    "halfway": "--teams 2 --asins 3000 --workers 3 --speed 12 --warm 40",
}


@pytest.fixture(scope="module")
def apart() -> Iterator[dict[str, subprocess.Popen[str]]]:
    run = {
        scene: subprocess.Popen(  # noqa: S603  命令是写死的
            [sys.executable, "-m", "sim.pipeline.run", "--scene", scene, *how.split()],
            cwd=ROOT,
            env={**os.environ, "EQE_TEST_ADMIN_URL": ADMIN},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for scene, how in APART.items()
    }
    yield run
    for p in run.values():  # 它自己会拆库、拆账号，所以是请它停，不是硬杀
        p.send_signal(signal.SIGINT)
        p.wait(30)


def _field(plan: Plan, *programs: str) -> Iterator[Field]:
    with Stage(ADMIN, plan) as stage:
        stage.add_all()
        stage.start(*programs)
        if not programs:
            stage.ready()
        yield Field(stage)


@pytest.fixture(scope="module")
def line() -> Iterator[Field]:
    """整条线都开着。总闸从每秒 10 个开始，不从头学，省时间。"""
    yield from _field(Plan(teams=3, workers=4, speed=12, warm=10))


@pytest.fixture(scope="module")
def quiet() -> Iterator[Field]:
    """只有写入者和后台，不采。拿来一步一步试。"""
    for f in _field(Plan(teams=2, workers=1), "applier", "listeners"):
        f.fix_flaky()  # 这里不试坏听众，别让它的重试拖时间
        yield f


@pytest.mark.usefixtures("apart")
def test_whole_line_with_kills(line: Field) -> None:
    """三个团队、不停来订单、世界在变、随机杀采集进程、接口、写入者。一条一条对账。"""
    a = Namespace(teams=3, asins=1500, seconds=28.0, kill=True)
    found = scenes.full(line, a)
    assert line.kills >= 10
    assert not [f"{x.what}：{x.say}" for x in found if not x.good]


def test_ratings_page_needs_no_change_elsewhere(line: Field) -> None:
    """评分页是后来加的一种：一个文件夹、两行登记。整条线照样走得通。"""
    line.stage.add_worker("r1", kinds=("ratings",))
    line.stage.start("r1")
    batch = line.ask(1, "ratings", codes(700_001, 60))
    line.until(line.all_done, 60, "采完评分")
    r = line.row(
        "select n_ok, n_total, (select count(*) from catalog.product_signals g"
        " join catalog.products p on p.id = g.product_id where p.code ^@ 'B00070') as kept"
        " from collect.batches where id = %s",
        batch,
    )
    assert r["n_total"] == 60
    assert r["n_ok"] == r["kept"] > 40


def test_shut_line_hands_its_work_to_another(line: Field) -> None:
    """两条线路，一条被人关掉：没开始采的马上交还，另一条接着采，也不算没有回音。

    不交还的话，关掉的那条还在报数、还在续租，一占就是一个小时。
    """
    line.stage.add_line(line.admin, "spare")
    line.stage.add_worker("s1", line="spare")
    batch = line.ask(2, "upload", codes(800_001, 300))
    held = "select count(*) as n from collect.packages where state = 'leased' and worker ^@ 'w'"
    of_batch = f"{held} and batch_id = %s"
    line.until(lambda: line.row(of_batch, batch)["n"] > 1, 30, "领走几包")
    line.admin.execute("update collect.lines set is_on = false where line = 'demo'")
    line.stage.start("s1")
    line.until(lambda: line.row(held)["n"] == 0, 10, "交还")
    order = line.order(1, codes(910_001, 2), ZIPS[1])
    told = "select count(*) as n from sim.order_prices where batch_id = %s"
    line.until(lambda: line.row(told, order)["n"] == 2, 20, "审单由另一条线路采")
    line.admin.execute("update collect.lines set is_on = true where line = 'demo'")
    line.until(line.all_done, 60, "做完")
    most = "select max(lease) as n from collect.packages where batch_id = any(%s)"
    assert line.row(most, [batch, order])["n"] == 1  # 交还的退回一次，没有哪一包算过没有回音
    line.stage.kill("s1")


def test_broken_pages_do_not_stop_the_line(line: Field) -> None:
    """九成页面突然残缺，多半是改版：不算被拦，整条线不许全停，审单不能跟着停。"""
    line.new_world()
    began = line.row("select clock_timestamp() as t")["t"]
    line.stage.amazon("/_set?base_soft=0.9")
    line.ask(1, "recollect", codes(1, 400))
    count = "select count(*) as shut from collect.pace_log where state = 'closed' and at > %s"
    seen = line.stage.amazon("/_count").get("thin", 0)
    line.until(lambda: line.stage.amazon("/_count").get("thin", 0) > seen + 250, 30, "看够残缺")
    line.stage.amazon("/_set?base_soft=0.02")
    assert line.row(count, began)["shut"] == 0
    order = line.order(1, codes(900_001, 2), ZIPS[0])
    told = "select count(*) as n from sim.order_prices where batch_id = %s"
    line.until(lambda: line.row(told, order)["n"] == 2, 30, "审单要的价")
    assert not line.all_done()  # 前面那一大批还没采完，审单没有等它


@pytest.mark.parametrize("scene", APART)
def test_scene_apart(apart: dict[str, subprocess.Popen[str]], scene: str) -> None:
    """deadly：一个编号谁打开谁死，最后只丢它一个。halfway：名单排到一半停下，接着采，一个不少。"""
    said, _ = apart[scene].communicate(timeout=120)
    lines = said.splitlines()
    assert apart[scene].returncode == 0, "\n".join(lines[-40:])
    assert not [x for x in lines if x.startswith("没过")]
    want = {"deadly": "过   只丢了那一个", "halfway": "过   名单上每一个都有结果"}[scene]
    assert any(x.startswith(want) for x in lines)


# ---- 一步一步试的 ----


def _seen(key: str, at: float, price: int = 1000, **more: Any) -> dict[str, Any]:
    """一个编号采到了：有货，样样都有。"""
    return {
        "key": key,
        "at": at,
        "outcome": "ok",
        "missing": [],
        "stock_state": "in_stock",
        "price_cents": price,
        "ship_cents": 0,
        "prime_free": False,
        "title": "demo",
        "brand": "Acme",
        "images": ["a.jpg"],
        "days": 3,
        "channel": "FBA",
        "condition": "New",
        **more,
    }


def _put(f: Field, pack: dict[str, Any], items: list[Any], kind: str = "product") -> None:
    """不经过采集进程，直接往收件箱放一份。"""
    with connect(f.stage.url("collector")) as conn:
        conn.execute(
            "insert into collect.inbox"
            " (day, submit_id, package_id, lease, worker, lane, kind, format, n, parser_ver, body)"
            " values ((now() at time zone 'utc')::date, gen_random_uuid(), %s, %s, 'w1', 1,"
            " %s, 'json.zlib', %s, 1, %s)",
            (
                pack["id"],
                pack["lease"],
                kind,
                len(items),
                zlib.compress(json.dumps(items).encode()),
            ),
        )


def _hand_in(f: Field, pack: dict[str, Any], at: str, price: int) -> None:
    """整包都有货，都是这个价。"""
    _put(f, pack, [_seen(k, float(at), price) for k in pack["keys"]])


def _claim(f: Field, seconds: float = 600, worker: str = "w1") -> dict[str, Any] | None:
    with connect(f.stage.url("collector")) as conn:
        got = conn.execute(
            "select * from collect.claim(%s, '{0,1,2}', %s * interval '1 second')",
            (worker, seconds),
        )
        return got.fetchone()


def _packed(f: Field, first: int) -> None:
    """等后台把这一个编号所在的那一包装好。"""
    ready = "select count(*) as n from collect.packages where state = 'ready' and keys && %s"
    f.until(lambda: f.row(ready, codes(first, 1))["n"], 10, "排好")


def _jobs(f: Field) -> int:
    """到现在一共排过几个任务。做完就删的也算。"""
    return int(f.row("select last_value as n from jobs.procrastinate_jobs_id_seq")["n"])


def _now(f: Field) -> str:
    return str(f.row("select extract(epoch from clock_timestamp())::text as t")["t"])


def test_package_waiting_for_the_writer_is_not_sent_again(quiet: Field) -> None:
    """写入者停得比租约久：已经交上来、还没写的，不会再发一次。"""
    quiet.stage.kill("applier")
    quiet.ask(1, "upload", codes(1, 5))
    quiet.until(lambda: quiet.row("select count(*) as n from collect.packages")["n"], 10, "排好")
    pack = _claim(quiet, seconds=0.2)
    assert pack
    _hand_in(quiet, pack, _now(quiet), 1000)
    time.sleep(0.5)
    assert _claim(quiet, 0.2) is None
    quiet.stage.start("applier")
    quiet.until(quiet.all_done, 20, "写完")


def test_restarted_worker_lets_go_first(quiet: Field) -> None:
    """进程重启，头一次领活先放掉上一回的，不等租约。接口自己刚起来的那一阵，到点的也不收。"""
    batch = quiet.ask(1, "upload", codes(50, 3))
    _packed(quiet, 50)
    pack = _claim(quiet)
    assert pack
    with connect(quiet.stage.url("collector")) as conn:
        me = {"worker": "w1"}
        assert api.give(conn, me, api.Ask()) is None  # 没说是刚起来的，租约没到，不放
        api.hush()
        assert api.give(conn, me, api.Ask(fresh=True)) is None
        api.hush_until = 0.0
        again = api.give(conn, me, api.Ask())
    assert again
    assert (again["id"], again["lease"]) == (pack["id"], 2)
    _hand_in(quiet, again, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")
    assert quiet.row("select n_ok from collect.batches where id = %s", batch)["n_ok"] == 3


def test_orders_listen_to_both(quiet: Field) -> None:
    """价格没变，不喊“报价变了”，单子要靠“这一批完了”。单子记下以后价变了，要靠“报价变了”。"""
    has = "select array_agg(cost_cents) as cost from sim.order_prices where batch_id = %s"
    for _ in range(2):
        batch = quiet.order(1, codes(100, 2), "10001")
        pack = _claim(quiet)
        assert pack
        before = _jobs(quiet)
        _hand_in(quiet, pack, _now(quiet), 2000)
        quiet.until(quiet.all_done, 20, "写完")
    assert _jobs(quiet) - before == 1  # 第二回只排了审单那一个任务
    assert quiet.row(has, batch)["cost"] == [2000, 2000]
    quiet.ask(2, "recollect", codes(100, 2))  # 另一个团队又采了一遍，涨价了
    _packed(quiet, 100)
    pack = _claim(quiet)
    assert pack
    _hand_in(quiet, pack, _now(quiet), 2500)
    quiet.until(quiet.all_done, 20, "写完")
    assert quiet.row(has, batch)["cost"] == [2500, 2500]


def test_batch_of_fresh_products_ends_by_itself(quiet: Field) -> None:
    """全都刚采过，一个包都没有：不会再有人来收，排活的那一步自己算它做完，自己喊。"""
    quiet.order(1, codes(100, 2), "10001")
    pack = _claim(quiet)
    assert pack
    _hand_in(quiet, pack, _now(quiet), 3000)
    quiet.until(quiet.all_done, 20, "写完")
    before = _jobs(quiet)
    batch = quiet.ask(1, "daily", codes(100, 2))
    quiet.until(quiet.all_done, 20, "做完")
    assert _jobs(quiet) - before == 2  # 排名单的一个，听“这一批完了”的一个
    r = quiet.row("select state, n_reused, n_total from collect.batches where id = %s", batch)
    assert r == {"state": "done", "n_reused": 2, "n_total": 2}


def test_stopped_batch_that_is_already_complete(quiet: Field) -> None:
    """停着的时候最后几个交上来了：接着采的那一下要自己看一眼够不够，够了就喊，不然永远“在采”。"""
    batch = quiet.ask(1, "upload", codes(200, 3))
    _packed(quiet, 200)
    pack = _claim(quiet)
    assert pack
    with quiet.as_team("web", 1) as conn:
        conn.execute("update collect.batches set state = 'stopped' where id = %s", (batch,))
    _hand_in(quiet, pack, _now(quiet), 1000)
    state = "select state, n_ok from collect.batches where id = %s"
    quiet.until(lambda: quiet.row(state, batch)["n_ok"] == 3, 20, "收齐")
    assert quiet.row(state, batch)["state"] == "stopped"
    before = _jobs(quiet)
    with quiet.as_team("web", 1) as conn:
        assert resume(conn, 1, batch) == "done"
    assert _jobs(quiet) - before == 1


def test_list_is_filled_once_whatever_happens(quiet: Field) -> None:
    """两个后台同时排同一批，只算一份；排到一半停下，接着采时把剩下的排完。"""
    quiet.until(quiet.all_done, 20, "做完前面的")
    quiet.stage.kill("listeners")  # 免得后台抢着排
    batch = quiet.ask(1, "upload", codes(10_000, 2500))
    with quiet.as_team("worker", 1) as one, ThreadPoolExecutor(1) as pool:
        assert not fill(one, 1, batch)

        def other() -> bool:
            with quiet.as_team("worker", 1) as two:
                return fill(two, 1, batch)

        late = pool.submit(other)
        time.sleep(0.3)
        one.commit()
        with pytest.raises(Taken):
            late.result(10)
    with quiet.as_team("web", 1) as conn:
        conn.execute("update collect.batches set state = 'stopped' where id = %s", (batch,))
    quiet.admin.execute("delete from jobs.procrastinate_jobs")  # 原来排名单的那个任务已经散了
    with quiet.as_team("web", 1) as conn:
        assert resume(conn, 1, batch) == "filling"
    quiet.stage.start("listeners")
    state = "select b.state, n_total, (select sum(cardinality(keys)) from collect.packages p"
    state += " where p.batch_id = b.id)::int as packed from collect.batches b where id = %s"
    quiet.until(lambda: quiet.row(state, batch)["state"] == "running", 20, "排完")
    assert quiet.row(state, batch) == {"state": "running", "n_total": 2500, "packed": 2500}
    with quiet.as_team("web", 1) as conn:
        conn.execute("update collect.batches set state = 'cancelled' where id = %s", (batch,))


def test_unreadable_parcel(quiet: Field) -> None:
    """整份解不开：试三次标坏，原件留着，不拖住后面的。里面的编号从那一包拿走，另装一包再采。"""
    batch = quiet.ask(2, "upload", codes(300, 3))
    _packed(quiet, 300)
    pack = _claim(quiet)
    assert pack
    with connect(quiet.stage.url("collector")) as conn:
        conn.execute(
            "insert into collect.inbox"
            " (day, submit_id, package_id, lease, worker, lane, kind, format, n, parser_ver, body)"
            " values ((now() at time zone 'utc')::date, gen_random_uuid(), %s, 1, 'w1', 1,"
            " 'product', 'json.zlib', 3, 1, 'xx')",
            (pack["id"],),
        )
    bad = "select count(*) as n from collect.inbox where state = 'bad' and tries = 3"
    quiet.until(lambda: quiet.row(bad)["n"], 10, "标坏")
    again = _claim(quiet)  # 不用等租约到点
    assert again
    assert again["id"] != pack["id"]
    assert (again["keys"], again["tries"]) == (codes(300, 3), 1)
    _hand_in(quiet, again, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")
    assert quiet.row("select n_ok from collect.batches where id = %s", batch)["n_ok"] == 3


def _order(f: Field, first: int, n: int, team: int = 1) -> tuple[int, dict[str, Any]]:
    """排一包审单的，领走。审单的当场排好，不用等后台。"""
    batch = f.order(team, codes(first, n), "10001")
    pack = _claim(f)
    assert pack
    assert pack["batch_id"] == batch
    return batch, pack


def test_bad_input_does_not_hold_up_everyone(quiet: Field) -> None:
    """大类名里混进一大段网页，建索引报“太长”。这种错和“连接断了”是同一大类，不能当成断了一直重来。

    表上本来有一道“名字最长 200”挡在前面，这里拿掉它，看写入者自己认不认得。
    """
    junk = "".join(random.Random(1).choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6000))
    wall = "alter table catalog.rank_roots drop constraint rank_roots_name_check"
    quiet.admin.execute(wall)
    try:
        now = float(_now(quiet))
        sick, one = _order(quiet, 400, 3)
        well, two = _order(quiet, 410, 2, team=2)
        bad = _seen(codes(401, 1)[0], now, rank=5, rank_root=junk)
        _put(quiet, one, [_seen(codes(400, 1)[0], now), bad, _seen(codes(402, 1)[0], now)])
        _put(quiet, two, [_seen(k, now) for k in two["keys"]])
        state = "select state, n_ok from collect.batches where id = %s"
        quiet.until(lambda: quiet.row(state, well)["state"] == "done", 10, "后面那一份写完")
        quiet.until(lambda: quiet.row(state, sick)["n_ok"] == 2, 10, "同一份里好的写进去")
    finally:
        quiet.admin.execute(
            "alter table catalog.rank_roots add constraint rank_roots_name_check"
            " check (name <> '' and length(name) <= 200) not valid"
        )
    box = quiet.row(
        "select state, tries, error from collect.inbox where package_id = %s", one["id"]
    )
    assert (box["state"], box["tries"]) == ("bad", 3)
    assert codes(401, 1)[0] in box["error"]
    again = _claim(quiet)  # 坏的那一个另装了一包
    assert again
    assert again["keys"] == codes(401, 1)
    _hand_in(quiet, again, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")


@contextlib.contextmanager
def _poison(f: Field, table: str, when: str, does: str) -> Iterator[None]:
    """在一张表上装一个触发器：碰到这一行就出事。用完拿掉。"""
    f.admin.execute(
        "create function sim.poison() returns trigger language plpgsql as"
        f" $$ begin {does}; return new; end $$"
    )
    f.admin.execute(
        f"create trigger poison before insert or update on {table} for each row"
        f" when ({when}) execute function sim.poison()"
    )
    try:
        yield
    finally:
        f.admin.execute("drop function sim.poison cascade")


#: 把自己这条连接弄断。数据库自己没事，马上又连得上
CUT = "perform pg_terminate_backend(pg_backend_pid()); perform pg_sleep(1)"
BOX = "select state, tries, error from collect.inbox where package_id = %s"
GOT = "select state, n_ok from collect.batches where id = %s"


def test_item_that_cuts_the_connection_is_skipped(quiet: Field) -> None:
    """一碰就把数据库连接弄断的编号：断三次找到是这一份，再断三次找到是它，跳过，不再采。别的照写。"""
    now = float(_now(quiet))
    sick, one = _order(quiet, 480, 3)
    well, two = _order(quiet, 485, 2, team=2)
    deadly = codes(481, 1)
    with _poison(quiet, "catalog.products", f"new.code = '{deadly[0]}'", CUT):
        _put(quiet, one, [_seen(k, now) for k in one["keys"]])
        _put(quiet, two, [_seen(k, now) for k in two["keys"]])
        quiet.until(lambda: quiet.row(GOT, sick)["n_ok"] == 2, 20, "同一份里好的写进去")
        quiet.until(lambda: quiet.row(GOT, well)["state"] == "done", 10, "后面那一份写完")
        box = quiet.row(BOX, one["id"])
        assert (box["state"], box["tries"]) == ("bad", 1)  # 断的那几次不算次数，挑出来就标坏
        assert box["error"] == f"{deadly[0]}：连着 3 次把数据库连接弄断，跳过"
        # 不另装一包再采：再来一份，又要从头断六次，九回就是五十四次
        quiet.until(quiet.all_done, 20, "写完")
        assert quiet.row(GOT, sick) == {"state": "done", "n_ok": 2}
    told = "select outcome, reason, tries from collect.batch_log where batch_id = %s and key = %s"
    seen = quiet.row(told, sick, deadly[0])
    assert seen == {"outcome": "failed", "reason": "cuts", "tries": 1}


def test_parcel_that_cuts_the_connection_outside_any_item(quiet: Field) -> None:
    """断在记进度那一步，怪不到哪一个编号头上：一步一步往后退，最后整份当没读出来，不会一直重来。"""
    now = float(_now(quiet))
    sick, one = _order(quiet, 490, 2)
    with _poison(quiet, "collect.batches", f"new.id = {sick} and new.n_ok > 0", CUT):
        _put(quiet, one, [_seen(k, now) for k in one["keys"]])
        quiet.until(lambda: quiet.row(BOX, one["id"])["state"] == "bad", 20, "标坏")
    assert quiet.row(GOT, sick) == {"state": "running", "n_ok": 0}
    again = _claim(quiet)
    assert again
    assert again["keys"] == one["keys"]
    _hand_in(quiet, again, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")


def test_full_disk_waits_and_turns_red(quiet: Field) -> None:
    """磁盘、内存、连接数不够：不是哪一份的错，一直等，次数一次不加，系统页亮红。好了自己接着写，变回好。"""
    health = "select good, says from core.health where item = 'apply'"
    quiet.until(lambda: quiet.row(health)["good"], 10, "报到")
    batch, pack = _order(quiet, 495, 2)
    full = "raise exception '硬盘满了' using errcode = '53100'"
    with _poison(quiet, "catalog.products", f"new.code = '{pack['keys'][0]}'", full):
        _hand_in(quiet, pack, _now(quiet), 1000)
        quiet.until(lambda: not quiet.row(health)["good"], 10, "亮红")
        time.sleep(3)  # 早过了断三次的工夫
        assert "硬盘满了" in quiet.row(health)["says"]
        assert not quiet.row(health)["good"]
        assert quiet.row(BOX, pack["id"]) == {"state": "new", "tries": 0, "error": None}
    quiet.until(lambda: quiet.row(GOT, batch)["n_ok"] == 2, 10, "接着写")
    quiet.until(lambda: quiet.row(health)["good"], 10, "变回好")


def test_one_bad_time_loses_only_itself(quiet: Field) -> None:
    """一份里有的没写几点采的，有的结果写错，有的连编号都没写：各丢各的，好的照写。"""
    batch, pack = _order(quiet, 420, 6)
    keys, now = pack["keys"], float(_now(quiet))
    items = [_seen(k, now, 1234) for k in keys]
    items[1]["at"] = None
    items[2]["at"] = "昨天"
    items[3]["outcome"] = "fine"
    del items[4]["key"]
    _put(quiet, pack, items)
    kept = "select state, tries, error from collect.inbox where package_id = %s and state = 'bad'"
    quiet.until(lambda: quiet.admin.execute(kept, (pack["id"],)).fetchone(), 10, "标坏")
    assert quiet.row("select n_ok from collect.batches where id = %s", batch)["n_ok"] == 2
    error = quiet.row(kept, pack["id"])["error"]
    assert all(k in error for k in keys[1:4])
    assert "1 个没写是哪个编号" in error
    left = quiet.row("select keys, state from collect.packages where id = %s", pack["id"])
    assert left == {"keys": [keys[4]], "state": "leased"}  # 认不出是谁的，编号还在包里
    again = _claim(quiet)
    assert again
    assert again["keys"] == keys[1:4]
    for p in (again, {**pack, "keys": [keys[4]]}):
        _hand_in(quiet, p, _now(quiet), 1234)
    quiet.until(quiet.all_done, 20, "写完")
    assert quiet.row("select n_ok from collect.batches where id = %s", batch)["n_ok"] == 6


def test_old_collector_file_asks_for_nothing(quiet: Field) -> None:
    """换过去以前，旧采集器每天那份：价照写、照喊，等着采的包一个不多，别的批次一个数不动。"""
    quiet.until(quiet.all_done, 20, "做完前面的")
    keys = codes(470, 2)
    waiting = quiet.ask(1, "daily", keys)  # 同两个编号，新采集器也排着
    _packed(quiet, 470)
    with connect(quiet.stage.url("owner")) as conn:
        given = {"team": 1, "site": "US", "scope": "10001"}
        old = conn.execute(SQL["old_pack"], given).fetchone()
    assert old
    before, early = _jobs(quiet), float(_now(quiet)) - 13.5 * 3600
    blocked = {"key": keys[1], "at": early, "outcome": "failed", "reason": "blocked"}
    _put(quiet, {"id": old["package"], "lease": 0}, [_seen(keys[0], early, 777), blocked])
    box = "select state from collect.inbox where package_id = %s"
    quiet.until(lambda: quiet.row(box, old["package"])["state"] == "done", 10, "写完")
    price = "select price_cents as n from catalog.offers o join catalog.products p"
    price += " on p.id = o.product_id where p.code = %s"
    assert quiet.row(price, keys[0])["n"] == 777
    assert _jobs(quiet) > before
    left = "select batch_id, state, keys from collect.packages where state in"
    left += " ('ready', 'leased', 'silent', 'held')"
    assert quiet.admin.execute(left).fetchall() == [
        {"batch_id": waiting, "state": "ready", "keys": keys}
    ]
    assert quiet.row(GOT, waiting) == {"state": "running", "n_ok": 0}
    pack = _claim(quiet)
    assert pack
    _hand_in(quiet, pack, _now(quiet), 778)
    quiet.until(quiet.all_done, 20, "写完")


def test_missing_piece_is_not_a_change(quiet: Field) -> None:
    """这次少看到一样、下次又有了，一个字没变，不喊“资料变了”。真变了的，没看全也要喊。"""
    quiet.until(quiet.all_done, 20, "做完前面的")
    quiet.stage.kill("listeners")  # 留着任务好数
    words = "select count(*) as n from jobs.procrastinate_jobs where task_name = 'library.words'"
    whole = {
        "manufacturer": "Acme Ltd",
        "category_id": 7,
        "category_ids": [7],
        "category_path": "Home",
        "bullets": ["one", "two"],
        "description": "long text",
        "specs": {"weight": "1 lb"},
    }

    def look(**more: Any) -> int:
        """再采一遍，返回为它喊了几声“资料变了”。"""
        before = quiet.row(words)["n"]
        batch, pack = _order(quiet, 430, 1)
        _put(quiet, pack, [_seen(pack["keys"][0], float(_now(quiet)), **{**whole, **more})])
        state = "select state from collect.batches where id = %s"
        quiet.until(lambda: quiet.row(state, batch)["state"] == "done", 10, "写完")
        return int(quiet.row(words)["n"] - before)

    assert look() == 1
    assert look(description=None) == 0
    assert look() == 0
    assert look(specs=None, brand=None) == 0
    assert look() == 0
    assert look(description=None, bullets=["one", "three"]) == 1
    assert look(bullets=["one", "three"], title="new") == 1
    quiet.stage.start("listeners")
    quiet.until(quiet.all_done, 20, "听的人做完")


def _search(f: Field, words: list[str], kind: str = "keyword") -> tuple[int, list[dict[str, Any]]]:
    """一批按关键词或者按卖家搜的，一次搜索一包，领走。搜到以后接着采详情。"""
    row = f.row(
        "insert into collect.batches (team_id, kind, purpose, lane, site, scope, state, filled_at)"
        " values (1, %s, %s, 1, 'US', '10001', 'running', now()) returning id",
        kind,
        kind,
    )
    for word in words:
        f.admin.execute(
            "with s as (insert into catalog.searches (team_id, batch_id, kind, site, query)"
            " values (1, %(batch)s, %(kind)s, 'US', %(q)s) returning id)"
            " insert into collect.packages (team_id, batch_id, lane, kind, purpose, site, scope,"
            " keys, args, need_after) select 1, %(batch)s, 1, %(kind)s, %(kind)s, 'US', '10001',"
            " array[s.id::text], %(args)s, now() from s",
            {
                "batch": row["id"],
                "kind": kind,
                "q": Jsonb({"words" if kind == "keyword" else "seller": word}),
                "args": Jsonb({"detail": "upload"}),
            },
        )
    f.admin.execute(
        "update collect.batches set n_total = %s where id = %s", (len(words), row["id"])
    )
    f.admin.execute(
        "update collect.workers set kinds = '{product,keyword,seller}' where worker = 'w1'"
    )
    packs = [_claim(f) for _ in words]
    assert all(packs)
    return row["id"], [p for p in packs if p]


def test_search_that_failed_is_written_down(quiet: Field) -> None:
    """搜索那一包没有回音、整份解不开，都要写到那一次搜索上，不然批次做完了，那个词还写着“在搜”。"""
    batch, (silent, broken) = _search(quiet, ["lamp", "kettle"])
    quiet.admin.execute(
        "update collect.packages set state = 'silent', lease = 3 where id = %s", (silent["id"],)
    )
    with connect(quiet.stage.url("collector")) as conn:
        conn.execute(
            "insert into collect.inbox"
            " (day, submit_id, package_id, lease, worker, lane, kind, format, n, parser_ver, body)"
            " values ((now() at time zone 'utc')::date, gen_random_uuid(), %s, 1, 'w1', 1,"
            " 'keyword', 'json.zlib', 1, 1, 'xx')",
            (broken["id"],),
        )
    how = "select state, reason, done_at is not null as ended from catalog.searches where id = %s"
    one, two = int(silent["keys"][0]), int(broken["keys"][0])
    quiet.until(lambda: quiet.row(how, one)["state"] == "failed", 10, "没有回音的记下来")
    quiet.until(lambda: quiet.row(how, two)["state"] == "failed", 10, "解不开的记下来")
    assert quiet.row(how, one) == {"state": "failed", "reason": "lost", "ended": True}
    assert quiet.row(how, two) == {"state": "failed", "reason": "parse_error", "ended": True}
    quiet.admin.execute("update collect.batches set state = 'cancelled' where id = %s", (batch,))


@pytest.mark.parametrize(("kind", "first"), [("keyword", 440), ("seller", 445)])
def test_odd_code_in_a_search_is_skipped(quiet: Field, kind: str, first: int) -> None:
    """搜到的里面混进一个不像编号的：跳过它、记个数，别的照存。两次搜到同一个，详情只采一遍。"""
    batch, (one, two) = _search(quiet, ["lamp", "mug"], kind)
    now = float(_now(quiet))
    for pack, found in ((one, [*codes(first, 3), "sponsored-x"]), (two, codes(first + 2, 2))):
        items = [{"code": c, "page_no": 1, "rank": i} for i, c in enumerate(found)]
        got = {"key": pack["keys"][0], "at": now, "outcome": "ok", "missing": [], "pages_done": 1}
        _put(quiet, pack, [{**got, "items": items}], kind=kind)
    how = "select state, found, skipped from catalog.searches where id = %s"
    quiet.until(lambda: quiet.row(how, int(two["keys"][0]))["state"] == "done", 10, "写完")
    assert quiet.row(how, int(one["keys"][0])) == {"state": "done", "found": 3, "skipped": 1}
    packs = [_claim(quiet), _claim(quiet)]
    assert [p and p["keys"] for p in packs] == [codes(first, 3), codes(first + 3, 1)]
    for p in packs:
        assert p
        _hand_in(quiet, p, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")
    end = quiet.row("select state, n_total, n_ok from collect.batches where id = %s", batch)
    assert end == {"state": "done", "n_total": 6, "n_ok": 6}


def test_list_with_repeats_is_counted_once(quiet: Field) -> None:
    """同一个编号隔了一千行再出现：只采一遍，总数照去重以后的算，重了几行当场告诉人。"""
    wanted = [*codes(20_000, 1200), *codes(20_000, 3)]
    with quiet.as_team("worker", 1) as conn:
        lists = quiet.stage.folder / "lists"
        asked = ask(conn, team_id=1, purpose="daily", codes=wanted, lists=lists, now=True)
    assert asked.twice == 3
    r = quiet.row("select n_total, list_rows from collect.batches where id = %s", asked.batch)
    assert r == {"n_total": 1200, "list_rows": 1200}
    quiet.admin.execute(
        "update collect.batches set state = 'cancelled' where id = %s", (asked.batch,)
    )


def test_shut_line_does_not_hold_work(quiet: Field) -> None:
    """线路被人关掉、整条全停：接口都叫它交还，也不给它续租。交还的，另一条线路马上领得到。"""
    quiet.stage.add_line(quiet.admin, "spare")
    quiet.stage.add_worker("s1", line="spare")
    api.line_key = Fernet(quiet.stage.key)
    token = f"Bearer {quiet.stage.tokens['w1']}"
    later = (time.time() + 600) * api.speed
    shut = Gate(state="closed", rate=0, closed_until=later)
    rows = {
        "line": ("update collect.lines set is_on = %s where line = 'demo'", (False, True)),
        "gate": (
            "update collect.pace set memory = %s where line = 'demo'",
            (
                Jsonb({"gate": api.freeze(shut), "door": api.freeze(Door())}),
                Jsonb({"gate": api.freeze(Gate(rate=5)), "door": api.freeze(Door())}),
            ),
        ),
    }
    with connect(quiet.stage.url("collector"), autocommit=True) as conn:
        me = api.who(conn, token)
        beat = {"want": 1, "told": {}, "tried": 0, "refused": 0, "now": time.time()}
        assert not api.answer(conn, me, api.Beat(seq=1, packages=[], **beat))["hand_back"]
        for n, (change, (off, on)) in enumerate(rows.values()):
            batch, pack = _order(quiet, 450 + n, 1)
            quiet.admin.execute(change, (off,))
            until = "select ready_at from collect.packages where id = %s"
            # 租约只剩一半多一点就该续了，这里剩得很少
            quiet.admin.execute(
                "update collect.packages set ready_at = now() + interval '9 seconds' where id = %s",
                (pack["id"],),
            )
            before = quiet.row(until, pack["id"])
            mine = [(pack["id"], pack["lease"])]
            said = api.answer(
                conn, api.who(conn, token), api.Beat(seq=2 + n, packages=mine, **beat)
            )
            assert (said["hand_back"], said["rate"]) == (True, 0)
            assert quiet.row(until, pack["id"]) == before
            conn.execute(
                "select collect.hand_back('w1', %s::bigint[], %s::integer[])", ([mine[0][0]], [1])
            )
            assert _claim(quiet) is None  # 自己领不到
            again = _claim(quiet, worker="s1")
            assert again
            assert (again["id"], again["lease"]) == (pack["id"], 1)
            _hand_in(quiet, again, _now(quiet), 1000)
            quiet.admin.execute(change, (on,))
            quiet.until(quiet.all_done, 20, "写完")
            assert quiet.row("select n_ok from collect.batches where id = %s", batch)["n_ok"] == 1
    quiet.admin.execute("delete from collect.pace")  # 后面的从头学


def test_parcel_is_kept_when_todays_table_is_missing(quiet: Field) -> None:
    """今天的小表没建出来：叫采集进程留着过会儿再交，报到“不好”。只有太久以前的才说不要了。"""
    quiet.stage.start("api1")
    today = quiet.row("select (now() at time zone 'utc')::date as d")["d"]
    port = quiet.stage.api_ports[0]
    health = "select good from core.health where item = %s"
    ready = "select count(*) as n from core.health where item = %s"
    quiet.until(lambda: quiet.row(ready, f"collect_api:{port}")["n"], 15, "报到")
    assert quiet.row(health, f"collect_api:{port}")["good"]
    _, pack = _order(quiet, 460, 1)
    body = zlib.compress(json.dumps([_seen(pack["keys"][0], time.time())]).encode())
    q = {"submit_id": str(uuid.uuid4()), "package": pack["id"], "lease": 1, "lane": 0, "rest": 0}
    q |= {"kind": "product", "format": "json.zlib", "n": 1, "parser_ver": 1, "now": time.time()}

    def send(day: object) -> httpx.Response:
        return httpx.post(
            f"http://127.0.0.1:{port}/submit",
            params={**q, "day": str(day)},
            content=body,
            headers={"authorization": f"Bearer {quiet.stage.tokens['w1']}"},
            trust_env=False,
        )

    until = time.monotonic() + 15
    while True:  # 等它接得了活
        try:
            assert send(today - timedelta(days=15)).status_code == 410
            break
        except httpx.ConnectError:
            assert time.monotonic() < until
            time.sleep(0.05)
    table = f"collect.inbox_{today:%Y%m%d}"
    # 和“连接断了”在 psycopg 里是同一大类，可不是断了：也叫它留着，说的是“这一份收不进去”
    with _poison(quiet, table, "true", "raise exception '太长' using errcode = '54000'"):
        r = send(today)
        assert (r.status_code, "retry-after" in r.headers) == (503, True)
        assert "这一份现在收不进去" in r.text
    quiet.admin.execute(f"alter table collect.inbox detach partition {table}")
    try:
        r = send(today)
        assert (r.status_code, "retry-after" in r.headers) == (503, True)
        assert send(today - timedelta(days=15)).status_code == 410
        waiting = quiet.order(1, codes(465, 1), "10001")
        assert _claim(quiet) is None  # 收不进来的时候不发活，不然一遍遍重采，都存在采集机上
        quiet.until(lambda: not quiet.row(health, f"collect_api:{port}")["good"], 10, "报不好")
    finally:
        quiet.admin.execute(
            f"alter table collect.inbox attach partition {table}"
            f" for values from ('{today}') to ('{today + timedelta(days=1)}')"
        )
    assert send(today).status_code == 200
    again = _claim(quiet)
    assert again
    assert (again["batch_id"], again["lease"]) == (waiting, 1)
    _hand_in(quiet, again, _now(quiet), 1000)
    quiet.until(quiet.all_done, 20, "写完")
    quiet.until(lambda: quiet.row(health, f"collect_api:{port}")["good"], 10, "报好")
    quiet.stage.kill("api1")


def test_gate_calls_a_person_and_hears_back(quiet: Field) -> None:
    """总闸和库之间：残缺的单独数，不全停；三个上限都不越过；叫人的话存得进，人认了就消失。"""
    pace = "select state, pages_per_s::float8 as pages, opens_per_s::float8 as opens, in_flight,"
    pace += " alarm, why from collect.pace"
    limits = "update collect.lines set max_pages_per_s = 30, max_opens_per_s = 3, max_in_flight = 7"
    quiet.admin.execute(limits)
    now, told = 1e6, dict[int, Tally]()
    with connect(quiet.stage.url("collector")) as conn:
        for step in range(900):
            thin = 45 if step > 200 else 1  # 半路开始，近一半页面残缺，和快慢无关
            gate, door = api.steer(conn, "demo", now, told, (1, 0))
            n = max(1, round(gate.rate * 2))
            some = round(n * thin / 100 + 0.5 * (step % 2))
            told = {gate.epoch: Tally(sent=n, good=n - some, thin=some, seconds=2.8 * (n - some))}
            now += 2
            assert gate.state != "closed"
            assert gate.rate <= 30
            assert door.rate <= 3
            assert gate.in_flight <= 7
        conn.commit()
        seen = quiet.row(pace)
        assert "缺东西" in seen["alarm"]
        assert seen["pages"] <= 30
        assert seen["opens"] <= 3
        assert seen["in_flight"] <= 7
        with connect(quiet.stage.url("worker")) as boss:  # 人点了“看过了，照这样跑”，后台写
            boss.execute("update collect.lines set accepted_at = now()")
        api.steer(conn, "demo", now, {}, (0, 0))
        conn.commit()
    assert quiet.row(pace)["alarm"] == ""


def test_steady_speed_outlives_the_work(quiet: Field) -> None:
    """跑稳的快慢写在 collect.pace：没量出来是空，满半小时才有数，全停一次又空。

    放开期间后台每分钟抄进线路，只往大里抄。活采完以后闲几个小时，量的那个变成空，抄下的还在。
    """
    quiet.admin.execute("update collect.lines set max_pages_per_s = 30, steady_per_s = null")
    quiet.admin.execute("update collect.lines set open_until = now() + interval '11 hours'")
    quiet.admin.execute("delete from collect.pace")
    kept = "select state, steady_per_s::float8 as steady from collect.pace"
    line = "select steady_per_s::float8 as n from collect.lines where line = 'demo'"
    now, told = 1e6, dict[int, Tally]()
    with (
        connect(quiet.stage.url("collector")) as conn,
        connect(quiet.stage.url("worker"), autocommit=True) as boss,
    ):

        def report(minutes: int, passes: bool = True, idle: bool = False) -> None:
            """每 5 秒报一次数，每分钟抄一次。没活的时候照样报，只是一页都没有。"""
            nonlocal now, told
            for _ in range(minutes):
                for _ in range(12):
                    gate, _ = api.steer(conn, "demo", now, told, (0, 0))
                    n = 0 if idle else max(1, round(gate.rate * 5))
                    seen = Tally(good=n, seconds=2.8 * n) if passes else Tally(bad=n)
                    told = {gate.epoch: dataclasses.replace(seen, sent=n)}
                    now += 5
                conn.commit()
                boss.execute(SQL["keep_steady"])

        report(25)
        assert quiet.row(kept) == {"state": "up", "steady": None}  # 不到半小时，不写 0
        assert quiet.row(line)["n"] is None
        report(35)
        best = quiet.row(line)["n"]
        assert 0 < quiet.row(kept)["steady"] <= best <= 30
        report(20, idle=True)
        assert 0 < quiet.row(kept)["steady"] < best / 2  # 收回要是正好在这会儿，就是个离谱的数
        report(180, idle=True)
        assert quiet.row(kept) == {"state": "up", "steady": None}
        assert quiet.row(line)["n"] == best
        report(2, passes=False)
        assert quiet.row(kept) == {"state": "closed", "steady": None}
        assert quiet.row(line)["n"] == best


# ---- 不用库的 ----


def test_long_outage_is_nobodys_fault(tmp_path: Path) -> None:
    """断了马上又连得上，才怪手上那一份；断了很久才连上的，是数据库自己的事，数过的都不算。"""
    a = Applier("", base.Spent(tmp_path / "x"))
    a.broke["一份"] = Broke(step=1)
    a.cut = time.monotonic() - SOON + 5
    a._back()
    assert a.broke
    a.cut = time.monotonic() - SOON - 5
    a._back()
    assert not a.broke


def test_only_these_errors_mean_the_database_is_gone() -> None:
    """哪几种报错算“数据库断了”，照 apply.sql 开头那一句，两边一字不差。"""
    head = (ROOT / "docs/plan/schema/apply.sql").read_text().split("-- name: ")[0]
    starts, exact = re.findall(r"报错号是 ([\w、]+) 开头，或者是 (\w+)：", head)[0]
    assert tuple(starts.split("、")) == base.STARTS
    assert exact == base.EXACT
    gone = ("08006", "40P01", "40001", "53200", "53300", "57P01", "57P03", "55P03")
    mine = ("54000", "54001", "55006", "57014", "23514", "22003", "22P05", "42501", "XX000")
    for code in (*gone, *mine):
        e = psycopg.errors.lookup(code)("x")
        assert base.down(e) == (code in gone), code
    for bare, is_down in (
        (psycopg.OperationalError("the connection is closed"), True),
        (psycopg.InterfaceError("the connection is lost"), True),
        (psycopg.DataError("cannot contain NUL"), False),  # 也没有报错号
        (KeyError("at"), False),
    ):
        assert base.down(bare) == is_down


def test_hash_needs_all_the_pieces() -> None:
    whole = _seen("B000000001", 1.0, manufacturer="A", category_id=1, category_path="Home")
    whole |= {"bullets": ["x"], "description": "y", "specs": {"weight": "1"}}
    full = translate(whole)
    assert full["review_hash"]
    assert full["content_hash"]
    for name in ("title", "brand", "manufacturer", "category_id", "bullets", "description"):
        got = translate({**whole, name: None})
        assert (got["review_hash"], got["content_hash"]) == (None, None)
    for name in ("specs", "images", "category_path"):
        got = translate({**whole, name: None})
        assert (got["review_hash"], got["content_hash"]) == (full["review_hash"], None)


class _Desk(Api):
    """假的接口：按次序记下来了什么，照说好的回话。"""

    def __init__(self, says: dict[str, list[httpx.Response | None]]) -> None:
        self.says, self.heard = says, list[tuple[str, Any]]()

    async def post(self, path: str, **what: Any) -> httpx.Response | None:
        name, _, query = path.partition("?")
        n = int(httpx.QueryParams(query)["package"]) if query else what["json"]["packages"]
        self.heard.append((name, n))
        answers = self.says[name]
        return answers.pop(0) if len(answers) > 1 else answers[0]


def _parcels(tmp_path: Path, desk: _Desk, *packages: int) -> Worker:
    w = Worker(desk, tmp_path, speed=20, skew=0)
    for n in packages:
        meta = {"day": "2027-01-01", "lease": 1, "lane": 1, "kind": "product", "package": n}
        w.store.put({**meta, "submit_id": str(uuid.uuid4()), "n": 1}, [{"key": "x"}])
    return w


def test_worker_keeps_what_was_not_taken(tmp_path: Path) -> None:
    """接口说“这一份现在收不进去”：本地那份留着，先交后面的，过一会儿再交它。说不要了的才删。"""
    wait = httpx.Response(503, headers={"Retry-After": "10"})
    desk = _Desk({"/submit": [wait, httpx.Response(410), httpx.Response(500), httpx.Response(200)]})
    w = _parcels(tmp_path, desk, 1, 2, 3, 4)

    async def main() -> None:
        job = asyncio.create_task(w.hand_in())
        await asyncio.wait_for(w.cleared.wait(), 2)
        assert [n for _, n in desk.heard] == [1, 2, 3, 4]
        kept = [json.loads(f.read_bytes().split(b"\n")[0])["package"] for f in w.store.waiting()]
        assert kept == [1, 3]
        await asyncio.sleep(0.7)  # 10 秒，二十倍速
        assert [n for _, n in desk.heard] == [1, 2, 3, 4, 1]
        assert len(w.store.waiting()) == 1
        job.cancel()

    asyncio.run(main())


def test_worker_hands_back_after_handing_in(tmp_path: Path) -> None:
    """先把采完的交上来，再交还没开始采的。次序反了，采完的那几个会被别人再采一遍。"""
    ok = httpx.Response(200)
    desk = _Desk({"/submit": [None, ok], "/hand_back": [None, ok]})
    w = _parcels(tmp_path, desk, 1)
    w.backs = [(7, 1)]

    async def main() -> None:
        job = asyncio.create_task(w.hand_in())
        await asyncio.sleep(0.4)
        job.cancel()

    asyncio.run(main())
    assert [name for name, _ in desk.heard] == ["/submit", "/submit", "/hand_back", "/hand_back"]
    assert desk.heard[-1][1] == [(7, 1)]
    assert w.backs == []


def test_gate_comes_back_from_the_database() -> None:
    """总闸的状态存成 jsonb 再读回来，一样。判断的程序换了版本，多的少的都不出错。"""
    gate = Gate(rate=7.5, since=100.0, seen=Tally(9, 8, 1), trouble=Trouble(9.0, 0.2))
    kept = json.loads(json.dumps(api.freeze(gate), allow_nan=False))
    assert api.thaw(Gate, kept) == gate
    assert api.thaw(Door, {**api.freeze(Door(rate=1.5)), "以后才有的": 1}) == Door(rate=1.5)
    del kept["trouble"]
    assert api.thaw(Gate, kept).trouble is None


def test_parser_says_what_it_saw() -> None:
    """拿假页面对一遍：看到的和假亚马逊给的一样，没看到的写明是哪几样，不补数。"""
    kinds = set()
    for asin in codes(1, 400):
        g = amazon.goods(asin, 1, "10001")
        for thin in (False, True):
            html = amazon.page(asin, 1, "10001", 5, thin)
            seen = parser.look("product", asin, html)
            kinds.add(seen["page"])
            want = amazon.expect(asin, 1, "10001", "thin" if thin else "ok")
            if want is None:
                assert seen["page"] == g["kind"]
                continue
            facts = seen["facts"]
            assert {k: facts.get(k) for k in want} == want
            assert ("stock" in seen["missing"]) == (g["state"] == "in")
            assert ("price" in seen["missing"]) == (thin and g["state"] in ("in", "few"))
    assert kinds == {"ok", "thin", "gone", "variant"}
    assert parser.look("product", "B000000001", amazon.WALLS[0])["page"] == "blocked"
    assert parser.look("product", "B000000001", amazon.WALLS[1])["page"] == "captcha"


def test_statements_are_read_from_the_plan() -> None:
    """写入者用的语句就是 docs/plan/schema/apply.sql 里那几条，没有另抄一份。"""
    text = (ROOT / "docs/plan/schema/apply.sql").read_text()
    assert {"take", "package", "settle", "finish", "failed", "lost", "reuse", "pack"} <= SQL.keys()
    assert all(x in text for x in SQL.values())
