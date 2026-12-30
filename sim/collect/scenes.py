"""把新旧两种调速放进同样的环境里比。

uv run python -m sim.collect.scenes                  # 全部场景，每个跑 5 遍不同的随机数
uv run python -m sim.collect.scenes 突然变严 --log     # 看一个场景里总闸每一步怎么定的
uv run python -m sim.collect.scenes --any 40         # 随便造 40 个环境
uv run python -m sim.collect.scenes --beside         # 新旧两个走同一个代理
"""

import argparse
import asyncio
import random
import statistics
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial

from sim.collect import clock, fleet
from sim.collect.control import Door, Gate
from sim.collect.old import fleet as old
from sim.collect.world import Counts, Setting, When, World, flat

PARSE = 0.1265  # 旧的解析引擎读一页要几秒
MINUTE = 60.0


def during(start: float, end: float, inside: float, outside: float) -> When:
    return lambda t: inside if start * MINUTE <= t < end * MINUTE else outside


@dataclass
class Scene:
    what: str
    setting: Setting
    minutes: int = 40
    watch: tuple[int, int] | None = None  # 出事的那几分钟
    center_down: tuple[int, int] | None = None  # 总闸断的那几分钟
    lose: tuple[int, float] | None = None  # 第几分钟、死掉几成进程


SCENES: dict[str, Callable[[], Scene]] = {
    "平稳": lambda: Scene("每秒 40 页以内没事，一直不变", Setting(capacity=flat(40))),
    "上限低": lambda: Scene("每秒只受得了 12 页", Setting(capacity=flat(12))),
    "突然变严": lambda: Scene(
        "第 15 到 25 分钟，上限从 40 掉到 10",
        Setting(capacity=during(15, 25, 10, 40)),
        watch=(15, 25),
    ),
    "全部被拦": lambda: Scene(
        "第 15 到 25 分钟，来多少拦多少",
        Setting(capacity=flat(40), base_hard=during(15, 25, 0.95, 0.01)),
        watch=(15, 25),
    ),
    "代理变脏": lambda: Scene(
        "第 15 分钟起，不管多慢都有 12% 被拦，和快慢无关",
        Setting(capacity=flat(40), base_hard=during(15, 99, 0.12, 0.01)),
        watch=(15, 25),
    ),
    "一上来就脏": lambda: Scene(
        "同上，但从第一分钟就这样，总闸还不知道平时有多坏",
        Setting(capacity=flat(40), base_hard=flat(0.12)),
    ),
    "残缺页": lambda: Scene(
        "第 15 到 25 分钟，三成页面缺价格配送",
        Setting(capacity=flat(40), base_soft=during(15, 25, 0.30, 0.02)),
        watch=(15, 25),
    ),
    "代理变慢": lambda: Scene(
        "第 15 到 25 分钟，一页要 5 秒",
        Setting(capacity=flat(40), latency=during(15, 25, 5.0, 1.2)),
        watch=(15, 25),
    ),
    "连接变少": lambda: Scene(
        "第 15 到 25 分钟，代理每秒只让开 1 条新连接",
        Setting(capacity=flat(40), connects=during(15, 25, 1, 5)),
        watch=(15, 25),
    ),
    "和旧采集器共用": lambda: Scene(
        "第 15 到 25 分钟，同一个代理上旧采集器占掉每秒 30 页",
        Setting(capacity=flat(40), others=during(15, 25, 30, 0)),
        watch=(15, 25),
    ),
    "死掉三分之一": lambda: Scene(
        "第 15 分钟，三分之一的进程没了",
        Setting(capacity=flat(40)),
        watch=(15, 25),
        lose=(15, 1 / 3),
    ),
    "总闸断线": lambda: Scene(
        "第 15 到 20 分钟，进程联系不上采集接口",
        Setting(capacity=flat(40)),
        watch=(15, 20),
        center_down=(15, 20),
    ),
    "残缺四成五": lambda: _thin(0.45),
    "残缺六成": lambda: _thin(0.60),
    "残缺九成八": lambda: _thin(0.98),
    "四成五被拦": lambda: Scene(
        "第 15 到 45 分钟，不管多慢都有 45% 被拦，和快慢无关",
        Setting(capacity=flat(40), base_hard=during(15, 45, 0.45, 0.01)),
        minutes=60,
        watch=(15, 45),
    ),
    "夜里少早上多": lambda: Scene(
        "第 20 到 70 分钟每秒只来 0.1 个，之后活一下子全来；上限第 60 分钟从 40 变成 10",
        Setting(capacity=during(60, 999, 10, 40), work=during(20, 70, 0.1, 200)),
        minutes=90,
        watch=(70, 80),
    ),
    "一直很少又全被拦": lambda: Scene(
        "第 20 分钟起每分钟只来 3 个；第 60 到 90 分钟来多少拦多少",
        Setting(
            capacity=flat(40),
            base_hard=during(60, 90, 0.95, 0.01),
            work=during(0, 20, 200, 0.05),
        ),
        minutes=100,
        watch=(60, 90),
    ),
    "超一成就长封": lambda: Scene(
        "每秒 40 页以内没事，超过一成就整条封 10 分钟",
        Setting(capacity=flat(40), ban_over=0.10),
        minutes=120,
        watch=(60, 120),
    ),
    "超两成半就长封": lambda: Scene(
        "每秒 40 页以内没事，超过两成半就整条封 10 分钟",
        Setting(capacity=flat(40), ban_over=0.25),
        minutes=120,
        watch=(60, 120),
    ),
    "上限三": lambda: Scene("每秒只受得了 3 页", Setting(capacity=flat(3)), minutes=60),
    "上限一": lambda: Scene("每秒只受得了 1 页", Setting(capacity=flat(1)), minutes=60),
}


