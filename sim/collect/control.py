"""采集自己调快慢。纯计算：不连网、不碰数据库、不看真的时间，所以能放进模拟里试。

一条线路（一个代理）一个总闸，不是每个采集进程各调各的。进程多开几个，只是多几双手，
总的快慢不变。

坏的分三样数，各有各的办法：
- 被拦（拦截页、验证码、检查页）：慢下来；过半就全停。
- 页面打开了，缺东西：多半是改版。减半试一次，没变好就回到原来的快慢，叫人。
- 超时、连不上：只减同时在路上的，不动每秒几页。
代理不让新建连接，归最下面的 Door 管。

一轮一轮地看：改过一次快慢，就只看改了以后发出去的那些请求；攒够了数再决定下一步。
同一次出事不会罚两遍。
"""

import math
from dataclasses import astuple, dataclass, field
from typing import Any

#: 每轮至少看这么多个结果，少了分不清是运气还是真出事
ENOUGH, PLENTY = 60, 400
#: 一轮最多攒五分钟，更早的丢掉。不然活少的时候，前面攒的好结果会把刚出的事冲淡
WINDOW, BIN = 300.0, 5.0
#: 比平时多坏 3 个百分点以上才算出事；多坏不到 2 个百分点才敢加，看得少的时候，
#: 还要有把握多坏不到 5 个
WORSE, FINE, FINE_AT_MOST = 0.03, 0.02, 0.05
#: 多坏了一成以上，里面被拦的不到四分之一，就是单单缺东西的那种，多半是改版，不是太快
ALONE, THIN_WORSE = 0.25, 0.10
SLOWER, MUCH_SLOWER = 0.7, 0.5
AWFUL = 0.20  # 比平时多坏两成，一次就减半
SETTLE = 10.0  # 刚慢下来那 10 秒的结果不算数：对方还记着你刚才有多快
USED = 0.7  # 给的快慢至少用到七成，才谈得上再加
FLOOR = 0.25  # 最慢四秒一个
#: 真的跑到多快，只看最近 15 秒。这 15 秒发出去不到 5 个，说不准，不拿它定上限
BRIEF, FEW = 15.0, 5
#: 加多少看两样：离上次出事的快慢有多近，这一轮看了多久。还不知道上限在哪，每 10 秒加一成半；
#: 知道了，九成以下每 10 秒加 8%，到了跟前只加 1%，过去了还没事加 4%，过去三成以上又是 8%。
#: 一次最多加四分之一。对方的反应会晚几十秒才看得到，加得再快就冲过头
NEW, FAR, CLOSE, BEYOND, AT_ONCE = 0.015, 0.008, 0.001, 0.004, 0.25
NEAR, PAST, CLEAR = 0.9, 1.05, 1.3
GAP = 4.0  # 一轮至少看几秒
CALM = 0.6  # 六成以下，算离得远
#: 一半以上都被拦，就当整条线路被拦，全停；停多久翻倍，最多四分钟
BROKEN, REST, REST_MOST = 0.5, 30.0, 240.0
#: 要多有把握才动手。每两秒看一次，看得多了总会碰上一次运气不好，所以比常用的 1.96 严
SURE, VERY_SURE = 2.6, 3.5
#: 停完先每秒一个放 10 个去看看。头三个全被拦，就不用再看了
PROBES, PROBE_RATE, HOPELESS = 10, 1.0, 3
#: 活很少的时候等不到攒够数：最近 10 个里 8 个被拦，就全停
LATEST, LATEST_BAD = 10, 0.8
#: “平时”至少按这么多算，填低了会把运气不好当成出事，不停地误减速；被拦的最多认到四成。
#: 平时就有三成五以上被拦的，不再往上加
BASE_LEAST, HOLD, BASE_MOST = 0.025, 0.35, 0.40
#: 刚装上不知道平时有多坏，先不动，看够这么多个再说；一上来就超过一成的不直接认，减半再看
LEARN, SUSPECT = 300, 0.10
#: 试一试是不是太快惹的：减到一半，等一分钟让对方忘掉，再看半分钟以上、够这么多个
TEST_WAIT, TEST_LOOK, TEST_ENOUGH = 60.0, 30.0, 150
#: 减半以后，多出来的坏页剩不到一半，就是太快惹的；还剩八成以上，才说和快慢无关。
#: 坏页不到两成的，认错了也伤得不重，不再细分
BETTER, SAME, MANY = 0.5, 0.8, 0.20
#: 连着两次，还没爬回上次出事的快慢就又出事：越慢越坏，不像是太快
FALLS = 2
#: 通了又被拦，算第二次全停：压在出事快慢的七成，当天不再往上碰，等人放开
DAY, LID = 86400.0, 0.7
#: 同时在路上的，一次减三成，最多减到一半。减完等 20 秒：超时的要 15 秒才知道
EASE, EASE_LEAST, EASE_WAIT = 0.7, 0.5, 20.0
#: 跑稳的快慢，连着看几分钟
STEADY = 30


