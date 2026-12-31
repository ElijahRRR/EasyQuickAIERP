"""把代码和 SQL 里的线都找出来：谁引用谁、谁读写谁的表、谁喊什么、谁排什么任务。

checks.py 用它拦违规，impact.py 用它算会碰到谁，map.py 用它画图。只读文件，不运行它们，不连数据库。
"""

import ast
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from sim.wiring import database
from sim.wiring.core import registry
from sim.wiring.core.card import Card

ROOT = Path(__file__).resolve().parent

type How = Literal["引用", "读", "写", "调", "外键", "登记", "喊", "排", "定时"]

#: SQL 里这些词后面跟的不是表名
_NOT_TABLES = {
    *(
        "set",
        "of",
        "on",
        "to",
        "using",
        "skip",
        "nowait",
        "or",
        "select",
        "lateral",
        "only",
        "values",
    ),
    *("if", "public", "unnest", "excluded", "new", "old"),
}
_IS_SQL = re.compile(
    r"\s(from|join|into|update|set|table|where|values)\s|^\s*(select|insert|update|delete|with"
    r"|truncate|lock|alter|create|drop|copy|merge|call)\s",
    re.I,
)
_WRITE = (
    r"(?:insert\s+into|merge\s+into|update|delete\s+from|truncate(?:\s+table)?|lock(?:\s+table)?|copy"
    r"|(?:create|alter|drop)\s+(?:or\s+replace\s+)?(?:unique\s+)?(?:table|view|materialized\s+view|function"
    r"|procedure|index|sequence)|trigger\s+\w+[^;]*?\son|index\s+[\w ]+?\son)"
    r"\s+(?:if\s+(?:not\s+)?exists\s+)?(?:only\s+)?"
)
_MAYBE = r"(?:if\s+(?:not\s+)?exists\s+)?(?:only\s+)?"
#: 没写模块名的表。from、join 后面带括号的是函数，不是表；别的后面带括号的是列名，照样是表
_BARE = re.compile(
    rf"\b(?:from|join)\s+{_MAYBE}([a-z_]\w*)(?!\w*\s*[.(])"
    r"|\b(?:insert\s+into|merge\s+into|update|truncate(?:\s+table)?|(?:create|alter|drop)\s+(?:table|view)"
    rf"|references)\s+{_MAYBE}([a-z_]\w*)(?!\w*\.)"
    rf"|\b(?:from|join|into|update|table|view|references)\s+{_MAYBE}(\{{\}})",
    re.I,
)
#: 程序运行时才拼的句子，和它里面写死的那一段
_EXECUTE = re.compile(r"\bexecute\s+(?!on\b|function\b|procedure\b)", re.I)
_FIXED = re.compile(r"(?:format\s*\(\s*)?'((?:[^']|'')*)'\s*(?=[,);]|(?:using|into)\b)", re.I)
#: 一个数据库函数，从 create 到函数体结束
_FUNCTION = re.compile(
    r"\bcreate\s+(?:or\s+replace\s+)?(?:function|procedure)\b(.*?)"
    r"(?:\$(\w*)\$.*?\$\2\$|\bbegin\s+atomic\b.*?\bend\s*;)",
    re.I | re.S,
)
_DROPS = re.compile(
    r"\bdrop\s+(?:table|view|function|procedure)\s+(?:if\s+exists\s+)?(\w+\.\w+)", re.I
)
_PRIMARY = re.compile(r"\bcreate\s+table\s+(\w+\.\w+)\s*\(([^;]*)", re.I)


@dataclass(frozen=True, order=True)
class Link:
    me: str
    how: How
    #: 模块.文件、模块.表、事件名、任务名
    target: str
    where: str
    #: 外键指着对方哪几列。空是没写，指的是对方的主键
    columns: str = ""

    @property
    def owner(self) -> str:
        return self.target.split(".")[0]


@dataclass(frozen=True)
class Platform:
    """一家平台。函数名、动作名、登记过限速的接口名，各写在哪几个文件里。"""

    read: dict[str, list[str]] = field(default_factory=dict)
    actions: dict[str, list[str]] = field(default_factory=dict)
    limits: dict[str, list[str]] = field(default_factory=dict)
    #: 要连哪几个接口，和在哪一行
    calls: dict[str, str] = field(default_factory=dict)
    form: bool = False


