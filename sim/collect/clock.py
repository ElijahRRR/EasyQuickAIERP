"""假的时钟：模拟里的一小时，真跑几秒。

asyncio 照常用，只是没事可做时不真等，把钟直接拨到下一件事。旧采集器的调速程序
原样拿来跑，它看的时间也是这个钟。
"""

import asyncio
import selectors
from collections.abc import Coroutine
from typing import Any


class Clock:
    now = 0.0

    def time(self) -> float:
        return self.now

    def monotonic(self) -> float:
        """给旧程序看的。看一眼也走一点点，不然它“再等一亿亿分之一秒”时钟永远不动。"""
        self.now += 1e-7
        return self.now


class _Selector(selectors.SelectSelector):
    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self.clock = clock

    def select(self, timeout: float | None = None) -> list[Any]:
        if timeout is None:
            raise RuntimeError("模拟卡死了：没有任何人在等时间，也没有事可做")
        self.clock.now += max(0.0, timeout)
        return super().select(0)


def run(clock: Clock, main: Coroutine[Any, Any, Any]) -> Any:
    loop = asyncio.SelectorEventLoop(_Selector(clock))
    loop.time = clock.time  # type: ignore[method-assign]
    # 钟是拨过去的，浮点误差会让“刚好到点”的事差一点点没到，这里放宽一微秒
    loop._clock_resolution = 1e-6  # type: ignore[attr-defined]
    try:
        return loop.run_until_complete(main)
    finally:
        for t in asyncio.all_tasks(loop):
            t.cancel()
        loop.run_until_complete(asyncio.sleep(0))
        loop.close()
