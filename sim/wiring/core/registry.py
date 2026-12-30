"""把每个模块的登记卡收到一起，对一遍。对不上就不启动，一次把所有问题说完。

加一个模块不用改这里：扫 modules/ 文件夹，有 card.py 的就收。
"""

import importlib
import runpy
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

from sim.wiring.core.card import Card, Event, Lane

MODULES = Path(__file__).resolve().parents[1] / "modules"
PACKAGE = "sim.wiring.modules"


class BadWiring(Exception):
    """接线不对。内容是给改代码的人看的：错在哪，怎么改。"""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def read(modules: Path = MODULES) -> list[Card]:
    """扫文件夹，读每张卡。"""
    cards, bad = [], []
    for file in sorted(modules.glob("*/card.py")):
        try:
            card = runpy.run_path(str(file))["CARD"]
        except Exception as e:
            bad.append(f"{file.parent.name}/card.py 读不了：{e!r}")
            continue
        if card.name != file.parent.name:
            bad.append(f"{file.parent.name}/card.py 里写的名字是 {card.name}，要和文件夹一样")
        cards.append(card)
    if bad:
        raise BadWiring(bad)
    return cards


def problems(cards: Iterable[Card]) -> list[str]:
    """只看登记卡就能查出来的。代码和 SQL 有没有照着卡写，在 checks.py 里查。"""
    every = list(cards)
    gone = {c.name: c for c in every if c.gone}
    cards = [c for c in every if not c.gone]
    by_name = {c.name: c for c in cards}
    events = {e: c for c in cards for e in c.emits}
    kinds: dict[str, str] = {}
    nights: dict[str, str] = {}
    bad = [
        f"{c.name}/card.py 写着已经拆了，别的就都要空着，只留名字、做什么、层号"
        for c in gone.values()
        if c != Card(c.name, c.does, c.level, gone=c.gone)
    ]
    for c in cards:
        for t in c.tables:
            if not t.startswith(f"{c.name}."):
                bad.append(
                    f"{c.name} 登记了表 {t}。一张表只有一个主人，表要放在自己的 {c.name} 下面"
                )
        for t in (*c.open_lists, *(k.split(" ")[0] for k in c.keys)):
            if t not in c.tables:
                bad.append(f"{c.name} 把 {t} 开放给别人，可是它不在自己的 tables 里")
        for n in c.needs:
            if n in gone:
                bad.append(f"{c.name} 写了要用 {n}，{n} 已经拆了（{gone[n].gone}）")
            elif n not in by_name:
                bad.append(f"{c.name} 写了要用 {n}，没有这个模块")
            elif by_name[n].level >= c.level:
                bad.append(
                    f"{c.name}（第 {c.level} 层）不能用 {n}（第 {by_name[n].level} 层），只能用层号"
                    f"比自己小的，不然会成圈。改法：{c.name} 喊一声，让 {n} 自己来听"
                )
        for e in c.emits:
            if not e.startswith(f"{c.name}."):
                bad.append(f"{c.name} 登记了事件 {e}，事件名要用自己的名字开头")
        for e in c.listens:
            if e not in events:
                bad.append(f"{c.name} 要听 {e}，没有人登记会喊它。看看是不是名字写错了")
            elif events[e].level >= c.level:
                bad.append(
                    f"{c.name}（第 {c.level} 层）不能听 {events[e].name} 喊的 {e}。"
                    f"喊一声只能往上传，往下要用直接调：让 {events[e].name} 调 {c.name}.public"
                )
            elif c.listens[e].off == "keep" and not events[e].emits[e].per_team:
                bad.append(
                    f"{c.name} 听 {e} 写了 keep。大家共用的事一天几千次，关久了会积下一大堆过时的，"
                    "只能靠从头算一遍补"
                )
        if not c.rebuild and (c.listens or any(d.off == "rebuild" for d in c.tasks)):
            bad.append(
                f"{c.name} 有听来的或自己排的任务，可是没有“从头算一遍”。在 jobs.py 写 rebuild，"
                "几点跑填在卡上。新上线、关过再打开、漏过，都靠它补"
            )
        if c.rebuild:
            if c.rebuild in nights:
                bad.append(f"{c.name} 和 {nights[c.rebuild]} 每晚在同一时刻从头算。错开")
            nights[c.rebuild] = c.name
        for e2 in c.every:
            giver = (e2.each or "").split(".")[0]
            if giver and giver != c.name and giver not in c.needs:
                bad.append(f"{c.name} 的定时 {e2.run} 要 {e2.each}，needs 里要写上 {giver}")
        for run in c.locks.keys() - c.jobs.keys():
            bad.append(f"{c.name} 的 locks 里写了 {run}，卡上没有这个任务")
        for k in c.handles:
            if k in kinds:
                bad.append(f"收件箱里的 {k} 有两个人要写：{kinds[k]} 和 {c.name}。只能留一个")
            kinds[k] = c.name
    return bad


class Registry:
    def __init__(self, cards: Iterable[Card]) -> None:
        cards = sorted(cards, key=lambda c: (c.level, c.name))
        if bad := problems(cards):
            raise BadWiring(bad)
        #: 拆了的不算，程序里就当没有它
        self.cards = {c.name: c for c in cards if not c.gone}
        self.events: Mapping[str, Event] = {
            name: e for c in self.cards.values() for name, e in c.emits.items()
        }
        #: 事件名，到听的人各要排的（任务名，哪条道）
        self.listeners: dict[str, list[tuple[str, Lane]]] = {e: [] for e in self.events}
        #: 任务名，到它听的那几件事后来才加的字段和缺省值
        self.added: dict[str, dict[str, int | None]] = {}
        for c in self.cards.values():
            for event, do in c.listens.items():
                task = f"{c.name}.{do.run}"
                self.listeners[event].append((task, do.lane))
                self.added.setdefault(task, {}).update(self.events[event].added)
        self.handles = {k: (c.name, fn) for c in self.cards.values() for k, fn in c.handles.items()}

    def lock(self, task: str, args: Mapping[str, Any]) -> str | None:
        """这个任务用哪把锁。没写就是不用锁，几个一起做。"""
        module, run = task.split(".", 1)
        words = self.cards[module].locks.get(run) if module in self.cards else None
        return words.format_map(args) if words else None

    def handler(self, kind: str) -> Callable[..., None]:
        """收件箱里这一种，由谁的哪个函数写。"""
        if kind not in self.handles:
            say = f"收件箱里的 {kind} 没有人登记会写。在会写它的模块的 card.py 里写 handles"
            raise BadWiring([say])
        module, fn = self.handles[kind]
        found: Callable[..., None] = getattr(code(module, "public"), fn)
        return found


_now: Registry | None = None


def current() -> Registry:
    """全程序用同一份。第一次用的时候收。"""
    global _now
    if _now is None:
        _now = Registry(read())
    return _now


def use(reg: Registry | None) -> None:
    """只给测试用：换一份接线。"""
    global _now
    _now = reg


def code(module: str, file: str) -> ModuleType:
    """模块里的一个文件：public、jobs、routes。只给 core 用；模块里写代码直接引用，检查才看得见。"""
    try:
        return importlib.import_module(f"{PACKAGE}.{module}.{file}")
    except Exception as e:
        # 装不上就不启动。跳过它继续开，系统会悄悄少一块还在跑，会改店铺的系统更怕这个
        raise BadWiring([f"{module}/{file}.py 装不上：{type(e).__name__}: {e}"]) from e