@dataclass(frozen=True)
class Found:
    cards: dict[str, Card]
    links: list[Link]
    #: 扫的时候当场就看出不对的
    problems: list[str]
    #: 每张表的主键是哪几列
    primary: dict[str, str] = field(default_factory=dict)
    platforms: dict[str, Platform] = field(default_factory=dict)
    #: 各块问平台要过的函数名，和在哪一行
    asked: dict[str, str] = field(default_factory=dict)
    #: 代码里写出来的登记过的名字：（放的动作、问的动作或列表上的数，名字，哪一块），和在哪一行
    said: dict[tuple[str, str, str], str] = field(default_factory=dict)
    #: 拆掉了的，只剩一张卡
    gone: dict[str, Card] = field(default_factory=dict)
    #: 迁移里删掉过的表、视图、函数
    dropped: set[str] = field(default_factory=set)


def scan(root: Path = ROOT) -> Found:
    every = registry.read(root / "modules")
    cards = {c.name: c for c in every if not c.gone}
    gone = {c.name: c for c in every if c.gone}
    names = [*cards, *gone, "core", "jobs"]
    links: set[Link] = set()
    bad: list[str] = []
    primary: dict[str, str] = {}
    asked: dict[str, str] = {}
    said: dict[tuple[str, str, str], str] = {}
    dropped: set[str] = set()
    for file in sorted((root / "core").glob("*.py")) + sorted((root / "modules").glob("*/**/*.py")):
        parts = file.relative_to(root).parts
        me = parts[1] if parts[0] == "modules" else "core"
        at = "/".join(parts)
        if (tree := _tree(file, at, bad)) is None:
            continue
        for line, how, target in _python(tree):
            links.add(Link(me, how, target, f"{at}:{line}"))
        for line, name in _asks(tree):
            if name is None:
                bad.append(f"{at}:{line} {_ASK}")
            else:
                asked.setdefault(name, f"{at}:{line}")
        for line, what, name in _says(tree):
            if name is None:
                bad.append(f"{at}:{line} {what}的名字要直接写出来，不要拼，也不要放在变量里")
            else:
                said.setdefault((what, name, me), f"{at}:{line}")
        bad += [f"{at}:{line} {what}" for line, what in _banned(tree, me)]
        if file.name == "card.py" and me != "core":
            bad += [f"{at} {_CARD}" for n in ast.walk(tree) if _reaches_out(n)]
        texts = [(line, text) for line, text in _strings(tree) if _IS_SQL.search(text)]
        # with 起的名字按整个文件认：一句 SQL 可能分成几段字符串再接起来
        named = {m.lower() for _, text in texts for m in _CTE.findall(_clean(text))}
        for line, text in texts:
            _sql(text, me, f"{at}:{line}", names, links, bad, named)
    for file in sorted((root / "migrations").glob("*.sql")):
        me, at = database.module_of(file), f"migrations/{file.name}"
        if me not in names:
            bad.append(f"{at} 的名字要写成 四位数_模块名_做什么.sql，{_NAME}")
            continue
        whole_file(file.read_text(), me, at, names, links, bad, primary)
        dropped |= {m.lower() for m in _DROPS.findall(_clean(file.read_text()))}
    for card in cards.values():
        for e in card.timed:
            if e.each:
                links.add(Link(card.name, "定时", e.each, f"modules/{card.name}/card.py"))
    platforms = _platforms(root / "platforms", bad)
    wired = settled(links, cards)
    return Found(cards, wired, bad, primary, platforms, asked, said, gone, dropped)


def settled(links: Iterable[Link], cards: Mapping[str, Card]) -> list[Link]:
    """建表文件里往别人开放的登记表加一行，是登记；往别的表里加，就是写别人的表。"""
    # core.switches 也开着：新模块的迁移往里加一行，上线时先关着，打开时自动从头算一遍
    opened = {"core.switches", *(t for c in cards.values() for t in c.open_lists)}
    return sorted(
        replace(x, how="写") if x.how == "登记" and x.target not in opened else x for x in links
    )


