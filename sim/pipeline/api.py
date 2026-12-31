"""采集接口：领一包、交还没开始采的、报数和领份额、交一份。

只用 eqe_g_collect 的账号，只碰 collect 里的几张表。

自己什么都不记。总闸的状态在 collect.pace 里，谁来报数谁就锁住那一行算一次，
所以开几个都行，杀掉重起也接得上。
"""

import argparse
import hashlib
import math
import os
import random
import threading
import time
import typing
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields, is_dataclass
from datetime import date, timedelta
from typing import Annotated, Any
from uuid import UUID

import psycopg
import uvicorn
from cryptography.fernet import Fernet
from fastapi import FastAPI, Header, HTTPException, Request, Response
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from sim.collect.control import Door, Gate, Tally, hand_out
from sim.pipeline.base import CONNECT, Conn, connect, down, follow_parent

#: 15 秒没报数的，当它不在了，份额分给别人
GONE = 15.0
#: 刚起来、数据库刚连回来的这些秒里，到点的包只等它续租，不收回来：谁都没法报数，到点不等于人没了
HUSH = 30.0
#: 收件箱留 14 天，更早的小表已经整张拿掉。只有早到这一步的才不要，别的收不进去都叫它等等再交
KEPT = timedelta(days=14)
#: 这一份现在收不进去，几秒后再交。先交别的
LATER = 60
#: 每 30 秒报一次“我还活着”
ALIVE = 30.0
#: 人点的和例行的，七比三
CLICKED_FIRST = 0.7


# ---- 总闸的状态怎么存 ----


def freeze(thing: Any) -> Any:
    """存成 jsonb。jsonb 里没有“无穷大”，写成字。"""
    if is_dataclass(thing) and not isinstance(thing, type):
        thing = asdict(thing)
    if isinstance(thing, dict):
        return {k: freeze(v) for k, v in thing.items()}
    if isinstance(thing, float) and math.isinf(thing):
        return "inf" if thing > 0 else "-inf"
    return thing


def thaw[T](kind: type[T], kept: dict[str, Any]) -> T:
    """读回来。判断的程序升级以后多出来的用缺省值，不要了的扔掉，不因为这个起不来。"""
    hints = typing.get_type_hints(kind)
    out: dict[str, Any] = {}
    for f in fields(typing.cast(Any, kind)):
        if f.name not in kept:
            continue
        v = kept[f.name]
        parts = (hints[f.name], *typing.get_args(hints[f.name]))
        inner = next((t for t in parts if isinstance(t, type) and is_dataclass(t)), None)
        if isinstance(v, dict) and inner:
            v = thaw(inner, v)
        out[f.name] = float(v) if v in ("inf", "-inf") else v
    return kind(**out)


# ---- 账号、连接 ----

pool: ConnectionPool[Conn]
speed = 1.0
lease_seconds = 120.0
hush_until = 0.0
busy_inbox = 2000
line_key: Fernet

app = FastAPI()


type Token = Annotated[str, Header(alias="authorization")]


@contextmanager
def tx() -> Iterator[Conn]:
    """一次请求一个事务，提交完了才回话。

    不用框架的 yield 依赖开事务：那种写法是先回话、后提交，
    回了“收到”却没存进去，采集进程已经把本地那份删了。
    """
    try:
        with pool.connection(timeout=2) as conn:
            yield conn
    except (psycopg.OperationalError, PoolTimeout) as e:
        hush()
        raise HTTPException(503, "数据库这会儿连不上，过一会儿再来") from e


def hush() -> None:
    """从现在起，先不收到点的包。"""
    global hush_until
    hush_until = time.monotonic() + HUSH / speed


def who(conn: Conn, authorization: str) -> dict[str, Any]:
    """口令只认哈希。关掉的进程什么都领不到，但交结果不拦。"""
    token = authorization.removeprefix("Bearer ").encode()
    row = conn.execute(
        "select w.worker, w.line, w.is_on and l.is_on is not false as is_on, l.proxy_sealed"
        " from collect.workers w left join collect.lines l on l.line = w.line"
        " where w.token_hash = %s",
        (hashlib.sha256(token).digest(),),
    ).fetchone()
    if row is None:
        raise HTTPException(401, "不认得这个口令")
    return row


# ---- 领一包 ----


class Ask(BaseModel):
    urgent_only: bool = False  # 手上够了，只要审单的
    fresh: bool = False  # 刚起来，手上一包都没有


