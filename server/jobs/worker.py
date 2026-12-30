"""后台进程。人在等的和平常的各用各的线程。"""

import asyncio
import logging
import signal

from server.core import db
from server.core.queue import LANES, app
from server.jobs import schedule, tasks  # noqa: F401  # 引用一下，任务才会登记上


async def run(*, wait: bool = True) -> None:
    db.open_pool(max_size=sum(LANES.values()) + 6)
    async with app.open_async():
        workers = [
            asyncio.create_task(
                app.run_worker_async(
                    queues=[lane],
                    name=lane,
                    concurrency=size,
                    wait=wait,
                    delete_jobs="successful",
                    install_signal_handlers=False,
                    shutdown_graceful_timeout=20,
                )
            )
            for lane, size in LANES.items()
        ]
        if wait:
            loop = asyncio.get_running_loop()
            for s in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(s, lambda: [w.cancel() for w in workers])
        await asyncio.gather(*workers, return_exceptions=wait)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("procrastinate").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