def whole_file(
    raw: str,
    me: str,
    at: str,
    names: Iterable[str],
    links: set[Link],
    bad: list[str],
    primary: dict[str, str],
) -> None:
    """一整个建表文件。with 起的名字，和触发器里“这一批行”的名字，都是自己起的，不是表。"""
    s = _clean(raw)
    named = {m.lower() for m in (*_CTE.findall(s), *_BATCH.findall(s))}
    for table, body in _PRIMARY.findall(s):
        many = re.search(r"\bprimary\s+key\s*\(([^)]*)\)", body, re.I)
        one = re.search(r"(?:^|,)\s*(\w+)\s[^,]*\bprimary\s+key\b", body, re.I)
        if found := many or one:
            primary[table.lower()] = _columns(found[1])
    _sql(raw, me, at, names, links, bad, named)


def _tree(file: Path, at: str, bad: list[str]) -> ast.Module | None:
    try:
        return ast.parse(file.read_text())
    except SyntaxError as broken:
        bad.append(f"{at}:{broken.lineno} 这一行写坏了：{broken.msg}")
        return None


def _platforms(folder: Path, bad: list[str]) -> dict[str, Platform]:
    """一家一个文件夹。每多一样本事，在里面加一个小文件夹，几份合起来算。"""
    found: dict[str, Platform] = {}
    for one in sorted(p for p in folder.glob("*") if any(p.glob("*.py"))):
        p = found[one.name] = Platform(form=(one / "form.py").exists())
        for file in sorted(one.rglob("*.py")):
            at = file.relative_to(folder.parent).as_posix()
            if (tree := _tree(file, at, bad)) is None:
                continue
            if file.name not in ("send.py", "client.py"):
                bad += [f"{at}:{line} {_CHANGES}" for line in _changes(tree)]
            if file.name == "client.py":
                if more := _doors(tree) - {"get", "change", *_words(tree, "EXCEPT")}:
                    bad.append(f"{at} 多了 {'、'.join(sorted(more))}。{_CLIENT}")
                continue
            bad += [f"{at}:{line} {_DIALS}" for line in _dials(tree)]
            bad += [f"{at}:{line} client.py 里下划线开头的只给它自己用" for line in _inside(tree)]
            if len(file.relative_to(one).parts) > 2:  # 再深一层，程序不去找
                continue
            for line, call in _calls(tree):
                if call is None:
                    bad.append(f"{at}:{line} 接口名要直接写出来，检查才知道有没有登记限速")
                else:
                    p.calls.setdefault(call, f"{at}:{line}")
            for call in _words(tree, "LIMITS"):
                p.limits.setdefault(call, []).append(at)
            functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
            public = {n for n in functions if n[0] != "_"}
            if file.name == "read.py":
                for name in public:
                    p.read.setdefault(name, []).append(at)
            elif file.name == "send.py":
                actions = _words(tree, "ACTIONS")
                for name in actions:
                    p.actions.setdefault(name, []).append(at)
                if public != {"send"} or not actions:
                    bad.append(f"{at} 里只写两样：ACTIONS 是会做哪几个动作，send 是怎么交")
    return found


def _table(tree: ast.Module, name: str) -> ast.Dict:
    """文件最外面写死的一张表，比如 ACTIONS = {"price": "PUT /price"}。没有就是空的。"""
    found = [
        n.value
        for n in tree.body
        if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == name
    ]
    return next((v for v in found if isinstance(v, ast.Dict)), ast.Dict([], []))


def _words(tree: ast.Module, name: str) -> list[str]:
    return [str(k.value) for k in _table(tree, name).keys if isinstance(k, ast.Constant)]


def _calls(tree: ast.Module) -> Iterator[tuple[int, str | None]]:
    """要连哪几个接口：client.get("GET /orders")，和 ACTIONS 里每个动作用的。"""
    for v in _table(tree, "ACTIONS").values:
        yield v.lineno, str(v.value) if isinstance(v, ast.Constant) else None
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "client.get":
            yield n.lineno, _word(n, 0)


_CLIENT = (
    "client.py 给别人用的只许有 get 和 change，会改店铺的才绕不过账本。真有例外，比如换令牌，"
    "写进这个文件的 EXCEPT，后面写为什么"
)


