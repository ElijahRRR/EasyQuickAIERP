"""写入者。一个进程：从收件箱取一份，一份一个小事务，写进 catalog，记进度，喊一声。

不认识商品：什么种类由谁写，去 kinds/ 里按名字找。只用 eqe_g_apply 的账号。
"""

import argparse
import contextlib
import json
import os
import time
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from sim.pipeline.base import (
    SQL,
    Conn,
    Pack,
    Spent,
    connect,
    down,
    follow_parent,
    forever,
    full,
    kinds,
    part_of,
    run,
)
from sim.pipeline.cards import wire
from sim.wiring.core import events

#: 全系统只许一个写入者在写。第二个起来就等着，前一个断了连接它马上接手
ONLY_ONE = 5570

#: 整份试过这么多次还不行，就一个一个写
WHOLE = 2
#: 没有回音的包，多少秒问一次
ASK_LOST = 10.0
#: 多少秒报一次“我还活着”
ALIVE = 30.0
#: 连着几次把连接弄断，就怪这一份、这一个编号
BREAKS = 3
#: 断了以后几秒之内又连得上，才怪它。更久的是数据库自己的事。这个按真的钟
SOON = 60.0


@dataclass
class Broke:
    """这一份把数据库连接弄断过几次。"""

    step: int = 0  #: 该从哪一步做起：0 整份写，1 一个一个写，2 整份当没读出来，3 只记一笔
    n: int = 0  #: 这一步断过几次
    keys: Counter[str] = field(default_factory=Counter)  #: 一个一个写的时候，断在哪个编号上

    def again(self, key: str | None) -> None:
        if key is not None:
            self.keys[key] += 1
        elif self.n + 1 < BREAKS:
            self.n += 1
        else:
            self.step, self.n = self.step + 1, 0


