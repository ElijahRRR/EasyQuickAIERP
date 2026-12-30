"""动手之前先看会碰到谁。

python -m sim.wiring.impact catalog                   改一个模块
python -m sim.wiring.impact catalog.offers            改一张表
python -m sim.wiring.impact catalog.offers_changed    改一个事件
python -m sim.wiring.impact catalog.pub_offers        改一个视图
"""

import sys
from dataclasses import dataclass, field, replace

from sim.wiring import links
from sim.wiring.links import Found, Link


@dataclass(frozen=True)
class Impact:
    #: 模块、表、事件、视图
    kind: str
    owner: str
    #: 直接碰到它的每一处
    direct: list[Link]
    #: 会受影响的模块，不算自己
    touched: list[str]
    #: 它和受影响的模块在哪几页上有块
    pages: list[str] = field(default_factory=list)

    @property
    def tests(self) -> str:
        names = " or ".join([self.owner, *self.touched])
        return f'uv run pytest tests/test_sim_wiring.py -k "{names}"'


def look(name: str, f: Found) -> Impact:
    i = _look(name, f)
    blocks = [b for m in (i.owner, *i.touched) for b in f.cards[m].blocks]
    return replace(i, pages=sorted({f"{b.page} 的“{b.title}”" for b in blocks}))


def _look(name: str, f: Found) -> Impact:
    cards = f.cards
    owner = name.split(".")[0]
    if owner not in cards:
        raise SystemExit(f"没有 {owner} 这个模块。有的是：{'、'.join(cards)}")
    if name in cards:
        # 模块里什么都可能动，把它的事件、视图、公开函数、外键都算上
        direct = [x for x in f.links if x.owner == name and x.me != name]
        for e in cards[name].emits:
            direct += [_hears(m, e) for m, c in cards.items() if e in c.listens]
        return Impact("模块", owner, sorted(set(direct)), _names(direct))
    if name in cards[owner].emits:
        direct = [x for x in f.links if x.target == name]
        direct += [_hears(m, name) for m, c in cards.items() if name in c.listens]
        return Impact("事件", owner, direct, _names(direct, owner))
    kind = "视图" if ".pub_" in name else "表"
    direct = [x for x in f.links if x.target == name]
    if not direct:
        raise SystemExit(f"没有人用 {name}。看看名字是不是写错了")
    if kind == "表":
        # 建视图的那个迁移里提到了这张表，视图的读者就都算
        made_in = {x.where for x in direct if x.where.startswith("migrations/")}
        seen = {x.target for x in f.links if x.where in made_in}
        views = {t for t in seen if t.startswith(f"{owner}.pub_")}
        direct += [x for x in f.links if x.target in views and x.me != owner]
        # 公开函数也会读这张表。细到哪个函数就不算了，用了公开函数的都算上，宁可多跑
        direct += [x for x in f.links if x.owner == owner != x.me and x.how in ("引用", "定时")]
    return Impact(kind, owner, sorted(set(direct)), _names(direct, owner))


def _hears(module: str, event: str) -> Link:
    return Link(module, "喊", event, f"modules/{module}/card.py 在听")


def _names(found: list[Link], owner: str = "") -> list[str]:
    return sorted({x.me for x in found} - {owner, "core"})


def show(name: str, i: Impact) -> str:
    lines = [f"{name}（{i.kind}，{i.owner} 的）"]
    for x in i.direct:
        how = "听" if "在听" in x.where else x.how
        lines.append(f"  {x.me} {how} {x.target}  {x.where}")
    lines.append(f"会碰到：{'、'.join(i.touched) or '没有别的模块'}")
    lines.append(f"会用到的页面：{'、'.join(i.pages) or '没有'}")
    lines.append(f"改完至少跑：{i.tests}")
    return "\n".join(lines)


if __name__ == "__main__":
    found = links.scan()
    for arg in sys.argv[1:]:
        print(show(arg, look(arg, found)))