def _doors(tree: ast.Module) -> set[str]:
    """client.py 里别人用得到的函数，写在类里的也算。"""
    inside = [m for n in tree.body if isinstance(n, ast.ClassDef) for m in n.body]
    makes = ast.FunctionDef | ast.AsyncFunctionDef
    return {n.name for n in (*tree.body, *inside) if isinstance(n, makes) and n.name[0] != "_"}


def _inside(tree: ast.Module) -> Iterator[int]:
    """从别的文件去用 client.py 里下划线开头的。"""
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] == "client":
            used = [a.name for a in n.names]
        elif isinstance(n, ast.Attribute) and ast.unparse(n.value).split(".")[-1] == "client":
            used = [n.attr]
        else:
            continue
        if any(name[0] == "_" for name in used):
            yield n.lineno


_DIALS = "自己连了外面。平台的写进那一家的 client.py，飞书、AI 这些放 outside/"


def _dials(tree: ast.Module) -> Iterator[int]:
    """urllib.request 会连外面，urllib.parse 不会，引用检查分不开，所以在这里查。"""
    for n in ast.walk(tree):
        if isinstance(n, ast.Import | ast.ImportFrom):
            top = getattr(n, "module", None)
            if any(
                (f"{top}.{a.name}" if top else a.name).startswith("urllib.request") for a in n.names
            ):
                yield n.lineno


_CHANGES = "会改店铺的只写在 send.py 里，由 submit 去交。这里不许用 client.change 和 send.py"


def _changes(tree: ast.Module) -> Iterator[int]:
    for n in ast.walk(tree):
        if isinstance(n, ast.Import | ast.ImportFrom):
            names = [getattr(n, "module", None) or "", *(a.name for a in n.names)]
            if any(name.split(".")[-1] in ("send", "change") for name in names):
                yield n.lineno
        elif isinstance(n, ast.Attribute) and n.attr == "change":
            yield n.lineno


_ASK = "问平台要东西，写成 read.of(平台).函数名(…)，不要放在变量里。写全了检查才看得见"


def _asks(tree: ast.Module) -> Iterator[tuple[int, str | None]]:
    """问平台要的函数名：read.of(…).名字，read.can(…, "名字")。None 是看不出来的写法。"""
    package = registry.PACKAGE.replace("modules", "platforms")
    mine = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == package:
            mine |= {a.asname or a.name for a in n.names if a.name == "read"}
        elif (isinstance(n, ast.ImportFrom) and n.module == f"{package}.read") or (
            isinstance(n, ast.Import) and any(a.name.startswith(package) for a in n.names)
        ):
            yield n.lineno, None
    if not mine:
        return
    parent = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for n in parent:
        if not isinstance(n, ast.Name) or n.id not in mine:
            continue
        fn = parent[n]
        call = parent[fn]
        if not isinstance(fn, ast.Attribute) or not isinstance(call, ast.Call):
            yield n.lineno, None
        elif fn.attr == "can":
            yield n.lineno, _word(call, 1)
        elif fn.attr != "form":
            use = parent[call]
            yield n.lineno, use.attr if isinstance(use, ast.Attribute) else None


#: 从谁的 public.py 拿来的哪个函数，第几样是登记过的名字，那是什么
_NAMED = {
    ("submit", "put"): (3, "动作"),
    ("submit", "can"): (1, "问的动作"),
    ("library", "put_metric"): (1, "列表上的数"),
}


def _says(tree: ast.Module) -> Iterator[tuple[int, str, str | None]]:
    """代码里写出来的动作名、数名。写错一个字要到运行时才报，所以拿去和登记表对。"""
    here: dict[str, tuple[int, str]] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                for (module, fn), known in _NAMED.items():
                    file, mine = f"{registry.PACKAGE}.{module}.public", a.asname or a.name
                    if (n.module, a.name) == (file, fn):
                        here[mine] = known
                    elif f"{n.module}.{a.name}" == file:
                        here[f"{mine}.{fn}"] = known
    for n in ast.walk(tree) if here else ():
        if isinstance(n, ast.Call) and (found := here.get(ast.unparse(n.func))):
            at, what = found
            yield n.lineno, what, _word(n, at)


