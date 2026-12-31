"""新的采集进程和总闸在模拟里怎么跑。

总闸一条线路只有一个，在采集接口那边。每个进程每 2 秒交一次数、领一次自己的份额；
份额 15 秒没续上就停手：活也是从同一个接口领的，那边断了，抓回来也交不出去。
"""

import asyncio
import random
from collections import defaultdict
from collections.abc import Coroutine
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from sim.collect.clock import Clock
from sim.collect.control import Door, Gate, Tally, hand_out
from sim.collect.world import Exit, Product, World

EVERY, LEASE = 2.0, 15.0


class Pace:
    """匀着放，不攒着一起放。间隔带一点随机：不然几个进程会踩着同一个点一起开连接。"""

    def __init__(self, clock: Clock, rng: random.Random) -> None:
        self.clock, self.rng, self.rate, self.next = clock, rng, 0.0, 0.0
        self.changed = asyncio.Event()

    def set(self, rate: float) -> None:
        if rate > 0 and self.rate <= 0:
            self.next = self.clock.now + self.rng.random() / rate
        self.rate = rate
        self.changed.set()

    async def wait(self) -> None:
        while self.rate <= 0:
            self.changed.clear()
            await self.changed.wait()
        at = max(self.clock.now, self.next)
        self.next = at + self.rng.uniform(0.5, 1.5) / self.rate
        if at > self.clock.now:
            await asyncio.sleep(at - self.clock.now)


@dataclass
class Share:
    rate: float
    connects: float
    in_flight: int
    epoch: int


@dataclass
class Center:
    """一条线路的三个数：每秒几个请求、每秒新开几条连接、同时几个在路上。"""

    clock: Clock
    gate: Gate = field(default_factory=Gate)
    door: Door = field(default_factory=Door)
    up: bool = True
    log: list[tuple[float, float, str, str]] = field(default_factory=list)
    called: list[tuple[float, str]] = field(default_factory=list)  # 几点叫过人，说了什么
    _wants: dict[str, tuple[float, float]] = field(default_factory=dict)

    def sync(
        self, who: str, want: float, told: dict[int, Tally], tried: int, refused: int
    ) -> Share | None:
        if not self.up:
            return None
        now = self.clock.now
        for epoch, t in told.items():
            self.gate.report(epoch, t)
        self.door.report(now, tried, refused)
        self._wants[who] = (want, now)
        if self.gate.decide(now):
            self.log.append((now, self.gate.rate, self.gate.state, self.gate.why))
        said = self.gate.alarm
        if bool(said) != bool(self.called and self.called[-1][1]):
            self.called.append((now, said))
        alive = {k: w for k, (w, at) in self._wants.items() if now - at < LEASE}
        return Share(*hand_out(self.gate, self.door, alive)[who], self.gate.epoch)


@dataclass
class Session:
    exit: Exit
    strikes: int = 0