def _thin(part: float) -> Scene:
    return Scene(
        f"第 15 到 45 分钟，{part:.0%} 的页面缺东西，和快慢无关",
        Setting(capacity=flat(40), base_soft=during(15, 45, part, 0.02)),
        minutes=60,
        watch=(15, 45),
    )


@dataclass
class Score:
    good: float  # 每分钟有几个商品采到了答案
    waste: float  # 每 100 个答案，白跑几页
    refused: float  # 代理每分钟拒绝几条新连接
    watch_good: float  # 出事那几分钟，每分钟几个答案
    watch_waste: float  # 出事那几分钟，每分钟白跑几页
    back: float  # 过后几分钟回到出事前的八成
    top: float  # 最快那一分钟是上限的几倍，上限刚变的那两分钟不算
    called: float  # 出事那几分钟结束时，有没有在叫人


def play(
    name: str,
    which: str,
    seed: int,
    speeds: list[tuple[float, float, str, str]] | None = None,
    cores: int = 12,
) -> Score:
    """跑一遍。都用同样多的核解析：旧的一个进程一个核，新的一个进程两个。"""
    scene = SCENES[name]()
    c = clock.Clock()
    world = World(c, scene.setting, random.Random(seed))
    random.seed(seed)
    center = fleet.Center(c)

    async def main() -> None:
        if which == "旧":
            jobs = old.fleet(world, cores, PARSE)
        else:
            jobs = fleet.fleet(center, world, cores // 2, PARSE)
        events: list[tuple[float, Callable[[], None]]] = [(scene.minutes * MINUTE, lambda: None)]
        if scene.center_down:
            a, b = scene.center_down
            events += [
                (a * MINUTE, lambda: setattr(center, "up", False)),
                (b * MINUTE, lambda: setattr(center, "up", True)),
            ]
        if scene.lose:
            minute, part = scene.lose

            def lose() -> None:
                for j in jobs[: round(len(jobs) * part)]:
                    j.cancel()

            events.append((minute * MINUTE, lose))
        for when, do in sorted(events, key=lambda e: e[0]):
            await asyncio.sleep(when - c.now)
            do()
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        if speeds is not None:
            speeds.extend(center.log)

    clock.run(c, main())
    per = [world.by_minute.get(m, Counts()) for m in range(scene.minutes)]
    good, waste = [m.answered for m in per], [m.wasted for m in per]
    a, b = scene.watch or (0, 0)
    before = statistics.mean(good[max(0, a - 5) : a]) if a else 0
    back = next((m - b for m in range(b, scene.minutes) if good[m] >= 0.8 * before), 99)
    return Score(
        statistics.mean(good),
        100 * sum(waste) / max(1, sum(good)),
        world.total.refused / scene.minutes,
        statistics.mean(good[a:b]) if b else 0,
        statistics.mean(waste[a:b]) if b else 0,
        back if b else 0,
        fastest(per, scene.setting.capacity),
        bool(next((said for at, said in center.called[::-1] if at < b * MINUTE), "")),
    )


def fastest(per: list[Counts], capacity: When) -> float:
    """最快那一分钟是上限的几倍。上限刚变的那两分钟不算：没有人能提前知道它要变。"""
    tops = [capacity(m * MINUTE) for m in range(len(per))]
    return max(
        c.sent / MINUTE / tops[m]
        for m, c in enumerate(per)
        if tops[m] == tops[max(0, m - 1)] == tops[max(0, m - 2)]
    )


def any_world(seed: int) -> tuple[Setting, float]:
    """随便造一个环境。调速的办法不能只在我想好的那几种里管用。"""
    r = random.Random(seed)
    most = r.uniform(0.5, 60)
    return Setting(
        capacity=during(20, 28, 0.3 * most, most),
        memory=r.choice([5, 10, 20, 40, 60]),
        base_hard=flat(r.uniform(0, 0.03)),
        base_soft=flat(r.uniform(0, 0.05)),
        base_timeout=flat(r.uniform(0, 0.02)),
        latency=flat(r.uniform(1, 5)),
        connects=flat(r.uniform(2, 8)),
        dirty=r.uniform(0, 0.05),
        life=r.uniform(15, 200),
    ), most


@dataclass
class AnyScore:
    used: float  # 平时跑到上限的几倍。比 1 大就是一直在撞线
    waste: float  # 平时每 100 个答案白跑几页
    hard_good: float  # 变严那八分钟，每分钟几个答案
    hard_waste: float  # 变严那八分钟，每分钟白跑几页
    back: float  # 过后几分钟回到平时的七成
    top: float  # 最快那一分钟是上限的几倍


def play_any(which: str, seed: int) -> AnyScore:
    setting, most = any_world(seed)
    c = clock.Clock()
    world = World(c, setting, random.Random(seed))
    random.seed(seed)

    async def main() -> None:
        if which == "旧":
            jobs = old.fleet(world, 12, PARSE)
        else:
            jobs = fleet.fleet(fleet.Center(c), world, 6, PARSE)
        await asyncio.sleep(40 * MINUTE)
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    clock.run(c, main())
    per = [world.by_minute.get(m, Counts()) for m in range(40)]
    calm, bad = per[10:20], per[20:28]
    good = statistics.mean(m.answered for m in calm)
    sent = statistics.mean(m.sent for m in calm)
    return AnyScore(
        sent / 60 / most,
        100 * sum(m.wasted for m in calm) / max(1, sum(m.answered for m in calm)),
        statistics.mean(m.answered for m in bad),
        statistics.mean(m.wasted for m in bad),
        next((m - 28 for m in range(28, 40) if per[m].answered >= 0.7 * good), 99),
        fastest(per, setting.capacity),
    )


def beside(seed: int, capacity: float) -> tuple[float, float, float]:
    """真的旧采集器（6 个进程）旁边开一个新的，新的最多每秒 5 页、1 条新连接、8 个在路上。

    回：旧的自己跑每分钟几个、和新的一起跑每分钟几个、新的每分钟几个。前五分钟是起步，不算。
    """

    def run(together: bool) -> list[float]:
        c = clock.Clock()
        random.seed(seed)
        a, b = (World(c, Setting(capacity=flat(capacity)), random.Random(seed + i)) for i in (0, 1))
        a.beside, b.beside = b, a

        async def main() -> None:
            jobs = old.fleet(a, 6, PARSE)
            if together:
                center = fleet.Center(c, Gate(most=5, most_in_flight=8), Door(most=1))
                jobs += fleet.fleet(center, b, 1, PARSE)
            await asyncio.sleep(40 * MINUTE)
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

        clock.run(c, main())
        return [
            statistics.mean(w.by_minute.get(m, Counts()).answered for m in range(5, 40))
            for w in (a, b)
        ]

    alone, (both, new) = run(False)[0], run(True)
    return alone, both, new


def _job(a: tuple[str, str, int, int]) -> Score:
    name, which, seed, cores = a
    return play(name, which, seed, cores=cores)


def more_workers(which: str, seeds: int = 3) -> list[tuple[int, float, float]]:
    """环境不变，采集进程越开越多：几个核、每分钟采到几个、每 100 个白跑几页。"""
    rows = []
    for cores in (6, 12, 24, 48):
        got = [play("平稳", which, s, cores=cores) for s in range(seeds)]
        rows.append(
            (cores, statistics.mean(g.good for g in got), statistics.mean(g.waste for g in got))
        )
    return rows


def table(
    which: tuple[str, ...], seeds: int, names: list[str], cores: int
) -> list[dict[str, object]]:
    todo = [(n, w, s, 12) for n in names for w in which for s in range(seeds)]
    with ProcessPoolExecutor(cores) as pool:
        done = dict(zip(todo, pool.map(_job, todo), strict=True))
    rows = []
    for n in names:
        for w in which:
            got = [done[n, w, s, 12] for s in range(seeds)]
            row: dict[str, object] = {"场景": n, "哪个": w}
            for k in Score.__dataclass_fields__:
                row[k] = round(statistics.mean(getattr(g, k) for g in got), 2)
            rows.append(row)
    return rows


def main() -> None:
    p = argparse.ArgumentParser(description="新旧两种调速，同样的环境里比")
    p.add_argument("scenes", nargs="*", help="只跑这几个场景，不写就全跑")
    p.add_argument("--which", choices=["旧", "新"], help="只跑一种")
    p.add_argument("--seeds", type=int, default=5, help="每个场景用几组不同的随机数")
    p.add_argument("--cores", type=int, default=4)
    p.add_argument("--any", type=int, default=0, help="随便造几个环境，看最差的那几个")
    p.add_argument("--start", type=int, default=0, help="--any 从第几号环境开始")
    p.add_argument("--more", action="store_true", help="同样的环境，采集进程越开越多")
    p.add_argument("--beside", action="store_true", help="新旧两个走同一个代理，看旧的受多少伤")
    p.add_argument("--log", action="store_true", help="看总闸每一步怎么定的")
    a = p.parse_args()
    names = a.scenes or list(SCENES)
    if a.any:
        seeds = range(a.start, a.start + a.any)
        print(
            "哪个环境,哪一种,上限,跑到上限的几倍,每100个白跑,变严时每分钟采到,变严时每分钟白跑,"
            "几分钟回来,最快那一分钟是上限的几倍"
        )
        for w in (a.which,) if a.which else ("旧", "新"):
            with ProcessPoolExecutor(a.cores) as pool:
                for seed, r in zip(seeds, pool.map(partial(play_any, w), seeds), strict=True):
                    print(
                        f"{seed},{w},{any_world(seed)[1]:.1f},{r.used:.2f},{r.waste:.1f},"
                        f"{r.hard_good:.0f},{r.hard_waste:.0f},{r.back:.0f},{r.top:.2f}",
                        flush=True,
                    )
        return
    if a.more:
        for w in (a.which,) if a.which else ("旧", "新"):
            for cores, good, waste in more_workers(w, a.seeds):
                print(
                    f"{w},{cores} 个核,每分钟采到 {good:.0f},每 100 个白跑 {waste:.1f} 页",
                    flush=True,
                )
        return
    if a.beside:
        print("上限,哪一组,旧的自己跑每分钟,旁边有新的,是原来的几成,新的每分钟")
        for top in (36.0, 40.0, 60.0):
            for s in range(a.seeds):
                alone, both, new = beside(s, top)
                print(
                    f"{top:.0f},{s},{alone:.0f},{both:.0f},{both / alone:.0%},{new:.0f}", flush=True
                )
        return
    if a.log:
        for n in names:
            speeds: list[tuple[float, float, str, str]] = []
            print(n, play(n, "新", 0, speeds))
            for at, rate, state, why in speeds:
                print(f"{at / 60:5.1f} 分  每秒 {rate:5.1f}  {state:<7} {why}")
        return
    print(
        "场景,哪个,每分钟采到,每100个白跑几页,代理每分钟拒绝,出事时每分钟采到,出事时每分钟白跑,"
        "几分钟恢复,最快那一分钟是上限的几倍,叫人没有"
    )
    for line in table((a.which,) if a.which else ("旧", "新"), a.seeds, names, a.cores):
        print(",".join(str(x) for x in line.values()), flush=True)


if __name__ == "__main__":
    main()