def _word(call: ast.Call, at: int) -> str | None:
    given = call.args[at] if len(call.args) > at else None
    return str(given.value) if isinstance(given, ast.Constant) else None


#: 往别处递话的三个函数，名字都是第二样
_TELLS: dict[str, How] = {"emit": "喊", "put_ids": "排", "put_once": "排"}


def _python(tree: ast.Module) -> Iterator[tuple[int, How, str]]:
    prefix = registry.PACKAGE + "."
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                full = f"{n.module}.{a.name}"
                if full.startswith(prefix):
                    yield n.lineno, "引用", _file(full.removeprefix(prefix))
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.startswith(prefix):
                    yield n.lineno, "引用", _file(a.name.removeprefix(prefix))
        elif (
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _TELLS
        ):
            yield n.lineno, _TELLS[n.func.attr], _word(n, 1) or "?"


_CARD = "登记卡只许引用 core.card。喊事件的进程要读所有的卡，卡引用了别的代码，那块坏了大家都喊不了"


def _reaches_out(n: ast.AST) -> bool:
    ok = registry.PACKAGE.replace("modules", "core.card")
    return isinstance(n, ast.Import) or (isinstance(n, ast.ImportFrom) and n.module != ok)


def _file(rest: str) -> str:
    """shops.public.names 只要前两段：哪个模块的哪个文件。"""
    return ".".join(rest.split(".")[:2])


def _banned(tree: ast.Module, me: str) -> Iterator[tuple[int, str]]:
    """绕过检查的写法。检查看不见的线，等于没有检查。"""
    yield from ((line, _DIALS) for line in _dials(tree))
    if me == "core":
        return
    core = registry.PACKAGE.replace("modules", "core")
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for n in ast.walk(tree):
        if (isinstance(n, ast.ImportFrom) and n.module in (f"{core}.queue", f"{core}.events")) or (
            isinstance(n, ast.Attribute) and n.attr in _TELLS and id(n) not in called
        ):
            yield n.lineno, "写成 queue.put_ids(…)、events.emit(…)，不要单独拿出来，检查看不见"
        if (isinstance(n, ast.Attribute) and n.attr == "all_teams") or (
            isinstance(n, ast.alias | ast.keyword)
            and "all_teams" in (vars(n).get("name"), vars(n).get("arg"))
        ):
            yield n.lineno, "模块里不许看全部团队。定时要一家一家排的，写进登记卡的 each"
        if isinstance(n, ast.ImportFrom) and n.level > 1:
            yield n.lineno, "引用别的模块要写全名，不用两个点。写全了检查才看得见"
        if isinstance(n, ast.Import) and any(a.name == "importlib" for a in n.names):
            yield n.lineno, "不许按名字找模块，检查看不见。直接 from ...public import"
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
            if (n.value.id, n.attr) == ("registry", "code"):
                yield n.lineno, "registry.code 只给 core 用。直接 from ...public import"
            if (n.value.id, n.attr) == ("queue", "put"):
                yield n.lineno, "模块里排任务用 put_ids 或 put_once，任务名才查得到"


def _strings(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """每一段完整的字符串。说明文字不算；拼进去的变量写成 {}。"""
    docs = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        and n.body
        and isinstance(n.body[0], ast.Expr)
    }

    def text(n: ast.AST) -> str:
        if isinstance(n, ast.Constant):
            return n.value if isinstance(n.value, str) else "{}"
        if isinstance(n, ast.JoinedStr):
            return "".join(text(v) for v in n.values)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            return text(n.left) + text(n.right)
        return "{}"

    def walk(n: ast.AST) -> Iterator[tuple[int, str]]:
        for c in ast.iter_child_nodes(n):
            whole = isinstance(c, ast.JoinedStr | ast.BinOp) or (
                isinstance(c, ast.Constant) and isinstance(c.value, str)
            )
            if whole and id(c) not in docs and (t := text(c)).strip("{}"):
                yield getattr(c, "lineno", 0), t
            else:
                yield from walk(c)

    yield from walk(tree)


_NAME = "模块名是 modules 下面的文件夹。拆掉的那一块要留一张写着已拆的卡，旧迁移才认得"
_CTE = re.compile(
    r"(?:with|,)\s+(\w+)(?:\s*\([^()]*\))?\s+as\s+(?:not\s+)?(?:materialized\s+)?\(", re.I
)


