"""采集调快慢：先看旧采集器在模拟里跑出来的数和真实记录差多少，再拿同一个环境量新办法。

真实记录来自旧仓库的说明和改动记录，我们自己没有重跑。对得上两样，对不上两样，
所以模拟只用来比两种办法出事时怎么反应，不用来估真的能采多少。见 docs/plan/17-simulation.md。
"""

import asyncio
import json
import math
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from itertools import pairwise

import pytest

from sim.collect import clock, fleet, scenes
from sim.collect.control import FLOOR, STEADY, Door, Gate, Tally, bounds, hand_out, share
from sim.collect.old import fleet as old
from sim.collect.world import Counts, Setting, World, flat


def _old(workers: int, era: old.Era, minutes: int = 8) -> tuple[float, float]:
    """旧采集器跑几分钟：每分钟几个答案、每秒想新开几条连接。头两分钟是起步，不算。"""
    c = clock.Clock()
    world = World(c, Setting(capacity=flat(400)), random.Random(1))
    random.seed(1)

    async def main() -> None:
        jobs = old.fleet(world, workers, scenes.PARSE, era)
        await asyncio.sleep(minutes * 60)
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    clock.run(c, main())
    late = [world.by_minute.get(m, Counts()) for m in range(2, minutes)]
    n = len(late)
    return sum(m.answered for m in late) / n, sum(m.opened + m.refused for m in late) / n / 60


class TestMatchesTheRecords:
    def test_six_workers_stay_at_the_floor(self) -> None:
        """真的六个进程、一直停在 16 并发时的快慢，和模拟里差不到一成。"""
        good, _ = _old(6, old.Era())
        assert 1200 <= good <= 1600

    def test_one_worker_is_held_by_the_processor(self) -> None:
        """真的一个进程开到 32 并发也快不起来，卡在解析。模拟里约慢两成。"""
        good, _ = _old(1, old.Era(at_least=32))
        assert 350 <= good <= 550


class TestKnownToDiffer:
    """假环境和真的对不上的两样。差多少写死在这里，谁把环境改准了，这里会红。"""

    def test_strict_home_check(self) -> None:
        """真的首页回 202 就当失败，起步拖得很久，之后约是平时的八成半。模拟里一直只有两成。"""
        good, _ = _old(6, old.Era(strict_home=True))
        normal, _ = _old(6, old.Era())
        assert 0.1 < good / normal < 0.35

    def test_new_session_for_every_variant(self) -> None:
        """真的打开的是别的规格就换会话，新连接的额度打光，几乎停了。模拟里只慢两成。"""
        good, connects = _old(6, old.Era(turn_on_variant=True))
        normal, calm = _old(6, old.Era())
        assert connects >= 4.5 > 2 * calm  # 额度确实打满了
        assert 0.7 < good / normal < 0.9


@pytest.fixture(scope="module")
def new() -> dict[str, scenes.Score]:
    names = list(scenes.SCENES)
    with ProcessPoolExecutor(4) as pool:
        return dict(
            zip(names, pool.map(scenes._job, [(n, "新", 0, 12) for n in names]), strict=True)
        )


