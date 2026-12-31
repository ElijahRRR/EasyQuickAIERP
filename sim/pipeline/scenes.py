"""一个场面一个函数。跑完返回核对的几条；要紧的数字当场打印出来。"""

import json
import statistics
import time
from argparse import Namespace
from collections.abc import Sequence
from typing import Any

from sim.pipeline.amazon import DEADLY, POISON
from sim.pipeline.ask import resume
from sim.pipeline.check import HOME, Found
from sim.pipeline.field import ZIPS, Field, codes
from sim.pipeline.own_pg import OwnPostgres


def part(times: Sequence[float], at: float) -> float:
    """排好序以后，第几成那一个。"""
    every = sorted(times)
    return every[min(len(every) - 1, int(len(every) * at))] if every else float("nan")


def ms(times: Sequence[float]) -> str:
    return (
        f"{len(times)} 次，一半在 {part(times, 0.5) * 1000:.0f} 毫秒内，"
        f"95% 在 {part(times, 0.95) * 1000:.0f} 毫秒内，最慢 {max(times, default=0) * 1000:.0f}"
    )


# ---- 甲、乙、丙、丁：随机杀，数要对 ----


def full(f: Field, a: Namespace) -> list[Found]:
    """几个团队各要一批，有重叠；不停来订单；世界一版一版地变；随机杀程序。"""
    teams, each = range(1, a.teams + 1), a.asins // a.teams
    found: list[Found] = []
    for t in teams:  # 相邻两个团队有两成是同样的商品。每队混进一个会写坏的
        wanted = [*codes(1 + int((t - 1) * each * 0.8), each), f"{POISON}{t:05d}"]
        f.ask(t, "upload", wanted, library=True)
    f.ask(1, "daily", codes(a.asins * 2, each // 2))
    workers = [n for n in f.stage.programs if n[0] == "w"]
    victims = [*workers[:-1], "applier", *(n for n in f.stage.programs if n[:3] == "api")]
    began, at = time.monotonic(), dict.fromkeys(("say", "order", "world", "kill"), 0.0)
    round_ = 0
    while (now := time.monotonic()) < began + a.seconds:
        if now - at["order"] > 1:
            at["order"] = now
            wanted = [f.rng.choice(codes(1, a.asins)) for _ in range(f.rng.randint(1, 4))]
            f.order(f.rng.choice(teams), wanted, f.rng.choice((*ZIPS, HOME)))
        if now - at["world"] > a.seconds / 5:
            at["world"] = now
            f.new_world()
            round_ += 1
            f.ask(1 + round_ % a.teams, "recollect", codes(1, each))
        if a.kill and now - at["kill"] > 1.5:
            at["kill"] = now
            f.kill_some(victims)
        if a.kill and workers and now > began + a.seconds / 2:
            f.stage.kill(workers.pop())  # 这一个再也不回来，手上的包只能等租约到点
            f.kills += 1
            workers.clear()
        if now - at["say"] > 3:
            at["say"] = now
            f.say(f"  杀过 {f.kills} 次" if a.kill else "")
        time.sleep(0.1)
    f.stage.start(*victims)
    if a.kill:
        found.append(cut_off(f))
    print("不再排新的，不再杀，等它收尾", flush=True)
    broken = f.row("select count(*) as n from jobs.procrastinate_jobs where status = 'failed'")["n"]
    seen = f.row("select count(*) as n from sim.flaky_seen")["n"]
    say = f"坏的那个欠着 {broken} 个，做成 {seen} 个；同时商品库抄好了价"
    found.append(Found("一个听众坏着，别的照常", broken > 0 and seen == 0, say))
    f.fix_flaky()
    f.until(f.all_done, a.seconds + 300, "做完", loud=5)
    before = f.picture()
    n = f.hand_in_again()
    f.until(f.all_done, 30, "写完晚到的")
    say = f"旧的晚到 {n['late']} 个，交两遍 {n['twice']} 个"
    found.append(Found("晚到的、交两遍的，现状和计数一个字没变", f.picture() == before, say))
    r = f.row(
        "select count(*) as n, count(*) filter (where reason = 'parse_error') as told"
        " from collect.batch_log where key ^@ %s",
        POISON,
    )
    say = f"写不进去的 {r['n']} 个都记成读不出来，同一份里别的照写"
    found.append(Found("一份里坏了一个", r["n"] == r["told"] == a.teams, say))
    print(f"\n一共 {time.monotonic() - f.began:.0f} 秒，杀过 {f.kills} 次")
    return f.audit() + found


def cut_off(f: Field) -> Found:
    """两个接口全停，采集进程 15 秒（模拟里的秒）后要自己停手。"""
    speed = f.stage.plan.speed
    apis = [n for n in f.stage.programs if n[:3] == "api"]
    f.stage.kill(*apis)
    f.kills += len(apis)
    time.sleep(20 / speed + 0.7)  # 已经发出去的让它回来
    before = sum(v for k, v in f.stage.amazon("/_count").items() if k != "at")
    time.sleep(1)
    after = sum(v for k, v in f.stage.amazon("/_count").items() if k != "at")
    f.stage.start(*apis)
    return Found("联系不上接口，自己停手", after == before, f"停手以后又发了 {after - before} 个")


# ---- 公平、审单插队 ----


def fair(f: Field, a: Namespace) -> list[Found]:
    """甲先排一大批，乙后排 20 个，丙不停来订单。"""
    speed = f.stage.plan.speed
    f.until(lambda: f.row("select count(*) as n from collect.pace")["n"], 20, "报数")
    big = f.ask(1, "upload", codes(1, a.asins))
    time.sleep(2)
    small = f.ask(2, "upload", codes(500_001, 20))
    # 看采完九成五用了多久。剩下的是被拦过、在等几分钟后再来的
    state = "select n_ok + n_partial + n_gone + n_failed >= 0.95 * n_total and n_total > 0 as most,"
    state += " extract(epoch from clock_timestamp() - created_at)::float8 as took"
    state += " from collect.batches where id = %s"
    last = said = 0.0
    long = short = 0.0
    while not long:
        if not short and f.row(state, small)["most"]:
            short = f.row(state, small)["took"]
        if f.row(state, big)["most"]:
            long = f.row(state, big)["took"]
        now = time.monotonic()
        if now - last > 0.5:
            last = now
            f.order(3, codes(f.rng.randint(1, 10**6), f.rng.randint(1, 3)), f.rng.choice(ZIPS))
        if now - said > 3:
            said = now
            f.say()
        time.sleep(0.05)
    f.until(f.all_done, 200, "做完")
    waits = f.waits()
    whole = f.admin.execute(
        "select extract(epoch from finished_at - created_at)::float8 as s from collect.batches"
        " where purpose = 'order_check' and finished_at is not null"
    ).fetchall()
    usual = statistics.median(r["s"] for r in whole)
    print(f"审单从排上到采完，一半在 {usual * speed:.0f} 秒内（模拟里的秒，页面一个 2.8 秒）")
    print(f"最后一个字节收到，到机审能用：{ms(waits)}")
    say = f"先排的 {a.asins} 个用了 {long * speed:.0f} 秒，晚到的 20 个用了 {short * speed:.0f} 秒"
    return [
        # 20 个装成一包，归一个采集进程，照它那一份快慢一个一个发，所以最少也要十几秒
        Found("后来的 20 个不用等前面的", 0 < short < long / 2, say + "（模拟里的秒）"),
        Found("审单的 95% 在 1 秒内能用", part(waits, 0.95) < 1, ms(waits)),
        *f.audit(flaky=False)[:5],
    ]


# ---- 写入者停一分钟 ----


def pause(f: Field, a: Namespace) -> list[Found]:
    f.ask(1, "upload", codes(1, a.asins), library=True)
    done = "select count(*) as docs, coalesce(sum(n), 0)::int as n from collect.inbox"
    f.until(lambda: f.row(done)["n"] > 500, 60, "采起来")
    f.stage.kill("applier")
    before, began = f.row(done), time.monotonic()
    while time.monotonic() - began < a.stop:
        time.sleep(1)
        if int(time.monotonic() - began) % 5 == 0:
            f.say("  写入者停着")
    after = f.row(done)
    during = after["n"] - before["n"]
    asked = f.stage.amazon("/_count")
    left = f.row(done + " where state = 'new'")
    f.stage.start("applier")
    took = f.until(
        lambda: f.row("select count(*) as n from collect.inbox where state = 'new'")["n"] <= 1,
        300,
        "追平",
        loud=3,
    )
    f.until(f.all_done, 300, "做完", loud=5)
    took_n = f.row("select coalesce(sum(n), 0)::int as n from collect.inbox")["n"]
    say = (
        f"停了 {a.stop:.0f} 秒，照样收下 {during} 个；起来时积着 {left['docs']} 份 {left['n']} 个，"
    )
    say += f"{took:.1f} 秒追平（那时还在接着采）"
    again = took_n / max(1, f.row("select sum(n_total)::int as n from collect.batches")["n"])
    print(f"交上来 {took_n} 个，是要采的 {again:.2f} 倍；亚马逊那边 {asked}")
    return [
        Found("写入者停着，采集照跑", during > 0, say),
        Found(
            "没有因为写入者停着，把交过的再采一遍", again < 1.05, f"交上来是要采的 {again:.2f} 倍"
        ),
        *f.audit(flaky=False),
    ]


# ---- 数据库突然重启 ----


def restart(f: Field, a: Namespace) -> list[Found]:
    """做到一半，数据库立刻停、再起来，两回。提交过的一条不丢，没提交的重来，数一个不多一个不少。"""
    server: OwnPostgres = a.server
    f.revive = True
    f.ask(1, "upload", codes(1, a.asins // 2), library=True)
    f.ask(2, "upload", codes(a.asins // 4, a.asins // 2), library=True)
    for n in (1, 2):
        f.until(lambda n=n: f.progress()["got"] > a.asins * n / 4, 120, "做到一半", loud=3)  # type: ignore[misc]
        f.new_world()
        began = time.monotonic()
        server.crash()
        f.admin = f.stage.admin()
        print(f"第 {n} 次重启，{time.monotonic() - began:.1f} 秒后又连得上", flush=True)
        one = f.progress()["got"]
        f.until(lambda one=one: f.progress()["got"] > one, 60, "接着做")  # type: ignore[misc]
        print(f"  {time.monotonic() - began:.1f} 秒后又有新的写进来", flush=True)
        f.order(1, codes(n * 10, 3), ZIPS[n])
    f.fix_flaky()
    f.until(f.all_done, 300, "做完", loud=5)
    print("数据库断开时自己退出、被拉起来的：", f.revived or "没有")
    return f.audit()


# ---- 一个编号，谁打开谁死 ----


def deadly(f: Field, a: Namespace) -> list[Found]:
    """一包一百个里混进一个，页面一打开采集进程就死。最后只丢它一个，别的都写得进去。

    看门的 2 秒后把死了的拉起来。旁边照常有别的团队的一批，和不停来的订单。
    """
    speed = f.stage.plan.speed
    f.fix_flaky()  # 这里不试坏听众
    killer = f"{DEADLY}00001"
    wanted = [killer, *codes(1, 99)]
    bad = f.ask(1, "daily", wanted)
    good = f.ask(2, "upload", codes(5_000, a.asins), library=True)
    batch = "select state, n_total, n_ok, n_partial, n_gone, n_failed from collect.batches"
    batch += " where id = %s"
    deaths: list[tuple[float, str]] = []
    down: dict[str, float] = {}
    said = ordered = began = time.monotonic()
    while (busy := f.row(batch, bad)["state"] != "done") or not f.all_done():
        now = time.monotonic()
        if now - began > 240:
            raise TimeoutError(f"四分钟还没做完：{f.progress()}")
        for name in f.stage.dead():
            if name not in down:
                down[name] = now
                deaths.append((now, name))
            elif now - down[name] > 2 / speed:
                f.stage.start(name)
                del down[name]
        if busy and now - ordered > 1:
            ordered = now
            f.order(2, codes(f.rng.randint(8_000, 9_000), 1), f.rng.choice(ZIPS))
        if now - said > 3:
            said = now
            f.say(f"  死过 {len(deaths)} 次")
        time.sleep(0.02)
    r, other = f.row(batch, bad), f.row(batch, good)
    took = f.row("select max(finished_at) - min(created_at) as t from collect.batches")["t"]
    # 同一个进程，一分钟里最多死几次。看门的“一分钟崩几次就停下”要比它宽
    most = max(
        sum(n == name and 0 <= at - since < 60 / speed for at, n in deaths)
        for since, name in deaths
    )
    lost = f.admin.execute("select key from collect.batch_log where reason = 'lost'").fetchall()
    wrote = f.row(
        "select count(*) as n from catalog.pub_products p where p.code = any(%s)"
        " and exists (select from catalog.offers o where o.product_id = p.id)",
        wanted,
    )["n"]
    say = f"采集进程死了 {len(deaths)} 次，同一个一分钟里最多 {most} 次，"
    say += f"用了 {took.total_seconds() * speed:.0f} 秒（都是模拟里的钟）"
    return [
        Found("只丢了那一个", [x["key"] for x in lost] == [killer], f"丢了 {len(lost)} 个，{say}"),
        Found("同一包别的 99 个都写进去了", wrote == 99, f"写进去 {wrote} 个；这一批 {r}"),
        Found("别的团队的那一批照样做完", other["state"] == "done", str(other)),
        *f.audit(flaky=False),
    ]


# ---- 名单排到一半停下 ----


def halfway(f: Field, a: Namespace) -> list[Found]:
    """名单排到一半：后台被杀，人点了停。起来以后点接着采，名单上每一个都要有结果。"""
    part = "select state, filled_rows, list_rows, n_total, filled_at from collect.batches"
    part += " where id = %s"
    batch = f.ask(1, "upload", codes(1, a.asins), library=True)
    while f.row(part, batch)["filled_rows"] < a.asins / 3:
        time.sleep(0.002)
    f.stage.kill("listeners")
    with f.as_team("web", 1) as conn:
        conn.execute("update collect.batches set state = 'stopped' where id = %s", (batch,))
    at = f.row(part, batch)
    f.until(
        lambda: (
            f.row("select count(*) as n from collect.packages where state = 'leased'")["n"]
            == f.row("select count(*) as n from collect.inbox where state = 'new'")["n"]
            == 0
        ),
        60,
        "手上的做完",
    )
    idle = f.row(part, batch)
    f.stage.start("listeners")
    with f.as_team("web", 1) as conn:
        back = resume(conn, 1, batch)
    f.fix_flaky()
    f.until(f.all_done, 200, "做完", loud=5)
    end = f.row(part, batch)
    say = f"停的时候排到 {at['filled_rows']} 行，一共 {at['list_rows']} 行；"
    return [
        Found(
            "停在一半",
            0 < at["filled_rows"] < a.asins and idle["state"] == "stopped" and back == "filling",
            f"{say}停着的时候 {idle['state']}，点了接着采是 {back}",
        ),
        Found(
            "名单上每一个都有结果",
            end["state"] == "done" and end["n_total"] == end["filled_rows"] == a.asins,
            f"排到 {end['filled_rows']} 行，有结果的 {end['n_total']} 个",
        ),
        *f.audit(),
    ]


# ---- 突然变严 ----


def tight(f: Field, a: Namespace) -> list[Found]:
    """上限掉到四分之一，过一阵恢复。时间都是模拟里的分钟。"""
    speed, capacity = f.stage.plan.speed, f.stage.plan.capacity
    f.ask(1, "daily", codes(1, a.asins))
    minute = 60 / speed
    marks: list[tuple[str, dict[str, Any]]] = []

    def live(name: str, minutes: float, room: float) -> None:
        f.stage.amazon(f"/_set?capacity={room}")
        until = time.monotonic() + minutes * minute
        half = time.monotonic() + minutes * minute / 2
        marked = False
        while time.monotonic() < until:
            if not marked and time.monotonic() > half:
                marked = True
                marks.append((name, f.stage.amazon("/_count")))
            f.say(f"  {name}")
            time.sleep(min(3.0, minute))
        marks.append((name, f.stage.amazon("/_count")))

    live("平时", a.before, capacity)
    live("变严", a.during, capacity / 4)
    live("恢复", a.after, capacity)
    rate: dict[str, float] = {}
    bad: dict[str, float] = {}
    names = ("ok", "gone", "variant", "thin", "hard", "timeout")
    for name in ("平时", "变严", "恢复"):  # 每一段只看后一半，前一半是在适应
        one, two = (c for n, c in marks if n == name)
        got = {k: two.get(k, 0) - one.get(k, 0) for k in (*names, "setup")}
        pages = sum(got[k] for k in names)
        rate[name] = sum(got.values()) / (two["at"] - one["at"]) / speed
        bad[name] = (got["hard"] + got["thin"] + got["timeout"]) / max(1, pages)
    for name, r in rate.items():
        print(f"{name}：每秒 {r:.1f} 个请求，坏的 {bad[name]:.0%}")
    logs = f.admin.execute(
        "select at, state, pages_per_s::float8 as p, why from collect.pace_log order by at"
    ).fetchall()
    for x in logs[-60:]:
        at = (x["at"] - logs[0]["at"]).total_seconds() * speed
        print(f"  {at:5.0f} 秒  {x['p'] / speed:5.1f}  {x['why']}")
    return [
        Found(
            "变严以后降下来",
            rate["变严"] < capacity / 4 * 1.3,
            f"上限 {capacity / 4:.0f}，跑到 {rate['变严']:.1f}",
        ),
        Found(
            "恢复以后回得来",
            rate["恢复"] > 1.5 * rate["变严"],
            f"{rate['恢复']:.1f}，平时 {rate['平时']:.1f}",
        ),
    ]


# ---- 一边采一边翻网页 ----


def browse(f: Field, a: Namespace) -> list[Found]:
    """先摆上旧商品和旧订单，再一边采一边翻。"""
    began = time.monotonic()
    f.stage.furnish(a.products, a.orders)
    print(f"摆了 {a.products} 个旧商品、{a.orders} 张旧订单，{time.monotonic() - began:.0f} 秒")

    def crowd(name: str, seconds: float) -> dict[str, list[float]]:
        out = f.stage.folder / f"{name}.json"
        f.stage.add(
            name,
            *("web", "--people", a.people, "--teams", f.stage.plan.teams),
            *("--seconds", seconds, "--out", out),
            EQE_DATABASE_URL=f.stage.url("web"),
        )
        f.stage.programs[name].stays = False
        f.stage.start(name)
        f.until(out.exists, seconds + 30, "翻完", loud=5)
        time.sleep(0.3)
        got = json.loads(out.read_text())
        if got["errors"]:
            print("网页报错：", got["errors"][:3])
        times: dict[str, list[float]] = got["times"]
        return times

    quiet = crowd("quiet", 10)
    for t in range(1, f.stage.plan.teams + 1):
        f.ask(t, "upload", codes(t * 100_000, a.asins // f.stage.plan.teams), library=True)
    f.until(lambda: f.progress()["got"] > 200, 60, "采起来")
    one, at = f.progress()["got"], time.monotonic()
    busy = crowd("busy", a.seconds)
    speed = (f.progress()["got"] - one) / (time.monotonic() - at) * 60
    every = [x for v in busy.values() for x in v]
    for name in busy:
        print(f"{name}：没采时 {ms(quiet.get(name, []))}；一边采 {ms(busy[name])}")
    say = f"每分钟写 {speed:.0f} 个，{a.people} 个人，{ms(every)}"
    return [Found("列表 95% 在 0.5 秒内", part(every, 0.95) < 0.5, say)]


# ---- 最快多少 ----


def most(f: Field, a: Namespace) -> list[Found]:
    """亚马逊放开。先看整条线，再停掉采集，只看写入者。"""
    for t in range(1, f.stage.plan.teams + 1):
        f.ask(t, "daily", codes(t * 1_000_000, a.asins))
    f.until(lambda: f.progress()["got"] > 500, 60, "采起来")
    time.sleep(3)
    inbox = "select count(*) as docs, coalesce(sum(n), 0)::int as n from collect.inbox"
    inbox += " where state = 'done'"
    one, spent, at = f.row(inbox), f.stage.spent(), time.monotonic()
    use = cpu(f)
    while time.monotonic() - at < a.seconds:
        time.sleep(3)
        f.say()
    two, end = f.row(inbox), f.stage.spent()
    took = time.monotonic() - at
    whole = (two["n"] - one["n"]) / took * 60
    print(f"整条线：每分钟写进 {whole:.0f} 个，一份平均 {two['n'] / max(1, two['docs']):.0f} 个")
    print(
        "各程序用了几个核：", {k: round((v - use.get(k, 0)) / took, 2) for k, v in cpu(f).items()}
    )
    segments(spent, end, took, two["n"] - one["n"])
    # 只看写入者：先停下它，攒一堆，再把采集全停了
    f.stage.kill("applier")
    time.sleep(a.seconds / 2)
    f.stage.kill(*(n for n in f.stage.programs if n[0] == "w"))
    waiting = f.row(inbox.replace("'done'", "'new'"))
    f.stage.start("applier")
    empty = "select count(*) as n from collect.inbox where state = 'new'"
    began = time.monotonic()
    f.until(lambda: f.row(empty)["n"] < waiting["docs"], 20, "写起来")
    start = f.row(empty)["n"]
    at = time.monotonic()
    f.until(lambda: f.row(empty)["n"] == 0, 300, "写完")
    took = time.monotonic() - at
    alone = waiting["n"] * start / waiting["docs"] / took * 60
    print(
        f"只有写入者：积着 {waiting['docs']} 份 {waiting['n']} 个，{took:.1f} 秒写完，"
        f"每分钟 {alone:.0f} 个（起来到写第一份 {at - began:.1f} 秒）"
    )
    segments({}, f.stage.spent(), took, waiting["n"])
    say = f"整条线每分钟 {whole:.0f} 个，写入者自己每分钟 {alone:.0f} 个"
    return [Found("量完了", True, say)]


def segments(one: dict[str, list[float]], two: dict[str, list[float]], took: float, n: int) -> None:
    """写入者每一段占多少。write 包着几条语句，不另算。"""
    spent = {k: v[1] - one.get(k, [0, 0])[1] for k, v in two.items() if k != "write"}
    total = sum(spent.values())
    print(f"写入者忙了 {total / took:.0%}，一个平均 {total / max(1, n) * 1000:.2f} 毫秒：", end="")
    top = sorted(spent.items(), key=lambda kv: -kv[1])
    print("，".join(f"{k} {v / total:.0%}" for k, v in top if v / total >= 0.01))


def cpu(f: Field) -> dict[str, float]:
    """每个程序用掉的处理器时间，秒。采集进程和它的解析进程分开记。"""
    out: dict[str, float] = {}
    for name, p in f.stage.programs.items():
        if p.running and p.running.poll() is None:
            kind = name.rstrip("0123456789")
            pid = p.running.pid
            out[kind] = out.get(kind, 0) + _ticks(pid)
            for child in _children(pid):
                out["解析"] = out.get("解析", 0) + _ticks(child)
    backends = "select pid, usename from pg_stat_activity where datname = current_database()"
    for b in f.admin.execute(backends):  # 数据库替谁干的活
        kind = "数据库给" + str(b["usename"]).rsplit("_", 1)[-1]
        out[kind] = out.get(kind, 0) + _ticks(b["pid"])
    return out


def _ticks(pid: int) -> float:
    try:
        with open(f"/proc/{pid}/stat") as file:
            parts = file.read().rsplit(") ", 1)[1].split()
        return (int(parts[11]) + int(parts[12])) / 100
    except OSError:
        return 0.0


def _children(pid: int) -> list[int]:
    try:
        with open(f"/proc/{pid}/task/{pid}/children") as file:
            return [int(x) for x in file.read().split()]
    except OSError:
        return []


SCENES = {
    "full": full,
    "fair": fair,
    "pause": pause,
    "tight": tight,
    "browse": browse,
    "most": most,
    "restart": restart,
    "deadly": deadly,
    "halfway": halfway,
}
