"""登记卡的样子。每个模块的 card.py 里写一张，别处不用登记。

登记卡只有数据，不引用模块里别的文件。所以喊事件的进程只要读得到卡，听的那块代码坏了也不影响喊。
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

#: urgent 是人在等的；normal 是平常的；slow 是整店整店做的慢活。各用各的线程
type Lane = Literal["urgent", "normal", "slow"]


@dataclass(frozen=True)
class Event:
    """会喊的一件事。只带编号，听的人自己去读最新的。"""

    #: ids 里是什么的编号
    what: str
    #: 只关一个团队的事写 True，喊的时候必须给 team_id；大家共用的写 False
    per_team: bool = True
    #: 后来才加的字段和它的缺省值。上线那一刻还排着的旧任务没有这个字段，就用缺省值
    added: Mapping[str, int | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Do:
    """做自己 jobs.py 里的哪个函数，走哪条道，这一块关着的时候怎么办。"""

    run: str
    lane: Lane = "normal"
    #: rebuild 是不存，打开以后靠“从头算一遍”补。从头算补不回来的（人点的、一次性的）写 keep：
    #: 记进 core.failures，写明“关着，没做”，打开时重新排
    off: Literal["rebuild", "keep"] = "rebuild"


@dataclass(frozen=True)
class Every:
    """定时。each 写“模块.函数”，指那个模块 public.py 里列出一家一家的函数，每家排一个任务。"""

    run: str
    cron: str
    each: str | None = None
    lane: Lane = "slow"


@dataclass(frozen=True)
class Block:
    """往页面上挂的一块。页面只知道有哪些块，每块自己调自己的接口。"""

    page: str
    title: str
    url: str
    order: int = 50


@dataclass(frozen=True)
class Card:
    #: 文件夹名、数据库 schema 名、接口前缀，都是它
    name: str
    does: str
    #: 层号。只能用层号比自己小的，层号一样的互相不能用。新模块挑一个中间的数，不用改别人
    level: int
    tables: tuple[str, ...] = ()
    #: 直接用到谁：调它的 public.py，或者查它的 pub_ 视图
    needs: tuple[str, ...] = ()
    emits: Mapping[str, Event] = field(default_factory=dict)
    listens: Mapping[str, Do] = field(default_factory=dict)
    every: tuple[Every, ...] = ()
    #: 别的后台任务：自己排的，人点的
    tasks: tuple[Do, ...] = ()
    #: 哪些任务要一个做完才做下一个：{"check": "shop:{shop_id}:orders"}。大括号里是任务自己的参数
    locks: Mapping[str, str] = field(default_factory=dict)
    #: 每晚几点从头算一遍，做的是 jobs.py 里的 rebuild。听事件的模块必须有，各块错开
    rebuild: str | None = None
    #: 收件箱里哪一种归我写，写 public.py 里的函数名
    handles: Mapping[str, str] = field(default_factory=dict)
    blocks: tuple[Block, ...] = ()
    #: 下面三样是开放给别的模块的迁移的：能往里加一行的登记表，能 call 的过程，外键能指着的键。
    #: 键写成 "shops.shops (team_id, id)"，换了就是另一个键
    open_lists: tuple[str, ...] = ()
    open_calls: tuple[str, ...] = ()
    keys: tuple[str, ...] = ()
    #: 已经拆了：哪天、为什么。写了它，除了名字、做什么、层号，别的都空着，文件夹里也只留这一张。
    #: 留着是因为旧迁移、旧合同还认得这个名字
    gone: str = ""

    @property
    def timed(self) -> tuple[Every, ...]:
        """全部定时，每晚从头算一遍的也在里面。"""
        return (*self.every, *([Every("rebuild", self.rebuild)] if self.rebuild else []))

    @property
    def jobs(self) -> dict[str, Lane]:
        """jobs.py 里会排进队列的函数，和各走哪条道。"""
        every: list[Do | Every] = [*self.listens.values(), *self.timed, *self.tasks]
        return {d.run: d.lane for d in every}

    @property
    def keeps(self) -> set[str]:
        """关着时轮到了，要存下来的。"""
        return {d.run for d in (*self.listens.values(), *self.tasks) if d.off == "keep"}
