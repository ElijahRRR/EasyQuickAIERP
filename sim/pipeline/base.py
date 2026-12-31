"""几个程序共用的小东西：连库、读 apply.sql、找“能采的东西”、跟着主程序一起退。"""

import contextlib
import importlib
import json
import os
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import psycopg
from psycopg.rows import dict_row

from sim.wiring.core.db import CONNECT as CONNECT
from sim.wiring.core.db import Conn as Conn

ROOT = Path(__file__).resolve().parents[2]
KINDS = Path(__file__).parent / "kinds"
#: 只有这几种报错号算数据库断了，和 apply.sql 开头那句一样，测试会比
STARTS, EXACT = ("08", "40", "53", "57P"), "55P03"


def connect(url: str, **more: Any) -> Conn:
    conn: Conn = psycopg.connect(url, row_factory=dict_row, **{**CONNECT, **more})
    return conn


def down(e: BaseException) -> bool:
    """是数据库断了，还是这一份写不进去。断了不算这一份的错，次数一次不加，连上再来。

    不能只看报错属于哪一大类：“太长了建不进索引”和“连接断了”在 psycopg 里是同一类。
    当成断了，就会拿着同一份一直重来，后面所有团队的结果都写不进去。
    """
    if code := getattr(e, "sqlstate", None):
        return bool(code.startswith(STARTS) or code == EXACT)
    return isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError))


def full(e: BaseException) -> bool:
    """数据库撑不住了：磁盘、内存、连接数不够。一直等，要亮红叫人。"""
    return bool((getattr(e, "sqlstate", None) or "").startswith("53"))


def statements() -> dict[str, str]:
    """docs/plan/schema/apply.sql 里的语句，按名字取。照抄，一个字不改。"""
    text = (ROOT / "docs/plan/schema/apply.sql").read_text()
    out = {}
    for part in text.split("-- name: ")[1:]:
        name, _, body = part.partition("\n")
        out[name.strip()] = body.strip().rstrip(";")
    return out


SQL = statements()


def kinds(file: str) -> list[str]:
    """能采的东西，一种一个文件夹，返回带着这个文件的那几种。加一种不用改这里。"""
    return sorted(p.parent.name for p in KINDS.glob(f"*/{file}.py"))


def part_of(kind: str, file: str) -> ModuleType:
    """kinds/<种类>/ 里的 page.py（怎么打开、怎么读）或 write.py（怎么写进库）。"""
    return importlib.import_module(f"sim.pipeline.kinds.{kind}.{file}")


def follow_parent() -> None:
    """主程序没了，自己也退，不留在机器上空转。"""
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(0.5)
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


@dataclass
class Spent:
    """每一段花了多久。只为找瓶颈，写进文件给 run.py 汇总。"""

    file: Path
    times: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    _saved: float = 0.0

    @contextlib.contextmanager
    def of(self, what: str) -> Any:
        t = time.perf_counter()
        try:
            yield
        finally:
            self.times[what].append(time.perf_counter() - t)

    def save(self, every: float = 1.0) -> None:
        """名字，次数，一共几秒。被强杀时最多少记最后一秒。"""
        if time.monotonic() - self._saved < every:
            return
        self._saved = time.monotonic()
        line = json.dumps({k: [len(v), sum(v)] for k, v in self.times.items()})
        self.file.write_text(line)


type Shout = tuple[str, list[int]]


@dataclass
class Pack:
    """这一包是谁的、去哪采的。conn 是当前事务。"""

    conn: Conn
    id: int
    team_id: int
    batch_id: int
    kind: str
    purpose: str
    site: str
    scope: str
    args: dict[str, Any]
    closed: bool  # 早就收完了：旧采集器每天那份，或者晚到的。只写商品和历史，不记进度
    spent: Spent
    shouts: list[Shout] = field(default_factory=list)


def run(pack: Pack, name: str, given: dict[str, Any]) -> list[dict[str, Any]]:
    """跑 apply.sql 里的一条。"""
    with pack.spent.of(name):
        done = pack.conn.execute(SQL[name], given)
        return done.fetchall() if done.description else []


def forever(name: str, step: Callable[[], None]) -> None:
    """数据库断了就等一会儿再来，不退出。"""
    while True:
        try:
            step()
        except psycopg.Error as e:
            print(f"{name}：数据库断了，等一下再连。{str(e).splitlines()[0]}", flush=True)
            time.sleep(0.5)