class TestNewPaceInEveryScene:
    def test_uses_most_of_what_is_allowed(self, new: dict[str, scenes.Score]) -> None:
        # 每秒 40 个请求，扣掉建会话和多开的那一页，最多约 1,900 个答案
        assert new["平稳"].good > 1250
        assert new["平稳"].waste < 9
        assert new["平稳"].top < 1.15

    def test_low_limit_is_found_not_fought(self, new: dict[str, scenes.Score]) -> None:
        assert new["上限低"].good > 400
        assert new["上限低"].waste < 12  # 旧的在这里是一万多

    @pytest.mark.parametrize("name", ["突然变严", "和旧采集器共用"])
    def test_sudden_limit(self, new: dict[str, scenes.Score], name: str) -> None:
        s = new[name]
        assert s.watch_good > 250  # 出事那段照样在采，没有停死
        assert s.watch_waste < 120
        assert s.back <= 15

    def test_full_block_stops_and_comes_back(self, new: dict[str, scenes.Score]) -> None:
        s = new["全部被拦"]
        assert s.watch_waste < 40  # 十分钟里平均每分钟不到 40 个在试
        assert s.back <= 10

    @pytest.mark.parametrize("name", ["代理变脏", "残缺页"])
    def test_badness_that_is_not_about_speed(self, new: dict[str, scenes.Score], name: str) -> None:
        assert new[name].watch_good > 700  # 慢下来没用，就不再慢，照常跑并叫人来看

    def test_slow_proxy_and_few_connections(self, new: dict[str, scenes.Score]) -> None:
        assert new["代理变慢"].watch_good > 900
        assert new["连接变少"].watch_good > 500

    def test_dead_workers_do_not_matter(self, new: dict[str, scenes.Score]) -> None:
        assert new["死掉三分之一"].watch_good > 1200

    def test_stops_when_center_is_gone(self, new: dict[str, scenes.Score]) -> None:
        s = new["总闸断线"]
        assert s.watch_good < 200  # 只有断线前领到的份额那十几秒
        assert s.back <= 2

    @pytest.mark.parametrize("name", ["残缺四成五", "残缺六成", "残缺九成八"])
    def test_page_redesign_does_not_stop_the_line(
        self, new: dict[str, scenes.Score], name: str
    ) -> None:
        """缺东西的再多也不减速、不全停：原速采，看得到的照存，叫人来看。"""
        s = new[name]
        ok = {"残缺四成五": 500, "残缺六成": 250, "残缺九成八": 10}[name]  # 平时约 1,480
        assert s.watch_good > ok
        assert s.called
        assert s.back <= 3

    def test_half_blocked_whatever_the_speed(self, new: dict[str, scenes.Score]) -> None:
        """一半被拦还全速跑等于硬撞：停在慢的那一档，叫人，好了自己回来。"""
        s = new["四成五被拦"]
        assert 70 < s.watch_good < 500
        assert s.called

    def test_quiet_night_then_a_flood(self, new: dict[str, scenes.Score]) -> None:
        """夜里空等的时间不算进“真的跑到多快”。不然早上碰一次拦，就直接掉到最慢。"""
        assert new["夜里少早上多"].watch_good > 250  # 上限每秒 10，一分钟最多约 470
        assert new["夜里少早上多"].watch_waste < 90

    def test_full_block_is_noticed_when_there_is_little_work(
        self, new: dict[str, scenes.Score]
    ) -> None:
        s = new["一直很少又全被拦"]
        assert s.watch_waste * 30 < 80  # 半小时一共
        assert s.called
        assert s.back <= 5

    def test_long_ban_is_not_provoked_all_day(self, new: dict[str, scenes.Score]) -> None:
        """碰一次线封十分钟：第二次以后就不再去碰，后一小时照常采，等人放开。"""
        s = new["超一成就长封"]
        assert s.watch_good > 700
        assert s.watch_waste < 70
        assert s.called

    @pytest.mark.parametrize(("name", "good"), [("上限三", 90), ("上限一", 20)])
    def test_very_low_limit(self, new: dict[str, scenes.Score], name: str, good: int) -> None:
        """上限比起步还低，也不把“正在被拦”当成平时。"""
        assert new[name].good > good
        assert new[name].waste < 40

    @pytest.mark.parametrize("seed", [1004, 1009, 1015, 1026, 1028, 1036])
    def test_worlds_that_went_wrong_before(self, seed: int) -> None:
        """这几个随便造的环境出过毛病，留着防止再犯。报成绩不用它们，用没看过的编号。"""
        r = scenes.play_any("新", seed)
        assert 0.6 < r.used < 1.1
        assert r.waste < 25
        assert r.top < 2

    def test_none_of_the_three_limits_is_crossed(self) -> None:
        """每秒几页、每秒几条新连接、同时几个：人定的是多少，几个进程加起来就不超过多少。"""
        c = clock.Clock()
        world = World(c, Setting(), random.Random(2))
        center = fleet.Center(c, Gate(rate=4, most=1.5, most_in_flight=2), Door(rate=2, most=0.1))

        async def main() -> None:
            jobs = fleet.fleet(center, world, 6, scenes.PARSE)
            await asyncio.sleep(1200)
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

        clock.run(c, main())
        assert world.most_at_once <= 2
        assert world.total.opened <= 0.1 * 1200 * 1.1
        assert 100 < world.total.sent <= 1.5 * 1200

    def test_steady_speed_is_measured_even_at_the_real_limit(self) -> None:
        """亚马逊受不了那么快，隔几分钟就碰一次、退一次，也量得出“跑稳的快慢”。

        等“半小时没减过速”是等不来的：这一场里最长的一段也只有几分钟。
        """
        c = clock.Clock()
        world = World(c, Setting(capacity=flat(20)), random.Random(1))
        center = fleet.Center(c, Gate(rate=5, most=200))
        told: dict[int, float | None] = {}

        async def main() -> None:
            jobs = fleet.fleet(center, world, 6, scenes.PARSE)
            for minute in (25, 35, 45):
                await asyncio.sleep(minute * 60 - c.now)
                told[minute] = center.gate.steady
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

        clock.run(c, main())
        slowed = [0.0, *(at for at, *_, why in center.log if "慢三成" in why or "减" in why), c.now]
        assert len(slowed) > 12
        assert max(b - a for a, b in pairwise(slowed)) < 10 * 60
        assert told[25] is None  # 还不够半小时
        for minute in (35, 45):  # 和假亚马逊自己记的一样，也没有跑过它受得了的
            seen = [world.by_minute[m] for m in range(minute - STEADY, minute)]
            real = sum(m.answered + m.more for m in seen) / STEADY / 60
            assert told[minute] == pytest.approx(real, rel=0.03)
            assert 0.6 * 20 < real < 20

    def test_more_workers_do_not_send_more(self) -> None:
        few, many = (scenes.play("上限低", "新", 1, cores=n) for n in (6, 48))
        assert many.waste < 12
        assert 0.8 < many.good / few.good < 1.25