def lanes(conn: Conn, urgent_only: bool) -> list[int]:
    if urgent_only:
        return [0]
    row = conn.execute(
        "select extract(hour from now() at time zone 'utc') * 60"
        " + extract(minute from now() at time zone 'utc') as minute,"
        " (select count(*) from"
        " (select from collect.inbox where state = 'new' limit %s) x) as waits",
        (busy_inbox,),
    ).fetchone()
    assert row
    if row["waits"] >= busy_inbox:  # 写入者跟不上，例行的先不发
        return [0, 1]
    clicked = random.random() < CLICKED_FIRST
    if row["minute"] >= 15 * 60 + 30:  # 下午三点半还没采完，对调。真的要用所在地的钟
        clicked = not clicked
    return [0, 1, 2] if clicked else [0, 2, 1]


@app.post("/claim")
def claim(ask: Ask, token: Token) -> dict[str, Any] | None:
    with tx() as conn:
        return give(conn, who(conn, token), ask)


def give(conn: Conn, me: dict[str, Any], ask: Ask) -> dict[str, Any] | None:
    if ask.fresh:  # 上一回领走、没做完的，不等租约到点，先放手。它本地存着没交的，这之前都交过了
        conn.execute("select collect.let_go(%s)", (me["worker"],))
    got = conn.execute(
        "select c.*, u.needs, u.max_requests, (now() at time zone 'utc')::date as day"
        " from collect.claim(%s, %s::smallint[], %s * interval '1 second', %s) c"
        " join collect.purposes u using (purpose)",
        (
            me["worker"],
            lanes(conn, ask.urgent_only),
            lease_seconds / speed,
            time.monotonic() >= hush_until,
        ),
    ).fetchone()
    if got is None:
        return None
    keep = ("id", "lease", "lane", "kind", "purpose", "site", "scope", "keys", "args", "tries")
    return {k: got[k] for k in (*keep, "needs", "max_requests", "day")}


class Back(BaseModel):
    packages: list[tuple[int, int]]  # 哪几包，各是第几次发的


@app.post("/hand_back")
def hand_back(b: Back, token: Token) -> None:
    """不让采了，还没开始的交还。先把采完的交上来再调它。不算没有回音，别人马上能领。"""
    with tx() as conn:
        conn.execute(
            "select collect.hand_back(%s, %s::bigint[], %s::integer[])",
            (who(conn, token)["worker"], *_two_lists(b.packages)),
        )


def _two_lists(packages: list[tuple[int, int]]) -> tuple[list[int], list[int]]:
    return [p[0] for p in packages], [p[1] for p in packages]


# ---- 报数、领份额 ----


class Beat(BaseModel):
    seq: int  # 第几次报。同一次报两遍，数只算一遍
    want: float  # 最多做得了每秒几个
    told: dict[int, dict[str, float]]  # 第几轮，那一轮的数
    tried: int  # 新开了几条连接
    refused: int  # 其中代理拒绝了几条
    packages: list[tuple[int, int]]  # 手上有哪几包，各是第几次发的
    now: float  # 它那边几点
    totals: dict[str, int] = {}
    parser_ver: int = 1


@app.post("/beat")
def beat(b: Beat, token: Token) -> dict[str, Any]:
    with tx() as conn:
        return answer(conn, who(conn, token), b)


def answer(conn: Conn, me: dict[str, Any], b: Beat) -> dict[str, Any]:
    row = conn.execute(
        "with old as (select tally->>'seq' as seq from collect.workers where worker = %(w)s)"
        " update collect.workers set last_seen_at = clock_timestamp(), parser_ver = %(ver)s,"
        " version = 'sim', tally = %(tally)s,"
        " fast_by = to_timestamp(%(now)s) - clock_timestamp() where worker = %(w)s"
        " returning (select seq from old) as seq, extract(epoch from clock_timestamp()) as now",
        {
            "w": me["worker"],
            "ver": b.parser_ver,
            "now": b.now,
            "tally": Jsonb({"seq": str(b.seq), "want": b.want, **b.totals}),
        },
    ).fetchone()
    assert row
    now = float(row["now"])
    # 先看让不让采，再续租。被关掉的不续，不然一占就是一小时，别的线路接不过去
    out = {"now": now, "proxy": None, "rate": 0.0, "opens": 0.0, "in_flight": 0, "epoch": 0}
    out |= {"hand_back": True}
    if me["line"] is None or not me["is_on"]:
        return out  # 没有线路、被关掉的，一个请求都不许发，没开始采的交还
    told = {} if row["seq"] == str(b.seq) else {k: Tally(**v) for k, v in b.told.items()}  # type: ignore[arg-type]
    gate, door = steer(conn, me["line"], now, told, (b.tried, b.refused))
    shut = gate.state == "closed"  # 整条线路全停，也一样交还
    if b.packages and not shut:  # 还在做的往后延，所以租约可以很短：人没了，很快就轮到别人
        conn.execute(
            "select collect.renew(%s, %s::bigint[], %s::integer[], %s * interval '1 second')",
            (me["worker"], *_two_lists(b.packages), lease_seconds / speed),
        )
    alive = conn.execute(
        "select worker, (tally->>'want')::float8 as want from collect.workers"
        " where line = %s and is_on and last_seen_at > now() - %s * interval '1 second'",
        (me["line"], GONE / speed),
    ).fetchall()
    wants = {r["worker"]: r["want"] / speed for r in alive}
    rate, opens, in_flight = hand_out(gate, door, wants)[me["worker"]]
    return out | {
        "proxy": line_key.decrypt(bytes(me["proxy_sealed"])).decode(),
        "rate": rate * speed,
        "opens": opens * speed if gate.rate else 0.0,  # 全停的时候，新连接也不开
        "in_flight": in_flight,
        "epoch": gate.epoch,
        "hand_back": shut,
    }