#: 触发器里 referencing new table as 起的名字
_BATCH = re.compile(r"\b(?:new|old)\s+table\s+as\s+(\w+)", re.I)


def _columns(words: str) -> str:
    return ", ".join(w.strip().lower() for w in words.split(","))


def _clean(s: str) -> str:
    """去掉注释、引号里的字，和两种长得像“from 表名”、其实不是的写法。"""
    s = re.sub(r"--[^\n]*", " ", s)
    s = re.sub(r"'(?:[^']|'')*'", "''", s)
    s = re.sub(r"is\s+(?:not\s+)?distinct\s+from", "=", s, flags=re.I)
    return re.sub(
        r"\b(extract|substring|trim|overlay)\s*\(([^()]*?)\sfrom\s", r"\1(\2, ", s, flags=re.I
    )


def _sql(
    raw: str,
    me: str,
    at: str,
    names: Iterable[str],
    links: set[Link],
    bad: list[str],
    named: set[str],
) -> None:
    s = _clean(raw)
    if me != "core":
        _executes(raw, me, at, names, links, bad, named)
    fine = _NOT_TABLES | named
    # 写明只认系统自己那些表的函数，里面 pg_ 开头的不用写全
    system = [m.span() for m in _FUNCTION.finditer(s) if _SYSTEM.search(m[1])]
    for m in _BARE.finditer(s):
        name = (m[1] or m[2] or m[3]).lower()
        if name.startswith("pg_") and any(a < m.start() < b for a, b in system):
            continue
        if name == "{}":
            bad.append(f"{at} {_GLUED}")
        elif name not in fine:
            bad.append(f"{at} 表名 {name} 没写全。自己的写 {me}.{name}，别人的写 模块.pub_名词")
    known = "|".join(names)
    if re.search(rf"(?<![\w.])(?:{known})\.\{{\}}", s, re.I):
        bad.append(f"{at} {_GLUED}")
    writes = {m.start(1): m[0] for m in re.finditer(rf"\b{_WRITE}((?:{known})\.\w+)", s, re.I)}
    points = {m.start(1) for m in re.finditer(rf"\breferences\s+((?:{known})\.\w+)", s, re.I)}
    for m in re.finditer(rf"(?<![\w.])(?:{known})\.\w+", s, re.I):
        after = _AFTER.match(s, m.end())
        how: How = "调" if after else "读"
        if m.start() in writes:
            # 建表文件里加一行，先当成登记，是不是开放的表由 settled 认
            adds = writes[m.start()].lower().startswith("insert") and ".py:" not in at
            how = "登记" if adds else "写"
        elif m.start() in points:
            how = "外键"
        columns = _columns(after[1]) if after and how == "外键" else ""
        links.add(Link(me, how, m[0].lower(), at, columns))


_GLUED = "表名不许拼出来，检查看不见。一张表写一句"
#: 名字后面跟着括号：外键是指着哪几列，别的是在调函数
_AFTER = re.compile(r"\s*\(([^()]*)")
#: 函数头上写明了只认系统自己的表
_SYSTEM = re.compile(r"\bset\s+search_path\s*=\s*pg_catalog\b", re.I)


def _executes(
    raw: str,
    me: str,
    at: str,
    names: Iterable[str],
    links: set[Link],
    bad: list[str],
    named: set[str],
) -> None:
    """数据库函数里 execute 的句子。写在引号里，平常看不见，所以单独拿出来查。

    表名写死、而且是自己的表才放行；拼的只能是列名。
    """
    s = re.sub(r"--[^\n]*", " ", raw)
    for m in _EXECUTE.finditer(s):
        fixed = _FIXED.match(s, m.end())
        inside: set[Link] = set()
        wrong: list[str] = []
        if fixed:
            words = re.sub(r"%\d*\$?[Is]", "{}", fixed[1].replace("''", "'"))
            _sql(words, me, at, names, inside, wrong, named)
        if wrong or not any(x.owner == me for x in inside):
            bad.append(
                f"{at} 数据库函数里 execute 的句子，表名要写死，而且是自己的表，检查才看得见"
            )
        links |= inside
