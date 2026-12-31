"""采集进程。五小块：领活、会话、发请求、解析、交结果，各管各的，一块坏了不拖别的。

它没有数据库账号，只认识采集接口和代理。没有代理地址，一个请求都不发。
快慢不由它定：每 2 秒报一次数，领回自己的份额，照着匀匀地发。15 秒领不到就停手。
线路被人关掉、整条全停的，还没开始采的交还，好让别的线路接手；采到一半的采完再交。
"""

import argparse
import asyncio
import json
import os
import random
import sys
import time
import traceback
import uuid
import zlib
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Coroutine, Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from itertools import chain
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import uvloop

from sim.collect.control import Tally
from sim.pipeline.amazon import BOMB
from sim.pipeline.base import ROOT, follow_parent, kinds, part_of

EVERY, LEASE, TIMEOUT = 2.0, 15.0, 15.0
#: 审单的采到一个交一个；人点的最多攒 2 秒，例行的最多攒 5 秒，满 100 个就先交
BUNDLE, WAIT = 100, {0: 0.0, 1: 2.0, 2: 5.0}
#: 还没发出去的，只留够发这么多秒的。留多了，别人晚来的小批要等
AHEAD = 5.0
PAGE = {k: part_of(k, "page") for k in kinds("page")}


class Api:
    """采集接口。有几个地址就轮着试，一个不通换下一个，都不通返回 None。

    通是通了、可是接口自己报错的，返回那个错：多半是这一次问的有毛病，不能当成断了一直重来。
    """

    def __init__(self, urls: list[str], token: str) -> None:
        self.urls = urls
        self.http = httpx.AsyncClient(
            headers={"authorization": f"Bearer {token}"}, timeout=5, trust_env=False
        )

    async def post(self, path: str, **what: Any) -> httpx.Response | None:
        wrong = None
        for _ in range(len(self.urls)):
            try:
                r = await self.http.post(self.urls[0] + path, **what)
                if r.status_code < 500 or "retry-after" in r.headers:
                    return r  # 接口好好的，只是这一份现在收不进去。换一个地址也一样
                if r.status_code != 503:  # 503 是数据库一时连不上，别的是接口写错了
                    print(f"接口报错 {r.status_code}：{path}", flush=True)
                    wrong = r
            except httpx.HTTPError:
                pass
            except Exception as e:
                # 刚连上那一瞬接口被杀，底下的库抛的不是网络错误。也当没通，不能让采集进程跟着死
                print(f"没连上接口：{e!r}", flush=True)
            self.urls.append(self.urls.pop(0))
        return wrong


class Pace:
    """匀着放，不攒着一起放。"""

    def __init__(self) -> None:
        self.rate, self.next = 0.0, 0.0
        self.changed = asyncio.Event()

    def set(self, rate: float) -> None:
        self.rate = rate
        self.changed.set()

    async def wait(self, off: Callable[[], bool] = lambda: False) -> bool:
        """轮到了返回 True。等的时候发现不让采了，返回 False。"""
        while self.rate <= 0:
            if off():
                return False
            self.changed.clear()
            await self.changed.wait()
        now = time.monotonic()
        at = max(now - 0.02, self.next)  # 晚了一点点补得回来，晚多了不补
        # 间隔带一点随机，不然几个进程会踩着同一个点一起开连接
        self.next = at + random.uniform(0.5, 1.5) / self.rate
        if at > now:
            await asyncio.sleep(at - now)
        return True


@dataclass
class Hand:
    """手上的一包。"""

    pack: dict[str, Any]
    left: int
    back: bool = False  # 里面有没开始采就放下的，要交还
    done: list[dict[str, Any]] = field(default_factory=list)
    since: float = 0.0


@dataclass
class Item:
    hand: Hand
    key: str
    opens: int = 0  # 已经发了几个请求
    best: dict[str, Any] | None = None  # 目前看到最全的一次


class Turns:
    """还没发出去的。手上几包轮着发，一包一个。不然晚到的 20 个要等前面几百个发完。"""

    def __init__(self) -> None:
        self.packs: dict[int, deque[Item]] = {}

    def __len__(self) -> int:
        return sum(map(len, self.packs.values()))

    def append(self, item: Item) -> None:
        self.packs.setdefault(item.hand.pack["id"], deque()).append(item)

    def clear(self) -> None:
        self.packs.clear()

    def __iter__(self) -> Iterator[Item]:
        return chain.from_iterable(self.packs.values())

    def popleft(self) -> Item:
        id_ = next(iter(self.packs))
        line = self.packs.pop(id_)
        item = line.popleft()
        if line:
            self.packs[id_] = line  # 排到最后去
        return item