def steer(
    conn: Conn, line: str, now: float, told: dict[int, Tally], opened: tuple[int, int]
) -> tuple[Gate, Door]:
    """锁住这条线路的总闸，把刚报来的数加进去，该不该变快变慢算一次。

    算的都是模拟里的秒：真的一秒当 speed 秒过。存进表里给人看的是真的每秒几个。
    """
    at = now * speed
    row = conn.execute(
        "select p.memory, l.max_pages_per_s, l.max_opens_per_s, l.max_in_flight,"
        " extract(epoch from l.accepted_at)::float8 as accepted"
        " from collect.lines l join collect.pace p using (line) where l.line = %s for update of p",
        (line,),
    ).fetchone()
    if row is None:  # 这条线路头一次用。两个进程同时来，后一个撞上了什么都不做，再锁一次
        fresh = {"gate": freeze(Gate(since=at)), "door": freeze(Door(_at=at))}
        conn.execute(
            "insert into collect.pace (line, pages_per_s, opens_per_s, in_flight, why, memory)"
            " values (%s, 0, 0, 0, '刚装上', %s) on conflict do nothing",
            (line, Jsonb(fresh)),
        )
        return steer(conn, line, now, told, opened)
    gate, door = thaw(Gate, row["memory"]["gate"]), thaw(Door, row["memory"]["door"])
    # 人改了上限，下一次报数就生效
    gate.most = float(row["max_pages_per_s"]) / speed
    door.most = float(row["max_opens_per_s"]) / speed
    gate.most_in_flight = row["max_in_flight"]
    # 人点过“看过了，照这样跑”，比上次认的新，就认一次
    accepted = row["memory"].get("accepted")
    if row["accepted"] and row["accepted"] > (accepted or 0):
        gate.accept()
        accepted = row["accepted"]
    for epoch, t in told.items():
        gate.report(epoch, t)
    door.report(at, *opened)
    seen = Tally()  # 凭哪些数定的：这一轮已经看过的，加上刚报来的
    seen.add(gate.seen)
    seen.add(gate.fresh)
    turned = gate.decide(at)
    new = {
        "line": line,
        "state": gate.state,
        "round": gate.epoch,
        "pages": min(9999, gate.rate * speed),
        "opens": min(9999, door.rate * speed),
        "flight": gate.in_flight,
        "why": gate.why,  # 快慢没变，为什么也可能变了，所以每次都存
        "alarm": gate.alarm,
        "until": gate.closed_until / speed if gate.state == "closed" else None,
        # 还没量出来、太小存成 0 的，都是空
        "steady": round(min(9999, (gate.steady or 0) * speed), 2) or None,
        "memory": Jsonb({"gate": freeze(gate), "door": freeze(door), "accepted": accepted}),
        "seen": Jsonb(freeze(seen)),
        "turned": turned,
    }
    conn.execute(
        "update collect.pace set state = %(state)s, round = %(round)s, pages_per_s = %(pages)s,"
        " opens_per_s = %(opens)s, in_flight = %(flight)s, why = %(why)s, alarm = %(alarm)s,"
        " memory = %(memory)s, closed_until = to_timestamp(%(until)s),"
        " steady_per_s = %(steady)s,"
        " decided_at = case when %(turned)s then now() else decided_at end where line = %(line)s",
        new,
    )
    if turned:
        conn.execute(
            "insert into collect.pace_log (line, state, round, pages_per_s, opens_per_s, in_flight,"
            " why, tally) values (%(line)s, %(state)s, %(round)s, %(pages)s, %(opens)s,"
            " %(flight)s, %(why)s, %(seen)s)",
            new,
        )
    return gate, door


