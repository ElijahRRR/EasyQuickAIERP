"""旧采集进程怎么抓：照旧仓库 worker/engine.py 的 _process_task、SessionSlot 简写。

每个进程自己那一段，影响快慢的都保留了：并发许可 16 到 32、每秒最多 64 个、解析占着整个进程、
被拦就重建会话、残缺页换会话再试 2 次、同时最多 3 个会话在初始化、
打开的是别的规格也算一次失败（所以并发一直升不上去）。
省掉了和快慢无关的：截图、写库。调速和统计两个文件是原样拿来的，没改一个字。

还省掉了服务器分配额那一段：旧的有一个人填的总上限，按各进程好坏分下去，缺省 1000，等于没限。
线上的总上限要是调低过，旧的会比这里跑出来的好。
"""

import asyncio
import logging
import sys
import types
from dataclasses import dataclass
from typing import Any

from sim.collect.clock import Clock
from sim.collect.world import Exit, World

#: 从旧仓库 common/config.py（提交 8ee4bfb）抄来的设置
CONFIG = {
    "INITIAL_CONCURRENCY": 16,
    "MIN_CONCURRENCY": 16,
    "MAX_CONCURRENCY": 32,
    "PROXY_BANDWIDTH_MBPS": 0,
    "ADJUST_INTERVAL_S": 3,
    "TARGET_LATENCY_S": 5.0,
    "MAX_LATENCY_S": 8.0,
    "TARGET_SUCCESS_RATE": 0.95,
    "MIN_SUCCESS_RATE": 0.85,
    "BLOCK_RATE_THRESHOLD": 0.05,
    "BANDWIDTH_SOFT_CAP": 0.80,
    "TOKEN_BUCKET_RATE": 64.0,
}
INIT_AT_ONCE, RETRIES, SOFT_RETRIES = 3, 3, 2


@dataclass(frozen=True)
class Era:
    """旧程序的几个年代。只用来和旧仓库记过的真实情况对照。"""

    strict_home: bool = False  # 首页回 202 就当建会话失败（#27，后来退回了）
    turn_on_variant: bool = False  # 打开的是别的规格就换会话，换三次（2026-05-20 那次事故）
    at_least: int = 16  # 并发许可的下限


def _load(clock: Clock, era: Era) -> Any:
    """把旧文件装进来，时间和设置换成模拟的。文件本身不动。"""
    common, worker = types.ModuleType("common"), types.ModuleType("worker")
    config = types.ModuleType("common.config")
    config.__dict__.update(
        CONFIG | {"MIN_CONCURRENCY": era.at_least, "INITIAL_CONCURRENCY": era.at_least}
    )
    common.config = config  # type: ignore[attr-defined]
    sys.modules |= {"common": common, "common.config": config, "worker": worker}
    from sim.collect.old import metrics

    sys.modules["worker.metrics"] = metrics
    from sim.collect.old import adaptive

    for m in (metrics, adaptive):
        m.time = clock  # type: ignore[attr-defined]
        m.config = config  # type: ignore[attr-defined]
    logging.getLogger("sim.collect.old").setLevel(logging.CRITICAL)
    return adaptive


class OldWorker:
    def __init__(self, world: World, parse_seconds: float, era: Era) -> None:
        self.adaptive = _load(world.clock, era)
        self.world, self.parse, self.era = world, parse_seconds, era
        self.control = self.adaptive.AdaptiveController()
        self.bucket = self.adaptive.TokenBucket()
        self.loop_busy = asyncio.Lock()  # 解析时整个进程什么都做不了
        self.init = asyncio.Semaphore(INIT_AT_ONCE)

    async def run(self) -> None:
        await self.control.start()
        slots = [asyncio.create_task(self._slot(i)) for i in range(self.era.at_least)]
        try:
            while True:  # 许可变多时补人；变少时多出来的人拿不到许可，自然等着
                await asyncio.sleep(2)
                for i in range(len(slots), self.control.current_concurrency):
                    slots.append(asyncio.create_task(self._slot(i)))
        finally:
            for s in slots:
                s.cancel()
            await self.control.stop()

    async def _open(self, delay: float) -> Exit | None:
        """首页、换邮编、再看一眼首页，三个请求。"""
        for _ in range(3):
            async with self.init:
                for _ in range(3):
                    r = self.world.connect()
                    await asyncio.sleep(r.seconds)
                    if r.exit and await self._warm():
                        return r.exit
                    await asyncio.sleep(3)
            await asyncio.sleep(delay)
        return None

    async def _warm(self) -> bool:
        for step in range(3):
            r = self.world.home()
            await asyncio.sleep(r.seconds)
            if self.era.strict_home and step != 1 and r.kind == "challenge":
                return False
        return True

    async def _slot(self, i: int) -> None:
        now = self.world.clock.time
        await asyncio.sleep(min(2.0, i / 16))
        via: Exit | None = None
        turned = -99.0
        while True:
            product, soft_left, tries = self.world.product(), SOFT_RETRIES, 0
            if product is None:  # 没活，过一秒再问
                await asyncio.sleep(1)
                continue
            while tries < RETRIES:
                if via is None or via.left <= 0:
                    via = await self._open(3)
                    if via is None:
                        tries += 1
                        await asyncio.sleep(2)
                        continue
                await self.bucket.acquire()
                await self.control.acquire()
                at = now()
                r = self.world.page(via, product)
                await asyncio.sleep(r.seconds)
                async with self.loop_busy:
                    took = now() - at
                    self.control.release()
                    if r.kind not in ("timeout", "hard"):
                        await asyncio.sleep(self.parse)
                good, hard = r.kind in ("ok", "gone"), r.kind == "hard"
                self.control.record_result(took, good, hard, 0)
                if good and product.pages > 0:
                    continue
                if good or (r.kind == "variant" and not self.era.turn_on_variant):
                    break
                tries += r.kind != "soft"
                if r.kind == "timeout":
                    await asyncio.sleep(2)
                    continue
                if (
                    now() - turned >= 5 or self.era.turn_on_variant
                ):  # 被拦或残缺：重建会话，5 秒内不重复
                    via, turned = await self._open(1), now()
                if hard:
                    break
                soft_left -= 1
                if soft_left < 0:
                    break


def fleet(
    world: World, workers: int, parse_seconds: float, era: Era = Era()
) -> list[asyncio.Task[None]]:
    team = [OldWorker(world, parse_seconds, era) for _ in range(workers)]
    return [asyncio.create_task(w.run()) for w in team]