class Refused(Exception):
    """代理不让新建连接。"""


@dataclass
class Session:
    """一条连接，一个出口，一个邮编。"""

    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    zip: str = ""
    strikes: int = 0
    ended: bool = False

    async def ask(self, target: str, method: str = "GET") -> str:
        self.writer.write(f"{method} {target} HTTP/1.1\r\nHost: www.example.com\r\n\r\n".encode())
        head = (await self.reader.readuntil(b"\r\n\r\n")).decode().lower()
        size = int(head.split("content-length: ", 1)[1].split("\r\n", 1)[0])
        self.ended = "connection: close" in head
        body = await self.reader.readexactly(size) if size else b""
        if " 429 " in head.split("\r\n", 1)[0]:
            raise Refused
        return body.decode()

    def close(self) -> None:
        self.writer.close()


class Parser:
    """解析在另一个进程里做。它崩了就再开一个，正在读的那几页记成读不出来。"""

    def __init__(self) -> None:
        self.waiting: deque[tuple[str, asyncio.Future[dict[str, Any]]]] = deque()
        self.child: asyncio.subprocess.Process | None = None
        self.one_at_a_time = asyncio.Lock()

    async def read(self, kind: str, key: str, html: str) -> dict[str, Any]:
        async with self.one_at_a_time:  # 没有这把锁，头两页会各开一个解析进程，结果张冠李戴
            child = self.child or await self._open()
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self.waiting.append((key, answer))
        assert child.stdin
        child.stdin.write(json.dumps([kind, key, html]).encode() + b"\n")
        return await answer

    async def _open(self) -> asyncio.subprocess.Process:
        self.child = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "sim.pipeline.parser"),
            cwd=ROOT,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=2**24,
        )
        self.listening = asyncio.create_task(self._listen(self.child))
        return self.child

    async def _listen(self, child: asyncio.subprocess.Process) -> None:
        assert child.stdout
        async for line in child.stdout:
            key, seen = json.loads(line)
            asked, answer = self.waiting.popleft()
            if key != asked:  # 宁可停下，不把甲的价记到乙头上
                print(f"问的是 {asked}，答的是 {key}", flush=True)
                os._exit(3)
            answer.set_result(seen)
        self.child = None
        while self.waiting:
            self.waiting.popleft()[1].set_result({"page": "parse_error", "error": "解析进程没了"})


class Store:
    """没交出去的先存在本地文件夹里，交到了才删。一份一个文件：头一行是说明，后面是压好的内容。"""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def put(self, meta: dict[str, Any], items: list[dict[str, Any]]) -> None:
        body = zlib.compress(json.dumps(items).encode(), 1)
        name = f"{meta['lane']}-{time.time_ns()}-{meta['submit_id']}"  # 审单的排在前面
        file = self.folder / f"{name}.tmp"
        file.write_bytes(json.dumps(meta).encode() + b"\n" + body)
        file.rename(self.folder / f"{name}.parcel")  # 写完整了才算数，写一半被杀的不会被当真

    def waiting(self) -> list[Path]:
        return sorted(self.folder.glob("*.parcel"))