class Applier:
    def __init__(self, url: str, spent: Spent, speed: float = 1) -> None:
        self.url, self.spent, self.speed = url, spent, speed
        self.write = {k: part_of(k, "write") for k in kinds("write")}
        self.looked = self.told = 0.0
        self.red = False
        self.broke: dict[Any, Broke] = {}
        #: 手上是哪一份、哪一个编号。连接断了，算在它头上
        self.box: Any = None
        self.key: str | None = None
        self.cut = 0.0

    def work(self) -> None:
        with connect(self.url, autocommit=True) as conn:
            self._back()
            try:
                self._loop(conn)
            except Exception as e:
                self._stopped(conn, e)
                raise

    def _loop(self, conn: Conn) -> None:
        while not self._mine(conn):
            time.sleep(0.2)
        while True:
            if not self.one(conn):
                time.sleep(0.02)
            self.spent.save()
            if time.monotonic() - self.looked > ASK_LOST / self.speed:  # 忙的时候也问
                self.looked = time.monotonic()
                self.given_up(conn)
            if self.red or time.monotonic() - self.told > ALIVE / self.speed:
                self._tell(conn, good=True, says="在写")

    def _back(self) -> None:
        """又连上了。断了很久才连上的，是数据库自己的事，前面数的都不算。"""
        if self.cut and time.monotonic() - self.cut > SOON:
            self.broke.clear()
        self.cut = 0.0

    def _stopped(self, conn: Conn, e: Exception) -> None:
        """要停下来重连了。是磁盘、内存、连接数不够，就亮红等着；是连接断了，记在手上这一份头上。"""
        held, key = self.box, self.key
        self.box = self.key = None
        if full(e):
            with contextlib.suppress(psycopg.Error):  # 连这一句都写不进去，看门两分钟后也会叫人
                conn.rollback()
                self._tell(conn, good=False, says=f"写不进去，一直在等：{_first_line(e)}")
        elif conn.broken and held:
            self.cut = time.monotonic()
            self.broke.setdefault(held, Broke()).again(key)

    def _tell(self, conn: Conn, *, good: bool, says: str) -> None:
        conn.execute("select core.report_health('apply', %s, %s, 'sim')", (good, says))
        self.told, self.red = time.monotonic(), not good

    def _mine(self, conn: Conn) -> bool:
        row = conn.execute("select pg_try_advisory_lock(%s) as mine", (ONLY_ONE,)).fetchone()
        return bool(row and row["mine"])

    def one(self, conn: Conn) -> bool:
        with self.spent.of("take"):
            conn.execute("begin")
            box = conn.execute(SQL["take"]).fetchone()
        if box is None:
            conn.execute("rollback")
            return False
        self.box = (box["day"], box["submit_id"])
        step = self.broke.get(self.box, Broke()).step
        if step:
            conn.execute("rollback")
            self._failed(conn, box, f"连着 {BREAKS} 次把数据库连接弄断", step)
        else:
            try:
                self._write(conn, box, self._read(box))
                conn.execute(SQL["finish"], {"day": box["day"], "submit": box["submit_id"]})
                with self.spent.of("commit"):
                    conn.execute("commit")
                self.broke.pop(self.box, None)
            except Exception as e:
                if down(e):
                    raise
                conn.execute("rollback")
                self._failed(conn, box, _first_line(e))
        self.box = None
        return True

    def _read(self, box: dict[str, Any]) -> list[Any]:
        """只解开。里面哪一个写坏了，这里不看：在这里看，坏一个就丢整份。"""
        with self.spent.of("decode"):
            if box["format"] != "json.zlib":
                raise ValueError(f"不认得这种压法：{box['format']}")
            items = json.loads(zlib.decompress(box["body"]))
            if not isinstance(items, list):
                raise ValueError("里面不是一个数组")
            return items

    def _pack(self, conn: Conn, box: dict[str, Any]) -> Pack:
        row = conn.execute(SQL["package"], {"package": box["package_id"]}).fetchone()
        if row is None:
            raise LookupError(f"没有这一包：{box['package_id']}")
        return Pack(conn, box["package_id"], spent=self.spent, **row)

    def _write(self, conn: Conn, box: dict[str, Any], items: list[Any]) -> None:
        pack = self._pack(conn, box)
        rows = {i["key"]: i for i in map(tidy, items)}  # 同一个编号写了两遍的，留后一个
        done = self._apply(pack, box, self._clock(conn, box, list(rows.values())))
        self._close(pack, done)

    def _clock(
        self, conn: Conn, box: dict[str, Any], items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        given = {"rows": Jsonb(items), "day": box["day"], "submit": box["submit_id"]}
        row = conn.execute(SQL["clock"], given).fetchone()
        assert row
        return list(row["rows"])

    def _apply(
        self, pack: Pack, box: dict[str, Any], items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        kind = self.write[box["kind"]]
        for i in items:
            i.setdefault("scope", pack.scope)
        ver = box["parser_ver"] * 100 + kind.VERSION
        if box["kind"] == "product":
            items = run(pack, "gaps", {"rows": Jsonb(items), "purpose": pack.purpose})[0]["rows"]
        with self.spent.of("write"):
            pack.shouts += kind.write(pack, items, ver)
        return items

    def _close(self, pack: Pack, items: list[dict[str, Any]]) -> None:
        """记进度，喊一声。都和写数据在同一个事务里。"""
        slim = [{k: i.get(k) for k in ("key", "at", "outcome", "reason", "missing")} for i in items]
        given = {"package": pack.id, "rows": Jsonb(slim)}
        done = [] if pack.closed else run(pack, "settle", given)
        with self.spent.of("shout"):
            told: dict[str, list[int]] = defaultdict(list)
            for event, ids in pack.shouts:
                told[event] += ids
            for event, ids in told.items():
                events.emit(pack.conn, event, team_id=None, ids=ids)
            for b in done:
                if b["state"] == "done":
                    ids = [b["batch_id"]]
                    events.emit(pack.conn, "collect.batch_done", team_id=b["team_id"], ids=ids)

    def _failed(self, conn: Conn, box: dict[str, Any], why: str, step: int = 0) -> None:
        """没写成。头两次记一笔，马上整份再试；第三次一个一个写；还不行就整份当没读出来。

        step 是连着把连接弄断以后该从哪一步做起，那就不等第三次了。
        """
        print(f"第 {box['tries'] + 1} 次没写成：{why}", flush=True)
        last = step > 0 or box["tries"] >= WHOLE
        for way in (self._one_by_one, self._unreadable)[max(step - 1, 0) :] if last else ():
            try:
                with conn.transaction():
                    way(conn, box, why)
                self.broke.pop(self.box, None)
                return
            except Exception as again:
                if down(again):
                    raise
                print(f"  {way.__name__} 也不行：{_first_line(again)}", flush=True)
        self._note(conn, box, why, last=last)
        if last:
            self.broke.pop(self.box, None)

    def _note(self, conn: Conn, box: dict[str, Any], why: str, *, last: bool) -> None:
        given = {"day": box["day"], "submit": box["submit_id"], "error": why[:500], "last": last}
        conn.execute(SQL["failed"], given)

    def _not_got(self, pack: Pack, rows: list[dict[str, Any]]) -> None:
        """没走 write 的那几个，先按这一种自己的办法记一笔。

        商品页的什么都不用做；搜索的要写到那一次搜索上，不然批次做完了，那个词还写着“在搜”。
        """
        self.write[pack.kind].not_got(pack, rows)

    def _one_by_one(self, conn: Conn, box: dict[str, Any], why: str) -> None:
        """一个编号一个还原点。好的照写；坏的记成读不出来，过几分钟另装一包再采。原件留着。

        把连接弄断的那个不再采：再来一份，又从头断一遍，一个编号能断几十回。
        时间怎么换、少没少写哪一样，都在还原点里面看，一个写坏了只丢它一个。
        """
        pack, all_ = self._pack(conn, box), self._read(box)
        good, bad, said = list[dict[str, Any]](), list[dict[str, Any]](), list[str]()
        broke = self.broke.get(self.box, Broke()).keys
        for key, i in {key_of(i): i for i in all_}.items():
            if key is None:  # 认不出是谁，只记一句。编号还在包里，到点自己会再发
                said.append(f"有 {sum(key_of(i) is None for i in all_)} 个没写是哪个编号")
                continue
            self.key, reason = key, "parse_error"
            try:
                if broke[key] >= BREAKS:
                    reason = "cuts"
                    raise ValueError(f"连着 {BREAKS} 次把数据库连接弄断，跳过")
                with conn.transaction():
                    good += self._apply(pack, box, self._clock(conn, box, [tidy(i)]))
            except Exception as e:
                if down(e):
                    raise
                said.append(f"{key}：{_first_line(e)}")
                bad.append({"key": key, "outcome": "failed", "reason": reason})
        self.key = None
        self._not_got(pack, bad)
        self._close(pack, good + bad)
        self._note(conn, box, "；".join(said) or why, last=True)

    def _unreadable(self, conn: Conn, box: dict[str, Any], why: str) -> None:
        """不知道里面是哪几个：这一包还没有结果的，全当没读出来。"""
        given = {"package": box["package_id"], "lease": box["lease"]}
        for p in conn.execute(SQL["unreadable"], given).fetchall():
            pack = self._pack(conn, box)
            self._not_got(pack, p["rows"])
            self._close(pack, p["rows"])
        self._note(conn, box, why, last=True)

    def given_up(self, conn: Conn) -> None:
        """没有回音的包：这一句自己把它拆成两半接着发，拆到只剩一个的才返回，记成没采到。"""
        for p in conn.execute(SQL["lost"]).fetchall():
            try:
                with conn.transaction():
                    pack = self._pack(conn, {"package_id": p["package"]})
                    self._not_got(pack, p["rows"])
                    self._close(pack, p["rows"])
            except Exception as e:  # 这一包记不进去，下次再问，不耽误别的
                if down(e):
                    raise
                print(f"第 {p['package']} 包没记成：{_first_line(e)}", flush=True)


def key_of(item: Any) -> str | None:
    """是哪个编号的。没写、写得不像样的是空。"""
    key = item.get("key") if isinstance(item, dict) else None
    return key if isinstance(key, str) and key else None


def tidy(item: Any) -> dict[str, Any]:
    """一个编号的：认得出是谁，几点采的换成数据库认得的样子。换不了就报错，不拿别的时间顶上。"""
    if key_of(item) is None:
        raise ValueError("没写是哪个编号")
    if item.get("outcome") not in ("ok", "gone", "failed"):
        raise ValueError(f"不认得这种结果：{item.get('outcome')!r}")
    try:
        return {**item, "at": datetime.fromtimestamp(item["at"], UTC).isoformat()}
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as e:
        raise ValueError(f"几点采的写坏了：{item.get('at')!r}") from e


def _first_line(e: Exception) -> str:
    return (str(e).splitlines() or [repr(e)])[0][:300]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--spent", type=Path, required=True)
    p.add_argument("--speed", type=float, default=1)
    a = p.parse_args()
    follow_parent()
    wire()
    applier = Applier(os.environ["EQE_DATABASE_URL"], Spent(a.spent), a.speed)
    forever("写入者", applier.work)


if __name__ == "__main__":
    main()
