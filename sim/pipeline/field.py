"""一场模拟里做的事：排活、来订单、换一版世界、随机杀程序、等做完。run.py 和测试共用。"""

import json
import random
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from sim.pipeline import check, listeners
from sim.pipeline.ask import ask
from sim.pipeline.base import Conn, connect
from sim.pipeline.cards import wire
from sim.pipeline.stage import Stage

ZIPS = ("60601", "73301", "94105", "30301")


def codes(first: int, n: int) -> list[str]:
    return [f"B0{i:08d}" for i in range(first, first + n)]


class Field:
    def __init__(self, stage: Stage, seed: int = 1) -> None:
        self.stage, self.rng = stage, random.Random(seed)
        self.admin = stage.admin()
        self.began = time.monotonic()
        self.version = 1
        self.kills = 0
        self.revive, self.revived = False, list[str]()
        wire()

    @contextmanager
    def as_team(self, login: str, team: int) -> Iterator[Conn]:
        with connect(self.stage.url(login)) as conn:
            conn.execute("select set_config('app.team_id', %s, true)", (str(team),))
            yield conn

    # ---- 要活 ----

    def ask(self, team: int, purpose: str, wanted: list[str], **more: Any) -> int:
        """人在网页上点的。用网页账号。"""
        lists = self.stage.folder / "lists"
        with self.as_team("web", team) as conn:
            asked = ask(conn, team_id=team, purpose=purpose, codes=wanted, lists=lists, **more)
            return asked.batch

    def order(self, team: int, wanted: list[str], scope: str) -> int:
        """来了一张单。后台当场排好，不绕队列。"""
        lists, after = self.stage.folder / "lists", datetime.now(UTC)
        with self.as_team("worker", team) as conn:
            batch, _ = ask(
                conn,
                team_id=team,
                purpose="order_check",
                codes=wanted,
                lists=lists,
                scope=scope,
                after=after,
                now=True,
            )
            conn.execute(
                "insert into sim.order_wants (team_id, batch_id, key, product_id, zip)"
                " select %s, %s, code, id, %s from catalog.pub_products"
                " where site = 'US' and code = any(%s)",
                (team, batch, scope, wanted),
            )
            return batch

    def new_world(self) -> None:
        self.version += 1
        self.stage.amazon(f"/_set?v={self.version}")

    # ---- 看着 ----

    def row(self, text: str, *args: object) -> dict[str, Any]:
        row = self.admin.execute(text, args).fetchone()  # 查询都是写死的
        assert row
        return row

    def progress(self) -> dict[str, Any]:
        return self.row(
            "select (select count(*) from collect.batches where state not in ('done', 'cancelled'))"
            " as batches, b.total, b.got,"
            " (select count(*) from collect.inbox where state = 'new') as inbox,"
            " p.state, p.pages_per_s::float8 as pages, p.opens_per_s::float8 as opens, p.why"
            " from (select coalesce(sum(n_total), 0)::int as total,"
            " coalesce(sum(n_reused + n_ok + n_partial + n_gone + n_failed), 0)::int as got"
            " from collect.batches) b left join collect.pace p on true"
        )

    def say(self, more: str = "") -> None:
        p = self.progress()
        print(
            f"{time.monotonic() - self.began:5.0f} 秒  做完 {p['got']}/{p['total']}  "
            f"没完的批 {p['batches']}  收件箱积着 {p['inbox']}  "
            f"每秒放 {p['pages'] or 0:.0f} 页（{p['why'] or '还没开始'}）{more}",
            flush=True,
        )

    def until(
        self, ready: Callable[[], object], seconds: float, what: str, loud: float = 0
    ) -> float:
        """等到为止，返回等了几秒。等不到就报错，把程序的日志带上。"""
        began = said = time.monotonic()
        while not ready():
            if (dead := self.stage.dead()) and self.revive:
                # 数据库一断，Procrastinate 的后台自己退出。正式系统里由看着它的程序拉起来
                self.revived += dead
                self.stage.start(*dead)
            elif dead:
                raise RuntimeError(f"{dead[0]} 自己退了：\n{self.stage.log(dead[0])}")
            if time.monotonic() - began > seconds:
                p = self.progress()
                raise TimeoutError(f"等了 {seconds} 秒，还没有{what}。{p}")
            if loud and time.monotonic() - said > loud:
                said = time.monotonic()
                self.say()
            time.sleep(0.05)
        return time.monotonic() - began

    def all_done(self) -> bool:
        """批次都完了，包都收了，收件箱空了，好的听众没有欠活。"""
        r = self.row(
            "select (select count(*) from collect.batches where state not in ('done','cancelled'))"
            " + (select count(*) from collect.packages where state not in ('done','cancelled'))"
            " + (select count(*) from collect.inbox where state = 'new')"
            " + (select count(*) from jobs.procrastinate_jobs where status in ('todo','doing'))"
            " as left"
        )
        return bool(r["left"] == 0)

    # ---- 出事 ----

    def kill_some(self, among: list[str], down: float = 1.0) -> None:
        """随便杀一两个，停一会儿再起来。"""
        names = self.rng.sample(among, self.rng.choice((1, 1, 2)))
        self.stage.kill(*names)
        self.kills += len(names)
        time.sleep(self.rng.uniform(0, down))
        self.stage.start(*names)

    def fix_flaky(self) -> int:
        """把坏掉的听众修好，没做成的重做。"""
        doing = "select id from jobs.procrastinate_jobs where status = 'doing'"
        doing += " and task_name = 'flaky.note'"
        with connect(self.stage.url("worker"), autocommit=True) as conn:
            conn.execute("update sim.flaky set broken = false")
            # 正做着的可能刚读到“坏了”。等它们记成没做成再重做，不然漏掉它，再也没人管
            now, end = conn.execute(doing).fetchall(), time.monotonic() + 5
            while (
                time.monotonic() < end
                and conn.execute(doing + " and id = any(%s)", ([r["id"] for r in now],)).fetchone()
            ):
                time.sleep(0.05)
            return listeners.redo(conn)

    def hand_in_again(self) -> dict[str, int]:
        """找一份内容已经旧了的，换个编号当成晚到的再交；再找一份原样交第二遍。返回各交了几个。"""
        old = self.admin.execute(
            "select i.* from collect.inbox i join collect.packages p on p.id = i.package_id"
            " where i.state = 'done' and i.kind = 'product' and p.purpose = 'upload'"
            " order by i.n desc, i.got_at limit 5"
        ).fetchall()
        token = self.stage.tokens["w1"]
        for n, box in enumerate(old):
            names = ("day", "lease", "lane", "kind", "format", "n", "parser_ver")
            q = {k: box[k] for k in names} | {
                "package": box["package_id"],
                "rest": 1,
                "now": time.time() + box["fast_by"].total_seconds(),
            }
            q["submit_id"] = box["submit_id"] if n == 0 else f"{n:08d}-0000-4000-8000-000000000000"
            r = httpx.post(
                f"http://127.0.0.1:{self.stage.api_ports[0]}/submit?{urlencode(q)}",
                content=bytes(box["body"]),
                headers={"authorization": f"Bearer {token}"},
                trust_env=False,
            )
            r.raise_for_status()
        return {"twice": old[0]["n"], "late": sum(b["n"] for b in old[1:])}

    def picture(self) -> str:
        """现状和进度拍一张照，前后比一比。"""
        r = self.row(
            "select md5((select string_agg(o::text, '|' order by o.id) from catalog.offers o)"
            " || (select string_agg(p::text, '|' order by p.id) from catalog.products p)"
            " || (select string_agg(b::text, '|' order by b.id) from collect.batches b)"
            " || (select count(*) from catalog.offer_obs)::text) as md5"
        )
        return str(r["md5"])

    # ---- 量 ----

    def waits(self) -> list[float]:
        """审单的：一批里最后一个字节收到，到机审那边把价记下来，隔了几秒。真的秒。

        几点收到是采集进程自己的钟，有一个故意快一小时，所以和写入者一样，先减去它快了几秒。
        """
        got: dict[int, float] = {}
        rows = self.admin.execute(
            "select i.body, p.batch_id, round(extract(epoch from i.fast_by))::float8 as fast"
            " from collect.inbox i"
            " join collect.packages p on p.id = i.package_id where i.lane = 0 and i.state = 'done'"
        )
        for r in rows:
            for item in json.loads(zlib.decompress(r["body"])):
                if "got" in item:
                    at = item["got"] - r["fast"]
                    got[r["batch_id"]] = max(got.get(r["batch_id"], 0.0), at)
        ends = self.admin.execute(
            "select batch_id, extract(epoch from max(at))::float8 as at from sim.order_prices"
            " group by batch_id"
        )
        return sorted(r["at"] - got[r["batch_id"]] for r in ends if r["batch_id"] in got)

    # ---- 对账 ----

    def audit(self, *, flaky: bool = True) -> list[check.Found]:
        book = self.stage.amazon("/_book")
        found = check.counts(self.admin) + check.values(self.admin, book)
        found += check.listeners(self.admin)
        return [*found, check.flaky_done(self.admin)] if flaky else found