class Worker:
    def __init__(self, api: Api, folder: Path, speed: float, skew: float) -> None:
        self.api, self.store, self.speed, self.skew = api, Store(folder), speed, skew
        self.parser = Parser()
        self.offset = 0.0  # 本机的钟和接口的钟差多少
        self.hands: dict[tuple[int, int], Hand] = {}
        self.urgent: deque[Item] = deque()
        self.normal = Turns()
        self.idle: list[Session] = []
        self.sessions = self.busy = self.parsing = 0
        self.pages, self.opens = Pace(), Pace()
        self.proxy: str | None = None
        self.in_flight, self.epoch = 0, 0
        self.told: dict[int, Tally] = defaultdict(Tally)
        self.tried = self.refused = 0
        self.seq = time.time_ns()
        self.totals: Counter[str] = Counter()
        self.stir = asyncio.Event()  # 有任何变化都响一下
        self.off = False  # 不让采了：线路被人关掉，或者整条全停
        self.backs: list[tuple[int, int]] = []  # 要交还的包，各是第几次发的
        self.parcels, self.cleared = asyncio.Event(), asyncio.Event()
        self.jobs: set[asyncio.Task[None]] = set()

    # ---- 零碎 ----

    def clock(self) -> float:
        return time.time() + self.skew

    def spawn(self, job: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(job)
        self.jobs.add(task)
        task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self.jobs.discard(task)
        if not task.cancelled() and task.exception():
            traceback.print_exception(task.exception())
            sys.stderr.flush()
            os._exit(3)  # 自己的程序写错了，不带病跑。没交的在本地，起来接着交

    async def until(self, ready: Callable[[], object]) -> None:
        while not ready():
            self.stir.clear()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.stir.wait(), 0.2)

    def work(self) -> int:
        return len(self.urgent) + len(self.normal)

    async def run(self) -> None:
        for job in (self.beat(), self.claim(), self.keep_sessions(), self.feed(), self.hand_in()):
            self.spawn(job)
        while True:  # 攒够时间的交掉
            await asyncio.sleep(0.5 / self.speed)
            for h in list(self.hands.values()):
                if h.done and time.monotonic() - h.since >= WAIT[h.pack["lane"]] / self.speed:
                    self.pack_up(h)

    # ---- 报数 ----

    async def beat(self) -> None:
        heard = -1e9
        while True:
            told, self.told = self.told, defaultdict(Tally)
            opened = {"tried": self.tried, "refused": self.refused}
            self.tried = self.refused = 0
            self.seq += 1
            said = {
                "seq": self.seq,
                # 手上没活的，只要一点点，把份额让给有活的
                "want": 2000.0 if self.work() or self.busy else 5.0 * self.speed,
                "told": {k: asdict(v) for k, v in told.items()},
                **opened,
                "packages": list(self.hands),
                "now": self.clock(),
                "totals": dict(self.totals),
            }
            sent = time.time() + self.skew
            for _ in range(2):  # 没听到回话，同一个号再报一次，数不会算两遍
                r = await self.api.post("/beat", json=said)
                if r is not None and r.status_code == 200:
                    break
            if r is not None and r.status_code == 200:
                got, heard = r.json(), time.monotonic()
                self.offset = got["now"] - (sent + time.time() + self.skew) / 2
                self.proxy, self.epoch = got["proxy"], got["epoch"]
                self.in_flight, self.off = got["in_flight"], got["hand_back"]
                if self.off:
                    self.put_down_all()
                self.pages.set(got["rate"] if self.proxy else 0)
                self.opens.set(got["opens"] if self.proxy else 0)
                self.stir.set()
            else:
                for k, v in told.items():
                    self.told[k].add(v)
                self.tried += opened["tried"]
                self.refused += opened["refused"]
                if time.monotonic() - heard > LEASE / self.speed:
                    self.pages.set(0)
                    self.opens.set(0)
            await asyncio.sleep(EVERY / self.speed)

    # ---- 领活 ----

    async def claim(self) -> None:
        """没发出去的还够发五秒，就先不领。审单的另算：手上满了也接着问有没有审单的。

        按“没发出去的”算，不按“没做完的包”算：一包一百个里总有一两个超时，要等十五秒，
        按包算的话，两包都在等那一两个，这个进程就闲着了。手上最多多少，由领活的那一头拦。
        """
        await self.cleared.wait()  # 上一回没交出去的先交完，再放手，再领
        fresh = True
        while True:
            enough = max(25.0, self.pages.rate * AHEAD / self.speed)
            ask = {"urgent_only": len(self.normal) >= enough, "fresh": fresh}
            r = await self.api.post("/claim", json=ask)
            pack = r.json() if r is not None and r.status_code == 200 else None
            fresh = fresh and not (r is not None and r.status_code == 200)
            if pack is None:
                await asyncio.sleep(max(0.05, 1 / self.speed))
                continue
            hand = Hand(pack, len(pack["keys"]))
            self.hands[pack["id"], pack["lease"]] = hand  # 这时刚好不让采了，下一次报数会交还
            line = self.normal if pack["lane"] else self.urgent
            for key in pack["keys"]:
                line.append(Item(hand, key))
            self.stir.set()

    # ---- 会话 ----

    async def keep_sessions(self) -> None:
        """单独一条线慢慢开，开到够用为止。"""
        while True:
            await self.until(
                lambda: self.proxy and self.sessions < min(self.in_flight, self.work() + self.busy)
            )
            await self.opens.wait()
            if not self.proxy:  # 等着轮到的时候，线路刚好被人关掉
                continue
            self.sessions += 1
            self.spawn(self.open_session(self.proxy))

    async def open_session(self, proxy: str) -> None:
        host, port = proxy.split(":")
        s = None
        self.tried += 1
        try:
            s = Session(*await asyncio.open_connection(host, int(port)))
            await s.ask("www.example.com:443", "CONNECT")
            await self.pages.wait()
            self.told[self.epoch].sent += 1
            await asyncio.wait_for(s.ask("/"), TIMEOUT / self.speed)
        except Refused:
            self.refused += 1
        except (OSError, asyncio.IncompleteReadError, TimeoutError):
            pass
        else:
            self.idle.append(s)
            self.stir.set()
            return
        self.drop(s)

    def drop(self, s: Session | None) -> None:
        if s:
            s.close()
        self.sessions -= 1
        self.stir.set()

    def give_back(self, s: Session) -> None:
        if s.ended or s.strikes >= 2 or self.sessions > self.in_flight + 2:
            self.drop(s)
        else:
            self.idle.append(s)
            self.stir.set()

    # ---- 发请求 ----

    async def feed(self) -> None:
        while True:
            # 解析的不占线路，不算在路上
            await self.until(
                lambda: (
                    self.work()
                    and self.idle
                    and self.parsing < 200
                    and self.busy - self.parsing < self.in_flight
                )
            )
            await self.pages.wait()
            if not self.work() or not self.idle:
                continue
            item = (self.urgent or self.normal).popleft()
            want = item.hand.pack["scope"]
            # 有同一个邮编的会话先用它，省一次换邮编
            at = next((i for i, s in enumerate(self.idle) if s.zip == want), 0)
            self.spawn(self.one(self.idle.pop(at), item))

    async def one(self, s: Session, item: Item) -> None:
        self.busy += 1
        try:
            await self._one(s, item)
        finally:
            self.busy -= 1
            self.stir.set()

    async def _one(self, s: Session, item: Item) -> None:
        # 数记在发出去那一轮上。每 2 秒报走一次，所以每次都从 self.told 里重新拿
        pack, epoch = item.hand.pack, self.epoch
        try:
            if s.zip != pack["scope"]:
                self.told[epoch].sent += 1
                item.opens += 1
                await asyncio.wait_for(s.ask(f"/zip?to={pack['scope']}"), TIMEOUT / self.speed)
                s.zip = pack["scope"]
                if not await self.pages.wait(lambda: self.off):
                    self.give_back(s)
                    return self.put_down(item)
            epoch = self.epoch
            self.told[epoch].sent += 1
            item.opens += 1
            at, began = self.clock(), time.monotonic()
            target = PAGE[pack["kind"]].path(item.key)
            html = await asyncio.wait_for(s.ask(target), TIMEOUT / self.speed)
        except TimeoutError:
            self.told[epoch].late += 1
            self.drop(s)
            return self.again(item, "timeout")
        except (OSError, asyncio.IncompleteReadError):  # 断了，和超时算一样：只减同时几个
            self.told[epoch].late += 1
            self.drop(s)
            return self.again(item, "network")
        if BOMB in html:  # 假装被这一页撑死了。手上的、攒着没交的，一样都来不及收拾
            os._exit(9)
        got = self.clock()
        self.parsing += 1
        seen = await self.parser.read(pack["kind"], item.key, html)
        self.parsing -= 1
        what, tally = seen["page"], self.told[epoch]
        self.totals[what] += 1
        if what in ("blocked", "captcha", "challenge"):
            tally.bad += 1
            self.drop(s)
            return self.again(item, what)
        if what in ("thin", "parse_error"):
            tally.thin += what == "thin"  # 缺东西的单独数，不算被拦
            s.strikes += 1
        else:
            tally.good += 1
            tally.seconds += (time.monotonic() - began) * self.speed
            s.strikes = 0
        if seen.get("zip") not in (None, pack["scope"]):  # 顶上写的不是要的邮编，重发一次
            s.zip = ""
            self.give_back(s)
            return self.again(item, "zip_mismatch")
        self.give_back(s)
        if what in ("variant", "parse_error"):
            return self.finish(item, {"outcome": "failed", "reason": what, "at": at, "got": got})
        if what == "gone":
            return self.finish(item, {"outcome": "gone", "at": at, "got": got})
        facts = {**seen["facts"], "missing": seen["missing"]}
        this = {"outcome": "ok", "at": at, "got": got, **facts}
        if item.best is None or len(this["missing"]) <= len(item.best["missing"]):
            item.best = this
        lacks = set(this["missing"]) & set(pack["needs"])
        # 残缺页再开一次；页面是完整的、就是没有那一样，再开一次还没有就算了
        if what == "thin" or (lacks and item.opens < 3):
            return self.again(item, "thin_page")
        self.finish(item, item.best)

    def again(self, item: Item, why: str) -> None:
        """放回去，换个会话再来。请求数用完了，就报没采到，或者报看到最全的那一次。"""
        if item.opens < item.hand.pack["max_requests"] and self.off:
            self.put_down(item)
        elif item.opens < item.hand.pack["max_requests"]:
            (self.normal if item.hand.pack["lane"] else self.urgent).append(item)
            self.stir.set()
        elif item.best and "title" in item.best:
            self.finish(item, item.best)
        else:
            self.finish(item, {"outcome": "failed", "reason": why, "at": self.clock()})

    # ---- 交结果 ----

    def finish(self, item: Item, what: dict[str, Any]) -> None:
        h = item.hand
        if not h.done:
            h.since = time.monotonic()
        h.done.append({"key": item.key, **what})
        h.left -= 1
        if h.left == 0 or h.pack["lane"] == 0 or len(h.done) >= BUNDLE:
            self.pack_up(h)

    def put_down(self, item: Item) -> None:
        """不采了，这一个放下。这一包剩下的都采完、都放下了，连同采完的一起交，再交还。"""
        item.hand.back = True
        item.hand.left -= 1
        if item.hand.left == 0:
            self.pack_up(item.hand)

    def put_down_all(self) -> None:
        """还没开始采的全放下。在路上的让它采完。"""
        waiting = [*self.urgent, *self.normal]
        self.urgent.clear()
        self.normal.clear()
        for item in waiting:
            self.put_down(item)

    def pack_up(self, h: Hand) -> None:
        if h.done:
            self.put_away(h)
        if h.left == 0:
            id_ = h.pack["id"], h.pack["lease"]
            del self.hands[id_]
            if h.back:
                self.backs.append(id_)
        self.parcels.set()

    def put_away(self, h: Hand) -> None:
        p = h.pack
        meta = {k: p[k] for k in ("day", "lease", "lane", "kind")}
        meta |= {"submit_id": str(uuid.uuid4()), "package": p["id"], "n": len(h.done)}
        meta |= {"format": "json.zlib", "parser_ver": PAGE[p["kind"]].VERSION, "rest": h.left}
        self.store.put(meta, h.done)
        h.done = []

    async def hand_in(self) -> None:
        """一份一份交，交完了再交还不采的包。起来时本地还有没交的，先交它们。

        接口说“这一份现在收不进去”的，留在本地，过一会儿再交，后面的先交：一份收不进去，不堵住别的。
        只有收下了、或者接口明说不要了，才删本地那份。
        """
        later: dict[Path, float] = {}
        while True:
            self.parcels.clear()
            for file in self.store.waiting():
                if later.get(file, 0) > time.monotonic():
                    continue
                head, body = file.read_bytes().split(b"\n", 1)
                q = json.loads(head) | {"now": self.clock()}
                r = await self.api.post("/submit?" + urlencode(q), content=body)
                if r is None:
                    await asyncio.sleep(max(0.05, 1 / self.speed))
                    break
                if r.status_code in (200, 410):
                    file.unlink()
                    later.pop(file, None)
                    continue
                print("交结果没收下：", r.status_code, r.text[:200], flush=True)
                wait = float(r.headers.get("retry-after", 60))
                later[file] = time.monotonic() + wait / self.speed
            else:
                self.cleared.set()
                if await self.give_packages_back():
                    soonest = min(later.values(), default=time.monotonic() + 3600)
                    with suppress(TimeoutError):
                        left = max(0.05, soonest - time.monotonic())
                        await asyncio.wait_for(self.parcels.wait(), left)

    async def give_packages_back(self) -> bool:
        """采完的都交了，才交还。先交还的话，采完的那几个会被别人再采一遍。"""
        if not self.backs:
            return True
        backs, self.backs = self.backs, []
        r = await self.api.post("/hand_back", json={"packages": backs})
        if r is None or r.status_code != 200:
            self.backs += backs
            await asyncio.sleep(max(0.05, 1 / self.speed))
            return False
        return True


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", required=True, help="几个地址，逗号隔开")
    p.add_argument("--folder", type=Path, required=True)
    p.add_argument("--speed", type=float, default=1)
    p.add_argument("--skew", type=float, default=0, help="假装本机的钟快了几秒")
    a = p.parse_args()
    follow_parent()
    api = Api(a.api.split(","), os.environ["EQE_COLLECT_TOKEN"])
    await Worker(api, a.folder, a.speed, a.skew).run()


if __name__ == "__main__":
    uvloop.run(main())
