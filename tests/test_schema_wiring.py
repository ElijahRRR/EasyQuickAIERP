"""拿接线小样的检查去扫目标表结构（docs/plan/schema/ 里一块一个的文件），必须一处都不报。

谁能碰谁的什么，都从文件自己写的话里认，这里不写死表名：

- 文件名里的号码是第几层，上面的能用下面的。
- 外键能指着哪几个键：各文件开头写着“外键能指着”的那几行。
- 别的建表文件能调哪几个过程：00-core.sql 开头写着“建表文件里能调”的那一行。
- 哪几张登记表能往里加一行：15-architecture.md 第四节那张表。
"""

import re
from pathlib import Path

import pytest

from sim.wiring import checks, links
from sim.wiring.core.card import Card

PLAN = Path(__file__).resolve().parents[1] / "docs" / "plan"
FILES = sorted((PLAN / "schema").glob("[0-9]*.sql"))


def scan(texts: dict[str, str]) -> list[str]:
    """texts 是 {"70-library.sql": 全文}。"""
    opened = " ".join(re.findall(r"建表文件里能调([^。\n]*)", texts["00-core.sql"]))
    chapter = (PLAN / "15-architecture.md").read_text().split("\n## 四、")[1].split("\n## ")[0]
    lists = re.findall(r"^\| `(\w+\.\w+)`(?!.*`call )", chapter, re.M)
    cards = {}
    for name, text in texts.items():
        level, me = name.removesuffix(".sql").split("-")
        head = text.split("create schema")[0]
        cards[me] = Card(
            me,
            "",
            int(level),
            keys=tuple(
                f"{table} ({links._columns(columns)})"
                for line in head.splitlines()
                if "外键能指着" in line
                for table, columns in re.findall(rf"\b({me}\.\w+) \(([\w, ]+)\)", line)
            ),
            open_calls=tuple(re.findall(rf"\b{me}\.\w+", opened)),
            open_lists=tuple(t for t in lists if t.startswith(f"{me}.")),
        )
    found = links.Found(cards, [], [])
    seen: set[links.Link] = set()
    for name, text in texts.items():
        me = name.removesuffix(".sql").split("-")[1]
        links.whole_file(text, me, name, [*cards, "jobs"], seen, found.problems, found.primary)
    found.links.extend(links.settled(seen, cards))
    upward = [
        f"{x.where} {x.me} 用了上面的 {x.target}。上面的能用下面的，下面的不许提上面的"
        for x in found.links
        if x.owner in cards and cards[x.owner].level > cards[x.me].level
    ]
    return [*found.problems, *checks.crossings(found), *upward]


def test_schema_follows_the_wiring_rules() -> None:
    assert len(FILES) >= 10
    assert scan({f.name: f.read_text() for f in FILES}) == []


@pytest.mark.parametrize(
    ("file", "line", "says"),
    [
        (
            "60-submit.sql",
            "alter table library.team_products add column x integer;",
            "写了 library",
        ),
        ("60-submit.sql", "create view submit.x as select 1 from orders.pub_x;", "用了上面的"),
        ("80-orders.sql", "create table orders.x (s bigint references shops.shops);", "的外键指着"),
        ("80-orders.sql", "select library.put_metric('a', '{1}', '{1}');", "直接调了 library"),
        ("80-orders.sql", "create view orders.x as select 1 from listings.listings;", "的内部表"),
        ("80-orders.sql", "alter table collect.kinds add column x integer;", "写了 collect"),
        ("80-orders.sql", "insert into collect.kinds values ('x', 'x', '{x}');", ""),
        ("80-orders.sql", "insert into library.metrics values ('x');", "写了 library"),
        ("80-orders.sql", "call library.add_metric('x', 'x', 'orders', 'count', true);", ""),
        ("80-orders.sql", "create function orders.x() returns bigint return pg_x();", ""),
        (
            "80-orders.sql",
            "create view orders.x as select 1 from pg_class;",
            "表名 pg_class 没写全",
        ),
    ],
)
def test_schema_scan_really_looks(file: str, line: str, says: str) -> None:
    """故意在某个文件末尾加一句不守规矩的，要报出来，并且点名是哪个文件。"""
    texts = {f.name: f.read_text() for f in FILES}
    texts[file] += "\n" + line
    found = scan(texts)
    if says:
        assert any(p.startswith(file) and says in p for p in found), found
    else:
        assert found == []