class TestGate:
    @staticmethod
    def feed(
        gate: Gate,
        now: float,
        n: int,
        bad: int = 0,
        *,
        thin: int = 0,
        late: int = 0,
        epoch: int | None = None,
    ) -> bool:
        """这时候报来 n 个。就当前 15 秒也一直是这么快。"""
        gate.flow, gate.flow_at = gate.rate, now
        good = n - bad - thin - late
        gate.report(epoch or gate.epoch, Tally(0, good, bad, late, good * 1.5, thin))
        return gate.decide(now)

    def test_results_of_an_earlier_round_do_not_count(self) -> None:
        g = Gate(rate=20, base=0.05)
        assert self.feed(g, 10, 200, 60)
        slower, epoch = g.rate, g.epoch
        assert slower == 10
        for t in range(25, 60, 2):  # 降之前发出去的，陆续回来，还是一样坏
            self.feed(g, t, 50, 15, epoch=epoch - 1)
        assert g.rate == slower
        assert g.epoch == epoch

    def test_a_little_bad_luck_is_not_an_accident(self) -> None:
        g = Gate(rate=20, base=0.05)
        self.feed(g, 10, 60, 5)
        assert g.rate >= 20

    def test_first_learns_what_is_normal_here(self) -> None:
        g = Gate(rate=2)
        assert not self.feed(g, 100, 200, 12)  # 还没看够，不动
        assert self.feed(g, 150, 200, 12)
        assert g.base == pytest.approx(0.073, abs=0.002)  # 平时有百分之六，往高里认一点
        assert g.rate == 2.5
        assert not g.alarm

    def test_a_dirty_start_is_not_taken_for_normal(self) -> None:
        """一上来就两成被拦，先减半再看：好了是太快惹的；不变才认，并叫人。"""
        for bad_when_slow, rate, alarm in ((30, 2, True), (4, 1, False)):
            g = Gate(rate=2)
            self.feed(g, 150, 300, 60)
            assert (g.testing, g.rate) == (True, 1)
            g.decide(200)
            self.feed(g, 400, 150, bad_when_slow)
            assert (g.testing, g.rate, bool(g.alarm)) == (False, rate, alarm)

    def test_half_speed_tells_whether_it_was_the_speed(self) -> None:
        for bad_when_slow, rate, alarm in ((50, 20, True), (12, 10, False)):
            g = Gate(rate=20, base=0.05)
            self.feed(g, 10, 200, 50)
            self.feed(g, 30, 200, 50)  # 减过一次还是一样坏
            assert g.testing
            assert g.rate == 10
            g.decide(80)  # 等对方忘掉刚才有多快，这段时间的不算
            assert not self.feed(g, 100, 100, bad_when_slow // 2)
            self.feed(g, 121, 100, bad_when_slow // 2)
            assert not g.testing
            assert g.rate == pytest.approx(rate, rel=0.01)  # 一样坏就不是太快惹的，回到原来的快慢
            assert bool(g.alarm) == alarm

    def test_better_but_still_bad_is_not_the_speed(self) -> None:
        """平时一成二坏，头一阵碰巧坏了四分之一。减半以后看着好了一大半，其实只是那一阵过去了。"""
        g = Gate(rate=20, base=0.025)
        self.feed(g, 10, 200, 50)
        self.feed(g, 30, 200, 50)
        g.decide(80)
        self.feed(g, 121, 400, 44)
        assert (g.testing, g.rate) == (True, 5)  # 还比平时坏，再减一半看
        g.decide(200)
        self.feed(g, 240, 400, 44)
        assert (g.testing, g.rate) == (False, 10)
        assert "和快慢无关" in g.alarm

    def test_missing_pieces_never_close_the_line(self) -> None:
        """九成八的页面缺东西：减半试一次，没变好就回到原来的快慢，叫人。"""
        g = Gate(rate=20, base=0.03)
        self.feed(g, 10, 200, 2, thin=196)
        assert (g.testing, g.rate) == (True, 10)
        g.decide(60)
        self.feed(g, 100, 300, 3, thin=294)
        assert (g.testing, g.rate, g.state) == (False, 20, "up")
        assert "缺东西" in g.alarm
        for t in range(110, 400, 10):  # 好了，自己不叫了
            self.feed(g, t, 400, 4, thin=8)
        assert not g.alarm

    def test_half_blocked_at_half_speed_stays_slow(self) -> None:
        g = Gate(rate=20, base=0.03)
        self.feed(g, 10, 200, 90)
        self.feed(g, 30, 200, 90)
        g.decide(80)
        self.feed(g, 121, 400, 180)
        assert (g.testing, g.rate) == (False, 10)
        assert g.alarm
        for t in range(130, 400, 10):
            self.feed(g, t, 400, 180)
        assert g.rate == 10

    def test_slowest_and_still_bad_calls_someone(self) -> None:
        g, t = Gate(rate=FLOOR, base=0.03), 0.0
        while not g.alarm and t < 3600:
            t += 60
            self.feed(g, t, 100, 25)
        assert "和快慢无关" in g.alarm
        assert g.rate == FLOOR

    def test_slower_and_slower_but_no_better(self) -> None:
        """平时记低了，会以为一直在出事，一路减到底。连着两次就停下来量一次。"""
        g, t, rng = Gate(rate=40, base=0.05, ceiling=42), 0.0, random.Random(5)
        for _ in range(360):
            t += 5
            n = int(5 * g.rate)
            self.feed(g, t, n, sum(rng.random() < 0.135 for _ in range(n)))
        assert g.rate > 25

    def test_timeouts_only_change_how_many_at_once(self) -> None:
        g = Gate(rate=20, base=0.05, latency=2.0)
        before = g.in_flight
        self.feed(g, 30, 200, late=50)
        assert g.rate >= 20
        assert g.in_flight <= 0.7 * before * g.rate / 20 + 1
        for t in range(60, 300, 25):  # 减到一半也没少，就和同时几个无关，放回来，叫人
            self.feed(g, t, 200, late=50)
        assert g.ease == 1
        assert "超时" in g.alarm

    def test_a_silent_quarter_minute_says_nothing_about_speed(self) -> None:
        """15 秒一个都没发，不知道真的跑到多快：只按比例慢，不拿它定上限。"""
        g = Gate(rate=40, base=0.05)
        g.report(1, Tally(0, 70, 30))
        assert g.decide(50)
        assert g.rate == 20
        assert g.ceiling == math.inf
        for t in range(60, 400, 10):
            g.decide(t)  # 不能除以零

    def test_old_good_results_do_not_hide_a_block(self) -> None:
        """每分钟只有 3 个活。之前攒的好结果再多，十几个里八九成被拦也要停。"""
        g, t = Gate(rate=40, base=0.05), 0.0
        for _ in range(60):
            t += 20
            self.feed(g, t, 1)
        for _ in range(10):
            t += 20
            if self.feed(g, t, 1, 1):
                break
        assert g.state == "closed"

    def test_closed_means_closed(self) -> None:
        g = Gate(rate=20)
        self.feed(g, 10, 30, 29)
        assert (g.state, g.rate) == ("closed", 0)
        assert not g.decide(39)
        assert g.decide(41)
        assert g.state == "probe"

    def test_rest_gets_longer_but_not_forever(self) -> None:
        g, now, rests = Gate(rate=20), 10.0, []
        self.feed(g, now, 30, 29)
        for _ in range(6):
            rests.append(g.closed_until - now)
            now = g.closed_until
            g.decide(now)
            now += 10
            self.feed(g, now, 3, 3)  # 头三个全被拦，就不用再看了
        assert rests == [30, 60, 120, 240, 240, 240]
        assert g.alarm
        assert g.lid == math.inf  # 一次都没通过，还算同一次

    def test_steady_speed_starts_over_after_a_full_stop(self) -> None:
        """全停过、有几分钟没人报过数，前面的都不算，要再连着跑满半小时。减过速没关系。"""
        g, now = Gate(rate=10, base=0.05), 0.0

        def minutes(n: int, bad: int = 6) -> None:
            nonlocal now
            for _ in range(n):
                now += 60
                self.feed(g, now, 600, bad)

        minutes(20)
        minutes(1, bad=200)  # 慢下来一回
        minutes(9)
        assert g.steady is None
        minutes(1)
        assert g.steady == pytest.approx((29 * 594 + 400) / 1800)
        now += 180  # 三分钟一个报数的都没有
        minutes(5)
        assert g.steady is None
        minutes(30)
        assert g.steady
        minutes(1, bad=590)
        assert (g.state, g.steady) == ("closed", None)
        now = g.closed_until
        g.decide(now)
        self.feed(g, now + 10, 10)
        assert g.state == "up"
        minutes(30)
        assert g.steady is None
        minutes(1)
        assert g.steady

    def test_second_stop_of_the_day_waits_for_a_person(self) -> None:
        """通了以后又被拦，才算第二次：压在出事快慢的七成，人放开了才再往上碰。"""
        g = Gate(rate=20, base=0.05, last_ok=20)
        self.feed(g, 10, 30, 29)
        g.decide(40)
        self.feed(g, 50, 10)
        assert g.rate == 5
        self.feed(g, 60, 30, 29)
        assert g.lid == pytest.approx(3.5)
        now = g.closed_until
        g.decide(now)
        self.feed(g, now + 10, 10)
        for t in range(1, 100):
            self.feed(g, now + 10 + 10 * t, 400, 4)
        assert g.rate == pytest.approx(3.5)
        assert g.alarm
        g.accept()
        assert not g.alarm
        for t in range(100, 120):
            self.feed(g, now + 10 + 10 * t, 400, 4)
        assert g.rate > 3.5

    def test_never_above_what_a_person_set(self) -> None:
        g, now = Gate(rate=4, most=10, most_in_flight=8), 0.0
        for _ in range(50):
            now += 10
            self.feed(g, now, 400, 4)
            assert g.rate <= 10
            assert g.in_flight <= 8
        g.most, g.most_in_flight = 0.1, 2  # 比程序自己的下限还低，也照人说的
        g.decide(now + 1)
        assert (g.rate, g.in_flight) == (0.1, 2)

    def test_does_not_speed_up_when_the_share_is_not_used(self) -> None:
        g = Gate(rate=20, base=0.05)
        g.report(1, Tally(sent=100, good=100))
        g.decide(100)  # 给了每秒 20，只跑了每秒几个
        assert g.rate == 20

    def test_can_be_stored_and_picked_up_again(self) -> None:
        """总闸存进数据库再读回来接着用，里面只能放数、字、列表。"""
        g = Gate(rate=20, base=0.05)
        self.feed(g, 10, 200, 60)
        self.feed(g, 25, 50, 15)
        kept = json.loads(json.dumps(asdict(g)))
        assert kept["bins"] == g.bins != []
        assert kept == json.loads(json.dumps(asdict(Gate(**asdict(g)))))


class TestDoor:
    def test_one_burst_of_refusals_is_one_step_down(self) -> None:
        d = Door(rate=4)
        for t in range(0, 4):  # 几个进程一前一后报同一阵拒绝
            d.report(100 + t, 5, 3)
        assert d.rate == pytest.approx(3.2)

    def test_keeps_going_down_while_it_is_refused(self) -> None:
        d = Door(rate=4)
        for t in range(100, 130, 2):
            d.report(t, 5, 3)
        assert d.rate < 1.5

    def test_a_few_refusals_are_cheap(self) -> None:
        d = Door(rate=4)
        for t in range(100, 160, 2):
            d.report(t, 20, 1)
        assert d.rate == 4

    def test_comes_back_slowly_and_not_past_the_top(self) -> None:
        d = Door(rate=4)
        d.report(100, 5, 3)
        d.report(110, 5, 0)
        assert 3.2 < d.rate < 3.6
        for t in range(120, 400, 2):
            d.report(t, 1, 0)
        assert d.rate == d.most

    def test_never_above_what_a_person_set(self) -> None:
        d = Door(rate=2, most=0.1)  # 比程序自己的下限还低，也照人说的
        for t in range(100, 160, 2):
            d.report(t, 5, 3)
            assert d.rate <= 0.1


class TestShare:
    @pytest.mark.parametrize(
        ("rate", "wants", "want"),
        [
            (9, {"a": 9, "b": 9, "c": 9}, {"a": 3, "b": 3, "c": 3}),
            (9, {"a": 1, "b": 9, "c": 9}, {"a": 1, "b": 4, "c": 4}),
            (9, {"a": 1, "b": 2}, {"a": 1, "b": 2}),
            (0, {"a": 1}, {"a": 0}),
        ],
    )
    def test_split(self, rate: float, wants: dict[str, float], want: dict[str, float]) -> None:
        assert share(rate, wants) == pytest.approx(want)

    @pytest.mark.parametrize(
        ("at_once", "wants", "seats"),
        [
            (8, {"a": 9, "b": 9, "c": 9}, {"a": 3, "b": 3, "c": 2}),
            (2, {"a": 9, "b": 9, "c": 9}, {"a": 1, "b": 1, "c": 0}),  # 每人最少给一个，就超了
            (4, {"a": 1, "b": 9}, {"a": 1, "b": 3}),
        ],
    )
    def test_three_amounts_are_handed_out_together(
        self, at_once: int, wants: dict[str, float], seats: dict[str, int]
    ) -> None:
        for rate in (6.0, 0.0):  # 全停的时候位子也分，会话留着
            gate, door = Gate(rate=rate, most_in_flight=at_once, latency=10), Door(rate=2)
            got = hand_out(gate, door, wants)
            assert sum(s for *_, s in got.values()) == gate.in_flight
            assert sum(r for r, *_ in got.values()) == pytest.approx(rate)
            assert sum(o for _, o, _ in got.values()) == pytest.approx(2)
            assert all(s for r, _, s in got.values() if r)  # 有快慢的都有位子
            if rate:
                assert {k: s for k, (*_, s) in got.items()} == seats

    def test_bounds_hold_the_true_share(self) -> None:
        rng = random.Random(3)
        inside = 0
        for _ in range(500):
            bad = sum(rng.random() < 0.05 for _ in range(200))
            low, high = bounds(bad, 200)
            inside += low <= 0.05 <= high
        assert inside / 500 > 0.9
        assert bounds(0, 0) == (0.0, 1.0)
        assert not math.isnan(bounds(5, 5)[1])