# ---- 交一份 ----


@app.post("/submit")
async def submit(
    request: Request,
    day: date,
    submit_id: UUID,
    package: int,
    lease: int,
    lane: int,
    kind: str,
    format: str,
    n: int,
    parser_ver: int,
    rest: int,
    now: float,
    token: Token,
) -> Response:
    """原样存下，马上回“收到”。交几遍都只存一份。"""
    body = await request.body()
    what = (kind, format, n, parser_ver)

    def keep() -> None:
        with tx() as conn:
            me = who(conn, token)
            try:
                with conn.transaction():
                    conn.execute(
                        "insert into collect.inbox (day, submit_id, package_id, lease, worker,"
                        " lane, kind, format, n, parser_ver, body, fast_by)"
                        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                        " to_timestamp(%s) - clock_timestamp())"
                        " on conflict (day, submit_id) do nothing",
                        (*(day, submit_id, package, lease, me["worker"], lane), *what, body, now),
                    )
            except psycopg.Error as e:
                if down(e):
                    raise  # 见 tx
                refuse(conn, day, e)

    await run_in_threadpool(keep)
    return Response(status_code=200)


def refuse(conn: Conn, day: date, e: psycopg.Error) -> typing.NoReturn:
    """收不进去的：太久以前的说不要了；别的一律叫它留着，过一会儿再交。

    不能看见“没有那一天的小表”就说不要了：今天的小表没建出来，报的也是这个错，
    那样会让采集进程把今天刚采的删掉。
    """
    row = conn.execute("select (now() at time zone 'utc')::date as today").fetchone()
    assert row
    if day <= row["today"] - KEPT:
        raise HTTPException(410, "太久以前的，不要了") from e
    print(f"{day} 的一份收不进去：{str(e).splitlines()[0]}", flush=True)
    wait = {"Retry-After": str(LATER)}
    raise HTTPException(503, "这一份现在收不进去，留着，过一会儿再交", wait) from e


# ---- 报到 ----


def fit(conn: Conn) -> tuple[bool, str]:
    """收件箱今天的小表在不在。不在就什么都收不进来，要人来看。"""
    row = conn.execute(
        "select exists (select from pg_inherits where inhparent = 'collect.inbox'::regclass"
        " and inhrelid = to_regclass('collect.inbox_' ||"
        " to_char(now() at time zone 'utc', 'YYYYMMDD'))) as ready"
    ).fetchone()
    if row and row["ready"]:
        return True, "收得进来"
    return False, "收件箱今天的小表没建出来，交上来的收不进去，都留在采集机上"


def report(conn: Conn, port: int) -> None:
    conn.execute(
        "select core.report_health(%s, %s, %s, 'sim')", (f"collect_api:{port}", *fit(conn))
    )


def keep_reporting(port: int) -> None:
    while True:
        time.sleep(ALIVE / speed)
        try:
            with pool.connection(timeout=2) as conn:
                report(conn, port)
        except (psycopg.Error, PoolTimeout) as e:
            print(f"没报成到：{e}", flush=True)


def main() -> None:
    global pool, speed, lease_seconds, busy_inbox, line_key
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--speed", type=float, default=1)
    p.add_argument("--lease", type=float, default=120)
    p.add_argument("--busy-inbox", type=int, default=2000)
    a = p.parse_args()
    follow_parent()
    speed, lease_seconds, busy_inbox = a.speed, a.lease, a.busy_inbox
    hush()
    line_key = Fernet(os.environ["EQE_LINE_KEY"])
    url = os.environ["EQE_DATABASE_URL"]
    with connect(url) as conn:  # 起来先查自己的账号对不对
        row = conn.execute(
            "select has_schema_privilege('catalog', 'usage') as sees,"
            " rolsuper as boss from pg_roles where rolname = current_user"
        ).fetchone()
        if row is None or row["sees"] or row["boss"]:
            raise SystemExit("采集接口只能用采集的账号，这个账号权限太大，不启动")
        report(conn, a.port)  # 小表不在也照样起来：领活、报数用不着它
    pool = ConnectionPool(
        url,
        min_size=2,
        max_size=8,
        kwargs={**CONNECT, "row_factory": dict_row},
        check=ConnectionPool.check_connection,
        reconnect_timeout=5,
        open=True,
    )
    threading.Thread(target=keep_reporting, args=(a.port,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
