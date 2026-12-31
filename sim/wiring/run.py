"""开一个进程。地址从环境变量来。

python -m sim.wiring.run worker              三条道都跑
python -m sim.wiring.run worker urgent       只跑人在等的那条
python -m sim.wiring.run writer              写入者
"""

import asyncio
import json
import os
import sys
import time

from sim.wiring.core import db, registry, runtime
from sim.wiring.core.queue import LANES


def main(kind: str, *lanes: str) -> None:
    urls = json.loads(os.environ["WIRING_URLS"])
    db.open_pools(urls, os.environ["WIRING_ALL_ROLE"])
    if kind == "writer":
        write_one = registry.code("collect", "public").write_one
        while True:
            if not write_one():
                time.sleep(0.5)
    chosen = {k: n for k, n in LANES.items() if not lanes or k in lanes}
    asyncio.run(runtime.work(runtime.build(urls["team"]), chosen))


if __name__ == "__main__":
    main(*sys.argv[1:])
