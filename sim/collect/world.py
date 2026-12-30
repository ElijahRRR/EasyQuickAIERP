"""假的亚马逊和假的代理。

真的限额是多少、怎么变，没有人知道，所以这里不是真亚马逊的复制品。它给调速程序一个
“有上限、上限会变、会拦、会给残缺页、代理会拒绝”的环境，看它会不会自己找到上限、
出事会不会马上慢下来、好了会不会回来。

和旧仓库记过的真实情况比，对得上两样，对不上两样，还有没试过的，逐样写在
docs/plan/17-simulation.md 第一节和 tests/test_sim_collect.py。所以它只用来比两种办法
出事时怎么反应，不用来估真的能采多少。
"""

import heapq
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field

from sim.collect.clock import Clock

type When = Callable[[float], float]


def flat(v: float) -> When:
    return lambda _t: v


@dataclass
class Setting:
    """环境怎么变。带 When 的是“第几秒 -> 数”。"""

    capacity: When = flat(40)  # 每秒受得了多少个请求，超过就开始拦
    memory: float = 10.0  # 按最近多少秒的快慢来看你
    base_hard: When = flat(0.01)  # 不超也会被拦的
    base_soft: When = flat(0.02)  # 不超也会给残缺页的
    base_timeout: When = flat(0.01)
    latency: When = flat(2.8)  # 一页的中位数，秒。假设值
    connects: When = flat(5)  # 代理每秒最多新开几条连接。假设值，真的要问代理商
    others: When = flat(0)  # 同一个代理上别的程序每秒多少个（旧采集器）
    work: When | None = None  # 每秒来几个要采的。空是永远有活
    ban_over: float = math.inf  # 超过上限几倍就整条线路封掉。0.1 是超一成
    ban: float = 600.0  # 一封封多少秒
    variant: float = 0.08  # 打开的是别的规格，约 8%
    gone: float = 0.02  # 亚马逊上没有的
    extra: float = 0.2  # 一页看不全、要多开一页的。猜的
    # 首页回 202 质询的，约七成。照旧采集器出过的那次事倒推的
    home_202: float = 0.72
    dirty: float = 0.02  # 出口本来就脏的
    life: float = 60  # 一条连接平均跑几页就断。没量过，接真代理第一天要量


@dataclass
class Product:
    """要采的一个商品。是不是别的规格、下没下架，是它自己的事，换会话也没用。"""

    kind: str  # ok gone variant
    pages: int  # 要开几页才看得全


@dataclass
class Exit:
    """一条连接，出口固定。断了换新的，出口也就换了。"""

    dirty: bool
    left: int
    burnt: bool = False


@dataclass
class Reply:
    kind: str  # ok gone variant hard soft timeout refused challenge
    seconds: float
    exit: Exit | None = None


@dataclass
class Counts:
    ok: int = 0
    gone: int = 0
    variant: int = 0
    hard: int = 0
    soft: int = 0
    timeout: int = 0
    more: int = 0  # 同一个商品的头一页，后面还有一页
    setup: int = 0  # 建会话花掉的请求
    refused: int = 0
    opened: int = 0

    @property
    def answered(self) -> int:
        """有了答案的：采到了、下架了、打开的是别的规格。这三样再采一遍也一样。"""
        return self.ok + self.gone + self.variant

    @property
    def wasted(self) -> int:
        return self.hard + self.soft + self.timeout

    @property
    def sent(self) -> int:
        """一共发出去几个请求，建会话的也算。"""
        return self.answered + self.more + self.wasted + self.setup