class NewWorker:
    def __init__(self, name: str, center: Center, world: World, parse_seconds: float) -> None:
        self.name, self.center, self.world = name, center, world
        self.parse, self.hands = parse_seconds, asyncio.Semaphore(2)
        self.want = 2 / parse_seconds
        self.rng = random.Random(world.rng.random())
        self.pages, self.opens = Pace(world.clock, self.rng), Pace(world.clock, self.rng)
        self.now = Share(0, 0, 1, 0)
        self.got = -99.0
        self.told: dict[int, Tally] = defaultdict(Tally)
        self.tried = self.refused = 0
        self.idle: list[Session] = []
        self.sessions = 0  # 开好的加正在开的
        self.parsing = self.flying = 0
        self.free, self.room, self.landed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.jobs: set[asyncio.Task[None]] = set()

    def spawn(self, job: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(job)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    async def run(self) -> None:
        self.spawn(self._sync())
        self.spawn(self._keep())
        try:
            while True:
                while not self.idle or self.parsing > 40:  # 没有空会话，或解析跟不上，先不领新的
                    self.free.clear()
                    await self.free.wait()
                product = self.world.product()
                if product is None:  # 没活，过一秒再问
                    await asyncio.sleep(1)
                    continue
                await self._my_turn()
                self.spawn(self._one(self.idle.pop(), product))
        finally:
            for j in list(self.jobs):
                j.cancel()

    async def _my_turn(self) -> None:
        """轮到发下一个：路上的没超过份额，快慢也到点了。"""
        while self.flying >= self.now.in_flight:
            self.landed.clear()
            await self.landed.wait()
        self.flying += 1
        await self.pages.wait()

    def _land(self) -> None:
        self.flying -= 1
        self.landed.set()

    async def _sync(self) -> None:
        while True:
            told, self.told = self.told, defaultdict(Tally)
            tried, refused, self.tried, self.refused = self.tried, self.refused, 0, 0
            got = self.center.sync(self.name, self.want, told, tried, refused)
            if got:
                self.now, self.got = got, self.world.clock.now
                self.pages.set(got.rate)
                self.opens.set(got.connects)
                self.room.set()
                self.landed.set()
            elif self.world.clock.now - self.got > LEASE:
                self.pages.set(0)
                self.opens.set(0)
            await asyncio.sleep(EVERY * self.rng.uniform(0.8, 1.2))

    async def _keep(self) -> None:
        """会话单独一条线慢慢开，开到够用为止。采商品的不等它，它也不抢采商品的。"""
        while True:
            while self.sessions >= self.now.in_flight:
                self.room.clear()
                await self.room.wait()
            await self.opens.wait()
            self.sessions += 1
            self.spawn(self._open())

    async def _open(self) -> None:
        r = self.world.connect()
        await asyncio.sleep(r.seconds)
        self.tried += 1
        if r.exit is None:
            self.refused += 1
            self._drop()
            return
        for _ in range(2):  # 首页、换邮编。首页回质询不算失败：旧系统收紧过一次，速度掉到三成
            await self._my_turn()
            self.told[self.now.epoch].sent += 1
            await asyncio.sleep(self.world.home().seconds)
            self._land()
        self._back(Session(r.exit))

    def _drop(self) -> None:
        self.sessions -= 1
        self.room.set()

    def _back(self, s: Session) -> None:
        if s.strikes >= 2 or s.exit.left <= 0 or self.sessions > self.now.in_flight + 2:
            self._drop()
        else:
            self.idle.append(s)
            self.free.set()

    async def _one(self, s: Session, product: Product) -> None:
        epoch = self.now.epoch
        self.told[epoch].sent += 1
        r = self.world.page(s.exit, product)
        await asyncio.sleep(r.seconds)
        self._land()
        t = self.told[epoch]
        if r.kind == "hard":  # 被拦：这个会话不要了，商品放回去，过一会儿换别的会话采
            t.bad += 1
            self._drop()
            return
        if r.kind == "timeout":
            t.late += 1
            s.strikes += 1
            self._back(s)
            return
        if r.kind == "soft":  # 缺价格、缺配送：一次不扔会话，两次才扔
            t.thin += 1
            s.strikes += 1
        else:  # 采到、下架、别的规格都是有答案的，不算坏
            t.good, t.seconds = t.good + 1, t.seconds + r.seconds
            s.strikes = 0
        more = product.pages > 0 and r.kind != "soft"
        if not more:
            self._back(s)
        self.parsing += 1
        async with self.hands:
            await asyncio.sleep(self.parse)
        self.parsing -= 1
        self.free.set()
        if more:
            await self._my_turn()
            await self._one(s, product)


def fleet(
    center: Center, world: World, workers: int, parse_seconds: float
) -> list[asyncio.Task[None]]:
    make = partial(NewWorker, center=center, world=world, parse_seconds=parse_seconds)
    return [asyncio.create_task(make(f"w{i}").run()) for i in range(workers)]