@dataclass
class Tally:
    sent: int = 0  # 发出去几个，用来看给的份额用满没有
    good: int = 0
    bad: int = 0  # 被拦：拦截页、验证码、检查页
    late: int = 0  # 超时、连不上
    seconds: float = 0.0  # 好页面花的网络时间，不含解析
    thin: int = 0  # 页面打开了，缺东西

    @property
    def n(self) -> int:
        return self.good + self.bad + self.late + self.thin

    def add(self, other: "Tally", times: int = 1) -> None:
        self.sent += times * other.sent
        self.good += times * other.good
        self.bad += times * other.bad
        self.late += times * other.late
        self.seconds += times * other.seconds
        self.thin += times * other.thin


def bounds(bad: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """坏的比例大概在哪两个数之间（威尔逊区间）。数越少，两个数离得越远。"""
    if n == 0:
        return 0.0, 1.0
    p, zz = bad / n, z * z
    mid = (p + zz / (2 * n)) / (1 + zz / n)
    half = z * math.sqrt(p * (1 - p) / n + zz / (4 * n * n)) / (1 + zz / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def worse_than(base: float) -> float:
    """坏到多少才算出事。平时就坏得多的，起伏也大，要多坏一些才算。"""
    return base + max(WORSE, 0.35 * base)


@dataclass
class Trouble:
    """出事那一刻：多快，多坏，当时以为上限在哪；后来慢到多少还是坏。"""

    rate: float
    share: float
    ceiling: float = math.inf
    still: float = math.inf


@dataclass
class Gate:
    """一条线路的总闸。rate 是现在每秒放几个，in_flight 是同时最多几个在路上。

    整个对象存进数据库再读回来接着用，所以里面只放数、字、列表。
    """

    rate: float = 2.0
    most: float = 200.0  # 人定的上限：每秒几个
    state: str = "up"  # up 往上找，steady 慢慢加，closed 全停，probe 放几个试试
    epoch: int = 1  # 第几轮。派活时带上，交结果时带回来
    base: float | None = None  # 平时就有这么多被拦的。空是还不知道，先看着
    why: str = "刚装上，先看看平时有多坏"
    ceiling: float = math.inf  # 上次出事时的快慢，到这附近就小步加
    seen: Tally = field(default_factory=Tally)
    latency: float = 1.5
    since: float = 0.0  # 这一轮从几点开始看
    closed_until: float = 0.0
    deaf_until: float = 0.0  # 到这个点之前的结果不算
    rest: float = REST
    trouble: Trouble | None = None  # 最近一次出事，还没弄清是不是太快惹的
    testing: bool = False  # 正在减半试
    falls: int = 0  # 连着几次，还没回到上次出事的快慢就又出事
    last_ok: float = 2.0
    opened_at: float = -math.inf
    most_in_flight: float = math.inf  # 人定的上限：同时几个
    lid: float = math.inf  # 一天里第二次全停以后，自己给自己定的上限，等人放开
    base_thin: float = BASE_LEAST  # 平时就有这么多缺东西的
    base_late: float = BASE_LEAST  # 平时就有这么多超时的
    ease: float = 1.0  # 超时多了，同时在路上的打几折
    eased_at: float = 0.0
    waits: Tally = field(default_factory=Tally)  # 上次改了同时几个以后，超时的有多少
    flow: float = 0.0  # 最近 15 秒真的每秒发出去几个
    flow_at: float = 0.0
    fresh: Tally = field(default_factory=Tally)  # 刚报来、还没看的
    out: int = 0  # 刚报来的里面发出去几个，上一轮剩下的也算
    pages: int = 0  # 刚报来的里面真采到几页，上一轮剩下的也算
    minutes: list[list[float]] = field(default_factory=list)  # 最近半小时，每分钟真采到几页
    bins: list[list[Any]] = field(default_factory=list)  # 这一轮每五秒一格，好把太早的丢掉
    #: 人认可的平时。比它坏一倍，就叫人来看
    agreed: dict[str, float] = field(
        default_factory=lambda: dict.fromkeys(("bad", "thin", "late"), SUSPECT / 2)
    )

    def report(self, epoch: int, t: Tally) -> None:
        """采集进程交来的数。只有这一轮派出去的才用来做决定，上一轮剩下的不算。"""
        if t.good:
            self.latency += 0.2 * (t.seconds / t.good - self.latency)
        self.out += t.sent
        self.pages += t.good
        self.waits.add(t)
        if epoch == self.epoch:
            self.fresh.add(t)

    def decide(self, now: float) -> bool:
        """每两秒问一次。改了快慢返回 True。"""
        self._take(now)
        self.rate = min(self.rate, self.top)  # 人刚把上限改小，马上算数
        s = self.seen
        if self.state == "closed":
            return now >= self.closed_until and self._turn(
                now, PROBE_RATE, "probe", "停够了，放几个去看看"
            )
        if self.state == "probe":
            return self._probed(now)
        if bounds(s.bad, s.n, VERY_SURE)[0] > BROKEN or self._latest_bad(now):
            return self._blocked(now)
        self._loosen(now)
        if now < self.deaf_until:
            self._again(now)
            return False
        if self.base is None:
            return s.n >= LEARN and self._learned(now)
        if self.testing:
            seen = s.n >= TEST_ENOUGH and now - self.since >= TEST_LOOK
            return seen and self._tested(now, self.trouble)
        if s.n < ENOUGH or now - self.since < max(GAP, 2 * self.latency):
            return False
        both = s.bad + s.thin
        bad, more = s.bad / s.n - self.base, both / s.n - self.base - self.base_thin
        if self._up(s.bad, s.n, worse_than(self.base)) or self._up(
            both, s.n, worse_than(self.base + self.base_thin)
        ):
            return self._slow(now, both / s.n, alone=more > THIN_WORSE and bad < ALONE * more)
        # 离上次出事的快慢还远，这时坏的就是平时的，高低都学；
        # 靠近了，有把握更低才学，免得把跑过了头当成平时
        far = self.rate < CALM * self.ceiling < math.inf
        self.base = self._drift(self.base, s.bad, far, "bad")
        self.base_thin = self._drift(self.base_thin, s.thin, far, "thin")
        # 离上次出事的快慢还远，看着没事就敢加；快到了，要有把握才加
        fine = more < FINE and self.base <= HOLD
        enough = s.n >= PLENTY or now - self.since >= WINDOW  # 慢的线路攒不到 400 个，满五分钟也算
        sure = enough or bounds(both, s.n)[1] < self.base + self.base_thin + FINE_AT_MOST
        if fine and (sure or self.state == "up"):
            return self._fast(now)
        if not enough:
            return False
        if self.trouble:  # 减过一次，还是比平时差一点：也可能是“平时”记低了
            return self._test(now, self.trouble, self.trouble.rate / 2)
        return self._stay(now, "差不多到头了，先不动")

    # ---- 数数 ----

    def _take(self, now: float) -> None:
        """把刚报来的记上时间，太早的丢掉。"""
        self.flow = self.flow * math.exp((self.flow_at - now) / BRIEF) + self.out / BRIEF
        self.flow_at, self.out = now, 0
        self._count(now)
        self.seen.add(self.fresh)
        if self.fresh.n or self.fresh.sent:
            if not self.bins or now - self.bins[-1][0] >= BIN:
                self.bins.append([now, *astuple(Tally())])
            last = Tally(*self.bins[-1][1:])
            last.add(self.fresh)
            self.bins[-1][1:] = astuple(last)
        self.fresh = Tally()
        while self.bins and now - self.bins[0][0] > WINDOW:
            old = Tally(*self.bins.pop(0)[1:])
            # 还没学到平时、正在减半试的不丢，不然活少的线路永远攒不够
            if self.base is not None and not self.testing:
                self.seen.add(old, -1)

    def _count(self, now: float) -> None:
        """每分钟真采到几页，记最近半小时的。全停一回就从头记起，见 _close。"""
        if self.state not in ("closed", "probe"):
            minute = now // 60
            if not self.minutes or self.minutes[-1][0] != minute:
                self.minutes.append([minute, 0])
            self.minutes[-1][1] += self.pages
            while self.minutes[0][0] < minute - STEADY:
                self.minutes.pop(0)
        self.pages = 0

    def _latest_bad(self, now: float) -> bool:
        """活很少的时候用：最近 10 个来得比 15 秒还慢，里面 8 个被拦。"""
        n = bad = 0
        for at, *rest in reversed(self.bins):
            t = Tally(*rest)
            n, bad = n + t.n, bad + t.bad
            if n >= LATEST:
                return now - at > BRIEF and bad >= LATEST_BAD * n
        return False

    def _real(self) -> float | None:
        """最近真的跑到多快。从它往下减，不从许可的往下减：许可 50、只跑到 30，减到 35 等于没减。

        发得太少就说不准，是空。
        """
        return min(self.rate, max(FLOOR, self.flow)) if self.flow * BRIEF >= FEW else None

    @staticmethod
    def _up(some: int, n: int, worse: float) -> bool:
        return bounds(some, n, SURE)[0] > worse or (n >= PLENTY and some / n > worse)

    def _usual(self, some: int, z: float = 1.96) -> float:
        """这么多个里坏了这么几个，平时算多少。往高里认一点。"""
        return max(BASE_LEAST, bounds(some, self.seen.n, z)[1])

    def _drift(self, base: float, some: int, far: bool, kind: str) -> float:
        """平时有多坏，慢慢往现在的样子靠。往上最多到人认可的，再高要减半试过才认。"""
        n = self.seen.n
        if not far and bounds(some, n)[1] >= base:
            return base
        to = min(max(BASE_LEAST, some / n), max(base, self.agreed[kind]))
        return base + min(0.3, n / 2000) * (to - base)

    # ---- 变快、变慢 ----

    def _learned(self, now: float) -> bool:
        """头一回知道平时有多坏。超过一成的先不认：也许是起步就快了，或者别人正占着额度。"""
        s, self.base = self.seen, BASE_LEAST
        if max(s.bad, s.thin) > SUSPECT * s.n:
            first = Trouble(self._real() or self.rate, (s.bad + s.thin) / s.n)
            return self._test(now, first, first.rate / 2)
        self.base, self.base_thin = self._usual(s.bad, 1.0), self._usual(s.thin, 1.0)
        return self._fast(now)

    def _fast(self, now: float) -> bool:
        if self.flow < USED * self.rate:
            return self._stay(now, "给的份额没用满，加了也没用")
        self.trouble, self.last_ok = None, self.rate
        if self.rate >= self.top:
            return self._stay(now, "到上限了")
        at, state = self.rate / self.ceiling, "steady"
        if self.ceiling == math.inf:
            grow, state, why = NEW, "up", "没事，加一些"
        elif at < NEAR:
            grow, state, why = FAR, self.state, "没事，加一些"
        elif at < PAST:
            grow, why = CLOSE, "快到上次出事的地方，加一点点"
        else:
            grow = BEYOND if at < CLEAR else FAR
            why = "过了上次出事的地方还没事，再加一些"
        return self._turn(
            now, self.rate * (1 + min(AT_ONCE, grow * (now - self.since))), state, why
        )

    def _slow(self, now: float, share: float, alone: bool) -> bool:
        real, said = self._real(), self._said()
        first = Trouble(real or self.rate, share, self.ceiling)
        self.falls = self.falls + 1 if first.rate < NEAR * self.ceiling < math.inf else 0
        # 减过一次还是坏，只是缺东西的多了，或者越来越慢还接着坏：都不像是太快，试一次
        if self.trouble or alone or self.falls >= FALLS:
            was = self.trouble or first
            was.share, was.still = max(was.share, share), first.rate
            return self._test(now, was, was.rate / 2)
        self.trouble, self.ceiling, self.deaf_until = first, real or self.ceiling, now + SETTLE
        assert self.base is not None
        if share > self.base + self.base_thin + AWFUL:
            return self._turn(now, first.rate * MUCH_SLOWER, "steady", f"{said}，减一半")
        return self._turn(now, first.rate * SLOWER, "steady", f"{said}，慢三成")

    def _test(self, now: float, first: Trouble, half: float) -> bool:
        """减到一半，等一会儿再看：太快惹的，这时早该好了。"""
        self.trouble, self.testing, self.deaf_until = first, True, now + TEST_WAIT
        why = f"{self._said()}，减半试试是不是太快惹的"
        return self._turn(now, min(self.rate, half), "steady", why)

    def _tested(self, now: float, first: Trouble | None) -> bool:
        assert first
        assert self.base is not None
        self.testing, self.trouble = False, None
        s, usual = self.seen, self.base + self.base_thin
        share = (s.bad + s.thin) / s.n
        left = (share - usual) / max(0.01, first.share - usual)  # 多出来的那些坏的，还剩几成
        if left <= BETTER and share <= worse_than(usual):
            self.ceiling = min(self.ceiling, first.rate, first.still)
            # 慢下来看到的就是平时的。记低了的补上，最多补到人认可的
            self.base = max(self.base, min(s.bad / s.n, self.agreed["bad"]))
            self.base_thin = max(self.base_thin, min(s.thin / s.n, self.agreed["thin"]))
            return self._turn(now, self.rate, "steady", "慢了就好了，是太快惹的，慢慢加回去")
        if left <= BETTER or (share > MANY and not SAME <= left <= 1 / SAME):
            # 好了一些，还不够；或者反而更坏，是头一回看早了。都不敢说无关，再减一半
            back = self.rate if left < SAME else first.rate
            again = Trouble(back, share, first.ceiling, self.rate)
            return self._test(now, again, self.rate / 2)
        # 往高里认：认低了，过一会儿又当成出事，一路减到底
        self.base, self.base_thin = min(BASE_MOST, self._usual(s.bad)), self._usual(s.thin)
        self.falls = 0
        why = f"慢一半也有{self._said()}，和快慢无关"
        if s.bad > BASE_MOST * s.n:  # 四成以上被拦还全速跑，等于硬撞
            return self._turn(now, self.rate, "steady", f"{why}，停在现在的快慢，要人看")
        self.ceiling = first.ceiling
        return self._turn(now, first.rate, "up", f"{why}，回到原来的快慢，要人看")

    def _said(self) -> str:
        s = self.seen
        return f"被拦 {s.bad / s.n:.0%}、缺东西 {s.thin / s.n:.0%}"

    def _loosen(self, now: float) -> None:
        """超时比平时多，只减同时在路上的；好了一点点加回来。减到一半还是多，就和它无关。"""
        w = self.waits
        if now - self.eased_at < EASE_WAIT:
            self.waits = Tally()
            return
        if w.n < ENOUGH:
            return
        late = w.late / w.n
        if self._up(w.late, w.n, worse_than(self.base_late)):
            self.eased_at = now
            if self.ease > EASE_LEAST:
                self.ease = max(EASE_LEAST, self.ease * EASE)
            else:
                self.ease, self.base_late = 1.0, late
        elif w.n < PLENTY:
            return
        else:
            self.ease = min(1.0, self.ease + 0.1)
            if bounds(w.late, w.n)[1] < self.base_late:
                self.base_late += 0.3 * (max(BASE_LEAST, late) - self.base_late)
        self.waits = Tally()

    # ---- 全停 ----

    def _blocked(self, now: float) -> bool:
        # 整条都不通，说不清和快慢有没有关系。先当没关系，很快回到上次好的快慢；
        # 刚放开又不通，砍一半
        real, since_open = self._real(), now - self.opened_at
        if since_open < 600:
            self.last_ok = max(FLOOR, self.last_ok / 2)
        if since_open < DAY and real:  # 也许是碰一次线就封很久的那种，再去碰划不来
            self.lid = min(self.lid, max(FLOOR, LID * real))
        self.ceiling = self.last_ok
        return self._close(now, f"{self.seen.bad} 个被拦，共 {self.seen.n} 个")

    def _probed(self, now: float) -> bool:
        s = self.seen
        hopeless = s.bad == s.n >= HOPELESS
        if s.n < PROBES and not hopeless:
            return False
        if s.bad <= BROKEN * s.n:
            self.rest, self.opened_at = REST, now
            return self._turn(now, self.last_ok / 4, "up", "通了，从四分之一开始加")
        self.rest = min(REST_MOST, self.rest * 2)
        return self._close(now, "还是不通")

    def _close(self, now: float, why: str) -> bool:
        self.closed_until, self.testing, self.trouble = now + self.rest, False, None
        self.minutes = []
        return self._turn(now, 0.0, "closed", f"{why}，全停 {self.rest:.0f} 秒")

    def _turn(self, now: float, rate: float, state: str, why: str) -> bool:
        self.rate = 0.0 if state == "closed" else min(self.top, max(FLOOR, rate))
        self.state, self.why = state, why
        self.epoch += 1
        self._again(now)
        return True

    def _stay(self, now: float, why: str) -> bool:
        self.why = why
        self._again(now)
        return False

    def _again(self, now: float) -> None:
        self.seen, self.bins, self.since = Tally(), [], now

    # ---- 给别人看的 ----

    @property
    def steady(self) -> float | None:
        """跑稳的快慢：连着 30 分钟没有全停过，这 30 分钟平均每秒真采到几页。

        中间减过速没关系：碰得到真上限时，总闸每几分钟就去碰一次、退一次，等不来半小时不减速。
        不够 30 分钟、中间全停过、有哪一分钟没人报过数，都是空。没活的那几分钟算 0 页，
        所以活采完以后它一路往下掉。要留住它，放开期间每分钟抄一次，只往大里抄。
        """
        whole = self.minutes[:-1]  # 最后那一分钟还没过完
        return sum(n for _, n in whole) / (60 * STEADY) if len(whole) == STEADY else None

    @property
    def top(self) -> float:
        """每秒最多几个：人定的，和自己给自己定的，取小的。"""
        return min(self.most, self.lid)

    @property
    def in_flight(self) -> int:
        """同时最多几个在路上：快慢乘以一个来回的时间，留一半余量。人定的上限最大。"""
        need = max(4, math.ceil(self.rate * self.latency * 1.5 * self.ease))
        return int(min(self.most_in_flight, need))

    @property
    def alarm(self) -> str:
        """要人看的话，空是没有。好了自己会没；人看过、认了，用 accept。"""
        said = []
        if self.lid < math.inf:
            said.append(f"一天里全停了两次，压在每秒 {self.lid:.1f} 个以内，等人放开")
        if self.rest >= REST_MOST:
            said.append("停了几次再试，还是整条被拦")
        for share, kind, what in (
            (self.base or 0.0, "bad", "被拦"),
            (self.base_thin, "thin", "缺东西"),
            (self.base_late, "late", "超时"),
        ):
            if share > 2 * self.agreed[kind]:
                said.append(f"{share:.0%} {what}，和快慢无关")
        return "；".join(said)

    def accept(self) -> None:
        """人看过了：现在这样就算平时，自己定的上限也放开。"""
        self.lid = math.inf
        self.agreed = {
            "bad": self.base or BASE_LEAST,
            "thin": self.base_thin,
            "late": self.base_late,
        }


@dataclass
class Door:
    """新开连接单独一个闸。代理说“太快了”，只减这个，不减看页面的快慢。"""

    rate: float = 2.0  # 每秒新开几条
    most: float = 4.0  # 代理给每秒 5 条的话，只用八成
    _tried: int = 0
    _refused: int = 0
    _at: float = 0.0
    _cut_at: float = -99.0

    def report(self, now: float, tried: int, refused: int) -> None:
        gap, self._at = now - self._at, now
        self._tried, self._refused = self._tried + tried, self._refused + refused
        if self._tried < 20 and self._refused < 3:
            self.rate += 0.02 * gap
        else:
            # 被拒几乎不花什么，一成以内不管。五秒里最多减一次：几个进程会一前一后报同一阵拒绝
            if self._refused > 0.1 * self._tried and now - self._cut_at >= 5:
                self.rate, self._cut_at = max(0.2, self.rate * 0.8), now
            self._tried = self._refused = 0
        self.rate = min(self.most, self.rate)  # 人定的上限最大


def share(rate: float, wants: dict[str, float]) -> dict[str, float]:
    """把总的快慢分给几个进程：先均分，用不完的让给还想要的。加起来不超过总数。"""
    given = dict.fromkeys(wants, 0.0)
    left, open_ = rate, {k for k, v in wants.items() if v > 0}
    while open_ and left > 1e-6:
        each = left / len(open_)
        for k in sorted(open_):
            more = min(each, wants[k] - given[k])
            given[k] += more
            left -= more
        open_ = {k for k in open_ if wants[k] - given[k] > 1e-9}
    return given


def hand_out(
    gate: Gate, door: Door, wants: dict[str, float]
) -> dict[str, tuple[float, float, int]]:
    """三个量一起分：每个进程每秒几页、每秒几条新连接、同时几个。加起来都不超过总数。

    “同时几个”不够每人一个的时候，只让其中几个进程干活。光给快慢、不给位子，那一份就浪费了。
    """
    busy = sorted(wants, key=lambda k: (-wants[k], k))[: gate.in_flight]
    rates = share(gate.rate, {k: wants[k] for k in busy})
    spare, whole = gate.in_flight - len(busy), sum(rates.values())
    seats = {k: 1 + int(spare * (v / whole if whole else 1 / len(busy))) for k, v in rates.items()}
    for k in busy[: gate.in_flight - sum(seats.values())]:  # 除不尽的零头
        seats[k] += 1
    idle = dict.fromkeys(wants, (0.0, 0.0, 0))
    return idle | {k: (rates[k], door.rate / len(busy), seats[k]) for k in busy}