@dataclass
class World:
    clock: Clock
    setting: Setting
    rng: random.Random
    total: Counts = field(default_factory=Counts)
    by_minute: dict[int, Counts] = field(default_factory=dict)
    _rate: float = 0.0
    _at: float = 0.0
    _tokens: float = 5.0
    _tokens_at: float = 0.0
    _work: float = 0.0
    _work_at: float = 0.0
    _banned_until: float = -1.0
    beside: "World | None" = None  # 走同一个代理的另一家。亚马逊把两家的快慢加起来看
    most_at_once: int = 0  # 同时在路上的请求，最多的那一刻是几个
    _ends: list[float] = field(default_factory=list)

    def rate(self) -> float:
        """最近每秒几个。"""
        return self._rate * math.exp(-(self.clock.now - self._at) / self.setting.memory)

    def _over(self) -> float:
        """又来了一个请求，超过上限多少倍。0.5 是超了一半。"""
        s, now = self.setting, self.clock.now
        self._rate, self._at = self.rate() + 1 / s.memory, now
        theirs = s.others(now) + (self.beside.rate() if self.beside else 0.0)
        over = max(0.0, (self._rate + theirs) / max(s.capacity(now), 0.01) - 1)
        if over > s.ban_over:
            self._banned_until = now + s.ban
        return over

    def _took(self, seconds: float) -> None:
        now = self.clock.now
        while self._ends and self._ends[0] <= now:
            heapq.heappop(self._ends)
        heapq.heappush(self._ends, now + seconds)
        self.most_at_once = max(self.most_at_once, len(self._ends))

    def product(self) -> Product | None:
        """下一个要采的。没活了是空。"""
        s, now = self.setting, self.clock.now
        if s.work:
            # 攒着没采的最多算一分钟的量，不然前面活多，后面“活少”就少不下来
            self._work += (now - self._work_at) * s.work(now)
            self._work = min(self._work, max(1.0, 60 * s.work(now)))
            self._work_at = now
            if self._work < 1:
                return None
            self._work -= 1
        y = self.rng.random()
        kind = "variant" if y < s.variant else "gone" if y < s.variant + s.gone else "ok"
        return Product(kind, 2 if kind == "ok" and self.rng.random() < s.extra else 1)

    def connect(self) -> Reply:
        """新开一条连接。超过代理每秒的上限就被拒。"""
        now, most = self.clock.now, self.setting.connects(self.clock.now)
        self._tokens = min(max(most, 1.0), self._tokens + (now - self._tokens_at) * most)
        self._tokens_at = now
        if self._tokens < 1:
            self._note("refused")
            return Reply("refused", 0.3)
        self._tokens -= 1
        self._note("opened")
        dirty = self.rng.random() < self.setting.dirty
        left = 3 + int(self.rng.expovariate(1 / self.setting.life))
        return Reply("ok", 0.4 + self.rng.random() * 0.3, Exit(dirty, left))

    def home(self) -> Reply:
        """建会话时要的首页、换邮编。也算请求，也占亚马逊那边的额度。"""
        self._over()
        self._note("setup")
        kind = "challenge" if self.rng.random() < self.setting.home_202 else "ok"
        seconds = 0.6 + self.rng.random() * 0.6
        self._took(seconds)
        return Reply(kind, seconds)

    def page(self, via: Exit, product: Product) -> Reply:
        """要这个商品的一页。"""
        s, now, over = self.setting, self.clock.now, self._over()
        via.left -= 1
        # 刚被拦过的会话、本来就脏的出口，接着用多半还是被拦
        spoiled = via.burnt or via.dirty
        hard = 0.8 if spoiled else min(0.95, s.base_hard(now) + 0.5 * over)
        if now < self._banned_until:
            hard = 0.95
        soft = min(0.95 - hard, s.base_soft(now) + 0.4 * over) if hard < 0.95 else 0.0
        late = s.base_timeout(now) + min(0.2, 0.05 * over)
        seconds = self.rng.lognormvariate(math.log(s.latency(now) * (1 + 0.5 * over)), 0.35)
        x = self.rng.random()
        if x < late or seconds > 15:
            kind, seconds = "timeout", 15.0
        elif x < late + hard:
            kind, via.burnt = "hard", True
            seconds *= 0.4
        elif x < late + hard + soft:
            kind = "soft"
        else:
            kind = product.kind
            product.pages -= 1
        if kind in ("ok", "gone", "variant") and product.pages > 0:
            self._note("more")
        else:
            self._note(kind)
        self._took(seconds)
        return Reply(kind, seconds, via)

    def _note(self, kind: str) -> None:
        minute = self.by_minute.setdefault(int(self.clock.now // 60), Counts())
        for c in (self.total, minute):
            setattr(c, kind, getattr(c, kind) + 1)
