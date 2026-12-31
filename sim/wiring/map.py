"""画一张图：每块有什么、用谁、谁用它。从代码和登记卡生成，不手写，所以不会过期。

python -m sim.wiring.map        打印出来。存进 map.md 用 checks --accept
"""

from collections.abc import Iterable

from sim.wiring import links
from sim.wiring.links import Found


def draw(f: Found) -> str:
    cards = sorted(f.cards.values(), key=lambda c: (-c.level, c.name))
    users: dict[str, set[str]] = {
        c.name: {x.name for x in cards if c.name in x.needs} for c in cards
    }
    out = [
        "# 接线图",
        "",
        "自动生成的，不要手改。改了代码跑 `python -m sim.wiring.checks --accept` 重画。",
        "从上到下排：上面的能用下面的，下面的不认识上面的。",
        "",
        "| 层 | 模块 | 做什么 | 用谁 | 谁用它 |",
        "|---|---|---|---|---|",
        *(
            f"| {c.level} | {c.name} | {c.does} | {_and(c.needs)} | {_and(sorted(users[c.name]))} |"
            for c in cards
        ),
        "",
        "## 事件",
        "",
        "| 事件 | 在哪喊 | 谁听 |",
        "|---|---|---|",
    ]
    for c in cards:
        for e in c.emits:
            heard = [f"{x.name}.{x.listens[e].run}" for x in cards if e in x.listens]
            out.append(f"| {e} | {_and(_files(f, '喊', e))} | {_and(heard)} |")
    out += [
        "",
        "## 定时",
        "",
        "钟点按 UTC。",
        "",
        "| 几点 | 做什么 | 一家一家排 |",
        "|---|---|---|",
    ]
    for c in cards:
        out += [f"| `{e.cron}` | {c.name}.{e.run} | {e.each or '不分店'} |" for e in c.timed]
    out += ["", "## 页面", "", "| 页 | 块 | 哪个模块 | 接口 |", "|---|---|---|---|"]
    out += [
        f"| {page} | {title} | {name} | `{url}` |"
        for page, _, title, name, url in sorted(
            (b.page, b.order, b.title, c.name, b.url) for c in cards for b in c.blocks
        )
    ]
    out += ["", "## 平台", "", "| 平台 | 会看什么 | 会做什么动作 |", "|---|---|---|"]
    out += [
        f"| {name} | {_and(sorted(p.read))} | {_and(sorted(p.actions))} |"
        for name, p in f.platforms.items()
    ]
    for c in cards:
        views = sorted(
            {
                x.target
                for x in f.links
                if x.me == c.name and ".pub_" in x.target and x.owner == c.name
            }
        )
        out += ["", f"## {c.name}", "", f"表：{_and(c.tables)}", "", "公开视图："]
        for v in views:
            readers = sorted({x.me for x in f.links if x.target == v and x.me != c.name})
            out[-1] += f"{v}（{'、'.join(readers) + ' 在读' if readers else '没有别人读'}）"
        if not views:
            out[-1] += "没有"
        jobs = [
            f"{run}（{lane}{'，关着时轮到就存下来' if run in c.keeps else ''}）"
            for run, lane in sorted(c.jobs.items())
        ]
        out += ["", f"后台任务：{_and(jobs)}"]
        if c.handles:
            out += ["", f"收件箱里归它写：{_and(sorted(c.handles))}"]
        for what, opened in (
            ("别人可以往里登记的表", c.open_lists),
            ("别人的建表文件可以 call 的过程", c.open_calls),
            ("别人的外键可以指着的键", c.keys),
        ):
            if opened:
                out += ["", f"{what}：{_and(opened)}"]
    if f.gone:
        out += ["", "## 已经拆了的", "", "| 模块 | 做什么 | 为什么拆 |", "|---|---|---|"]
        out += [f"| {c.name} | {c.does} | {c.gone} |" for c in f.gone.values()]
    return "\n".join(out) + "\n"


def _files(f: Found, how: str, target: str) -> list[str]:
    """只写文件，不写行号。行号一挪图就变，两个人同时改会撞。"""
    return sorted({x.where.split(":")[0] for x in f.links if (x.how, x.target) == (how, target)})


def _and(words: Iterable[str]) -> str:
    return "、".join(words) or "没有"


if __name__ == "__main__":
    print(draw(links.scan()), end="")
