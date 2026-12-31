"""自动检查：接线有没有照规矩来。违反了就过不了，每一条都说清错在哪、怎么改。

    python -m sim.wiring.checks            全查一遍。没有例外名单，查出来就要改
    python -m sim.wiring.checks --accept   把新加的接口、事件、视图列写进合同，重画 map.md

要一个能建库的 PostgreSQL 管理员地址，写在 EQE_TEST_ADMIN_URL。
"""

import json
import os
import subprocess
import sys
from collections.abc import Container, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from sim.wiring import database, links
from sim.wiring import map as picture
from sim.wiring.core import registry, runtime
from sim.wiring.core.card import Card
from sim.wiring.links import ROOT, Found

#: core 开放给别的模块的键。core 的数据库函数谁都能调，别的表都不许碰
CORE_KEYS = {"core.teams (id)"}
MAYBE = "，可不给"
type Contract = dict[str, str]


# ---- 一、只看文件就能查的 ----


def static(root: Path = ROOT) -> list[str]:
    try:
        found = links.scan(root)
    except registry.BadWiring as e:
        return e.problems
    return [
        *registry.problems([*found.cards.values(), *found.gone.values()]),
        *found.problems,
        *crossings(found),
        *_needs(found),
        *_events(found),
        *_adapters(found),
        *_migrations(root),
        *_folders(root, found),
    ]


def crossings(f: Found) -> list[str]:
    """出了自己的地盘，只许走那五种接法。"""
    bad = []
    keys = CORE_KEYS.union(*(c.keys for c in f.cards.values()))
    calls = {p for c in f.cards.values() for p in c.open_calls}
    for x in f.links:
        if x.me == "core":
            if x.owner not in ("core", "jobs", "?"):
                bad.append(f"{x.where} core 不许碰 {x.target}。core 不认识任何模块")
            continue
        building = ".py:" not in x.where
        if x.owner == x.me or x.how == "喊" or (building and x.owner in f.gone):
            continue  # 合并过的迁移不许改，提到拆掉的那一块没关系，库里到底还有没有另外查
        if x.owner in f.gone:
            bad.append(f"{x.where} {x.me} 还在用 {x.owner}，它已经拆了")
            continue
        if x.target == "?":
            bad.append(f"{x.where} 任务名要直接写出来，不要拼，也不要放在变量里")
            continue
        if x.how == "外键":
            key = f"{x.target} ({x.columns or f.primary.get(x.target, '没写哪几列')})"
            if key not in keys:
                fine = "、".join(k for k in sorted(keys) if k.startswith(f"{x.owner}."))
                bad.append(
                    f"{x.where} {x.me} 的外键指着 {key}，{x.owner} 没有开放这个键。"
                    f"只许指它写明的：{fine or '一个都没有'}"
                )
            continue
        if x.owner == "core":
            if x.how not in ("调", "登记"):
                bad.append(f"{x.where} 不许直接碰 {x.target}，用 core 里现成的函数")
            continue
        if x.owner == "jobs":
            bad.append(f"{x.where} 不许直接碰队列的表 {x.target}，用 queue.put_ids 或 events.emit")
            continue
        if x.how == "写":
            opened = "、".join(sorted(c for c in calls if c.startswith(f"{x.owner}."))) or "还没有"
            bad.append(
                f"{x.where} {x.me} 写了 {x.owner} 的表 {x.target}。一张表只有一个模块写。改法："
                + (
                    f"call {x.owner} 开放的过程（{opened}），没有合适的让 {x.owner} 加一个"
                    if building
                    else f"在 {x.owner}/public.py 开一个函数，{x.me} 调它"
                )
            )
        elif x.how == "调" and not (building and x.target in calls):
            bad.append(
                f"{x.where} {x.me} 直接调了 {x.owner} 的数据库函数 {x.target}。那只给它自己的程序"
                f"用。改法：调 {x.owner}/public.py；建表文件里只能 call 它登记卡上写明开放的"
            )
        elif x.how == "读" and not x.target.split(".")[1].startswith("pub_"):
            bad.append(
                f"{x.where} {x.me} 读了 {x.owner} 的内部表 {x.target}。"
                f"只能读 {x.owner}.pub_ 开头的视图，没有就让 {x.owner} 加一个"
            )
        elif x.how == "排":
            bad.append(
                f"{x.where} {x.me} 替 {x.owner} 排了任务 {x.target}。"
                f"改法：{x.me} 喊一声（events.emit），{x.owner} 在自己的 card.py 里听"
            )
    return bad


def _needs(f: Found) -> list[str]:
    """用了谁，登记卡上要写着；写了的，要真的在用。"""
    bad = []
    used: dict[str, set[str]] = {name: set() for name in f.cards}
    for x in f.links:
        if x.me in used and x.owner in used and x.owner != x.me and x.how != "喊":
            used[x.me].add(x.owner)
    for name, card in f.cards.items():
        for other in sorted(used[name] - set(card.needs)):
            where = next(x.where for x in f.links if x.me == name and x.owner == other)
            bad.append(
                f"{where} {name} 用了 {other}，登记卡的 needs 里没写。写上，层号要比 {other} 大"
            )
        for other in sorted(set(card.needs) - used[name]):
            bad.append(f"{name}/card.py 的 needs 写了 {other}，代码里没用到。删掉")
    return bad


def _events(f: Found) -> list[str]:
    bad = []
    said = {x.target for x in f.links if x.how == "喊"}
    for x in f.links:
        if x.how == "喊":
            owner = f.cards.get(x.owner)
            if x.target == "?":
                bad.append(f"{x.where} 事件名要直接写出来，不要拼，也不要放在变量里")
            elif x.owner != x.me:
                bad.append(
                    f"{x.where} {x.me} 替别人喊了 {x.target}。只能喊自己的事，名字用 {x.me}. 开头"
                )
            elif owner and x.target not in owner.emits:
                bad.append(f"{x.where} 喊了 {x.target}，{x.me}/card.py 的 emits 里没有登记")
        elif x.how == "排" and x.owner == x.me and x.me in f.cards:
            run = x.target.split(".")[1]
            if run not in f.cards[x.me].jobs:
                bad.append(f"{x.where} 排了任务 {x.target}，{x.me}/card.py 上没有这个任务")
    for name, card in f.cards.items():
        for e in card.emits:
            if e not in said:
                bad.append(
                    f"{name}/card.py 登记了事件 {e}，代码里没有人喊。删掉登记，或者补上 events.emit"
                )
    return bad


def _adapters(f: Found) -> list[str]:
    """各块问平台要的，和平台会做的，两头对账。没有总名单，加一样本事不用改这里。

    写错一个字，程序会当成“这个平台不支持”，所以在这里拦。
    """
    can = {name for p in f.platforms.values() for name in p.read}
    bad = [
        f"{at} 问平台要 {name}，没有一家的 read.py 写了它。看看是不是写错了一个字"
        for name, at in sorted(f.asked.items())
        if name not in can
    ]
    for name, p in f.platforms.items():
        if not p.form:
            bad.append(f"platforms/{name}/ 少了 form.py：登记一家店要填哪几格")
        for what, files in (*sorted(p.read.items()), *sorted(p.actions.items())):
            if len(files) > 1:
                bad.append(f"{name} 的 {what} 写了两份：{'、'.join(files)}。只留一份")
        for call, files in sorted(p.limits.items()):
            if len(files) > 1:
                bad.append(f"{name} 的 {call} 限速写了两份：{'、'.join(files)}。只留一份")
        for call, at in sorted(p.calls.items()):
            if call not in p.limits:
                bad.append(
                    f"{at} 要连 {call}，没有登记限速。写进同一个文件夹的 limits.py："
                    "让路的数、完整的数、几秒"
                )
        for what in sorted(p.read.keys() - f.asked.keys()):
            bad.append(
                f"{p.read[what][0]} 的 {what}，没有哪一块问它要。写错了一个字就改对，"
                "用它的那一块拆了就删掉"
            )
    return bad


def _folders(root: Path, f: Found) -> list[str]:
    """看不见的代码：漏了登记卡，漏了 __init__.py。拆掉的只许留一张卡。"""
    bad = []
    for top in ("modules", "platforms", "outside"):
        for folder in sorted({p.parent for p in (root / top).rglob("*.py")} - {root / top}):
            at = folder.relative_to(root).as_posix()
            files = {p.name for p in folder.glob("*.py")}
            if folder.name in f.gone and top == "modules":
                if left := sorted(files - {"card.py"}):
                    bad.append(f"{at}/ 已经拆了，只留 card.py。还剩着：{'、'.join(left)}")
            elif "__init__.py" not in files:
                bad.append(f"{at}/ 少了 __init__.py，引用检查看不见里面的文件")
            elif top == "modules" and "card.py" not in files and folder.parent.name == top:
                bad.append(f"{at}/ 没有登记卡 card.py，里面写的都不会装起来")
    return bad


def _migrations(root: Path) -> list[str]:
    seen: dict[str, str] = {}
    bad = []
    for file in sorted((root / "migrations").glob("*.sql")):
        number = file.name[:4]
        if number in seen:
            bad.append(f"迁移 {seen[number]} 和 {file.name} 用了同一个号。后合并的那个改成下一个号")
        seen[number] = file.name
    return bad


# ---- 二、要连数据库、要装起来才能查的 ----


@dataclass(frozen=True)
class Facts:
    """从真的库里读出来的。"""

    tables: set[str]
    #: 视图的列和类型
    views: dict[str, dict[str, str]]
    #: 没写 security_invoker 的视图
    unsafe: set[str]
    functions: set[str]
    #: 有 team_id、没装团队隔离的表
    open_tables: set[str]
    #: 登记过的：收件箱里的种类，平台，能对店铺做的动作和归哪一块放（停用的不算），列表上的数
    kinds: set[str]
    platforms: set[str]
    actions: dict[str, str]
    metrics: set[str]


def facts(conn: psycopg.Connection[Any]) -> Facts:
    rows = conn.execute(
        "select n.nspname || '.' || c.relname, c.relkind::text,"
        " coalesce('security_invoker=true' = any(c.reloptions), false) from pg_class c"
        " join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p', 'v', 'm')"
        " and not c.relispartition and n.nspname not like 'pg\\_%'"
        " and n.nspname not in ('information_schema', 'jobs')"
    ).fetchall()
    views: dict[str, dict[str, str]] = {name: {} for name, kind, _ in rows if kind in "vm"}
    for view, col, kind in conn.execute(
        "select attrelid::regclass::text, attname::text, format_type(atttypid, atttypmod)"
        " from pg_attribute where attnum > 0 and not attisdropped"
        " and attrelid = any(%s::regclass[]) order by attrelid, attnum",
        (list(views),),
    ):
        views[view][col] = kind
    tables = {name for name, kind, _ in rows if kind in "rp"}

    def listed(table: str, what: str, only: str = "true") -> set[str]:
        """登记表里有哪些。管这张表的那一块要是拆了，就一个都没有。"""
        sql = f"select {what} from {table} where {only}"
        found = conn.execute(sql) if table in tables else ()
        return {r[0] for r in found}

    return Facts(
        tables=tables,
        views=views,
        unsafe={name for name, kind, safe in rows if kind in "vm" and not safe},
        functions={
            r[0]
            for r in conn.execute(
                "select n.nspname || '.' || p.proname from pg_proc p"
                " join pg_namespace n on n.oid = p.pronamespace"
            )
        },
        open_tables={
            r[0]
            for r in conn.execute(
                "select attrelid::regclass::text from pg_attribute join pg_class c"
                " on c.oid = attrelid join pg_namespace n on n.oid = c.relnamespace"
                " where attname = 'team_id' and not attisdropped and c.relkind in ('r', 'p')"
                " and not c.relrowsecurity and n.nspname not in ('core', 'jobs')"
            )
        },
        kinds=listed("collect.kinds", "kind"),
        platforms=listed("shops.platforms", "code"),
        actions=dict(
            a.split(" ") for a in listed("submit.actions", "action || ' ' || put_by", "not stopped")
        ),
        metrics=listed("library.metrics", "code || '（' || owner || '）'"),
    )


def database_matches(f: Found, db: Facts) -> list[str]:
    bad = [
        f"视图 {v} 没写 security_invoker = true。不写就用建表账号的眼睛看，所有团队的行都会露出来。"
        "改法：create view … with (security_invoker = true) as …"
        for v in sorted(db.unsafe)
    ]
    bad += [
        f"表 {t} 有 team_id，没装团队隔离，谁都看得到全部。在建表文件里加一句 call core.team_table"
        for t in sorted(db.open_tables)
    ]
    mine = {t for c in f.cards.values() for t in c.tables}
    for t in sorted((db.tables - mine) | {v for v in db.views if v.split(".")[0] in f.gone}):
        owner = t.split(".")[0]
        if owner in f.gone:
            bad.append(f"{owner} 拆了，库里还有它的 {t}。加一个迁移删掉")
        elif owner != "core":
            bad.append(f"库里有表 {t}，没有哪个模块登记它。写进 {owner}/card.py 的 tables")
    for t in sorted(mine - db.tables):
        bad.append(f"{t.split('.')[0]}/card.py 登记了表 {t}，库里没有。补迁移，或者删掉登记")
    known = db.tables | db.views.keys() | db.functions
    for x in f.links:
        if x.target in f.dropped and ".py:" not in x.where:
            continue  # 旧迁移建的，后来的迁移删了
        if x.how in ("读", "写", "调") and x.owner in f.cards and x.target not in known:
            bad.append(f"{x.where} 用了 {x.target}，库里没有。看看是不是改了名")
    handled = {k for c in f.cards.values() for k in c.handles}
    sends = {a for p in f.platforms.values() for a in p.actions}
    puts = {f"{name}（{me}）" for what, name, me in f.said if what == "列表上的数"}
    for (what, name, me), at in sorted(f.said.items()):
        if "动作" in what and name not in db.actions:
            bad.append(f"{at} 要做动作 {name}，没有登记进 submit.actions，或者已经停用")
        elif what == "动作" and (owner := db.actions[name]) != me:
            bad.append(
                f"{at} {me} 往账本里放了 {name}，登记的是只归 {owner} 放。"
                f"改法：调 {owner}/public.py，把想要的递给它，由它来定"
            )
    for name, owner in sorted(db.actions.items()):
        if owner not in f.cards:
            bad.append(f"动作 {name} 登记的是归 {owner} 放，没有这一块。看看 put_by 是不是写错了")
    for what, table, listed, written_in, missing in (
        (
            "收件箱里的种类",
            "collect.kinds",
            db.kinds,
            handled,
            "没有模块写 handles 认领，采到了也没人写",
        ),
        (
            "平台",
            "shops.platforms。不是能开店的，比如飞书、AI，放 outside/",
            db.platforms,
            f.platforms.keys(),
            "platforms/ 下面没有它的文件夹",
        ),
        (
            "动作",
            "submit.actions，或者已经停用",
            db.actions.keys(),
            sends,
            "没有一个平台的 send.py 写了怎么交，点了也没人做",
        ),
        (
            "列表上的数",
            "library.metrics，或者登记的不是这一块算的",
            db.metrics,
            puts,
            "没有哪一块往里放，页面上永远是“还没算”。拆了的，在它的迁移里 call library.drop_metric",
        ),
    ):
        for k in sorted(listed ^ written_in):
            bad.append(f"{what} {k}，" + (missing if k in listed else f"没有登记进 {table}"))
    return bad


def blocks_work(cards: Mapping[str, Card], now: Mapping[str, Contract]) -> list[str]:
    """页面上的每一块，都要有自己模块的一个读接口。"""
    bad = []
    for name, card in cards.items():
        for b in card.blocks:
            path = b.url.split("?")[0]
            if not any(key.startswith(f"接口 GET {path} 返回") for key in now[name]):
                bad.append(f"{name}/card.py 的页面块“{b.title}”要调 {b.url}，{name} 没有这个接口")
    return bad


def contracts(cards: Mapping[str, Card], db: Facts) -> dict[str, Contract]:
    """现在的合同，一个模块一份：接口、事件、任务、视图的列。每样一行，好比对。"""
    from sim.wiring.core.web import make_app

    out: dict[str, Contract] = {name: {} for name in (*cards, "core")}
    api = make_app().openapi()
    defs = api.get("components", {}).get("schemas", {})
    for path, methods in api["paths"].items():
        module = path.split("/")[2]
        for method, op in methods.items():
            if module not in out:
                continue
            at = f"接口 {method.upper()} {path}"
            for p in op.get("parameters", []):
                out[module][f"{at} 要 {p['name']}"] = _need(p.get("required"), _kind(p["schema"]))
            body = op.get("requestBody")
            if body:
                for where, kind in _flat(body["content"]["application/json"]["schema"], defs):
                    needed = not kind.endswith(MAYBE)
                    out[module][f"{at} 收 {where}"] = _need(needed, kind.removesuffix(MAYBE))
            ok = op["responses"]["200"]["content"]["application/json"]["schema"]
            for where, kind in _flat(ok, defs):
                out[module][f"{at} 返回 {where}"] = kind
    for name, card in cards.items():
        for event, spec in card.emits.items():
            fields = ["ids", *(["team_id"] if spec.per_team else []), *spec.added]
            for f in fields:
                out[name][f"事件 {event} 带 {f}"] = "编号"
        for run in card.jobs:
            for f, p in runtime.takes(name, run).items():
                out[name][f"任务 {name}.{run} 收 {f}"] = _need(p.default is p.empty, "")
    for view, columns in db.views.items():
        for col, kind in columns.items():
            out.setdefault(view.split(".")[0], {})[f"视图 {view} 列 {col}"] = kind
    return out


def _need(required: object, kind: str) -> str:
    return f"{'必填' if required else '可不给'} {kind}".strip()


def _kind(s: Mapping[str, Any]) -> str:
    if "anyOf" in s:
        return "|".join(sorted(_kind(x) for x in s["anyOf"]))
    if "$ref" in s:
        return str(s["$ref"]).split("/")[-1]
    return str(s.get("format") or s.get("type") or "随便")


def _flat(s: Mapping[str, Any], defs: Mapping[str, Any], at: str = "") -> list[tuple[str, str]]:
    """把一层套一层的形状摊平：[].cost_cents 是 integer|null。"""
    if "$ref" in s:
        s = defs[str(s["$ref"]).split("/")[-1]]
    if "anyOf" in s:
        real = [x for x in s["anyOf"] if x.get("type") != "null"]
        if len(real) == 1 and "$ref" in real[0]:
            return [(at or "整个", "可以是空"), *_flat(real[0], defs, at)]
        return [(at or "整个", _kind(s))]
    if s.get("type") == "array":
        return _flat(s["items"], defs, f"{at}[]")
    if s.get("type") == "object" and "properties" in s:
        must = set(s.get("required", []))
        out = []
        for name, p in s["properties"].items():
            for where, kind in _flat(p, defs, f"{at}.{name}" if at else name):
                out.append((where, kind if name in must else kind + MAYBE))
        return out
    return [(at or "整个", _kind(s))]


def contract_kept(old: Contract, new: Contract, retired: Mapping[str, str]) -> list[str]:
    """加可以，删、改名、改类型、加必填的都不行。"""
    bad = []
    for key, was in old.items():
        if key in retired:
            continue
        if key not in new:
            bad.append(
                f"合同里的“{key}”没有了。别人可能正在用，排着的旧任务也还会带着它来。改名等于删。"
                "改法：旧的留着，另加一个新的；真没人用了，写进 contracts/retired.json，说明为什么"
            )
        elif new[key] != was:
            bad.append(f"合同里的“{key}”从“{was}”变成了“{new[key]}”。改法：旧的不动，另起一个名字")
    for key in new.keys() - old.keys():
        what = key.rsplit(" ", 2)[0]
        if new[key].startswith("必填") and any(k.rsplit(" ", 2)[0] == what for k in old):
            bad.append(f"“{key}”是新加的必填项。旧网页和排着的旧任务都不会给它。改法：给一个缺省值")
    return bad


def written(root: Path = ROOT) -> dict[str, dict[str, Any]]:
    """存着的合同。now 是现在的样子，old_jobs 是历来发布过的任务内容，每一条新代码都要能接。"""
    return {
        f.stem: json.loads(f.read_text())
        for f in sorted((root / "contracts").glob("*.json"))
        if f.stem != "retired"
    }


def _contracts_ok(new: Mapping[str, Contract], gone: Container[str] = ()) -> list[str]:
    """拆掉了的不对，那一份留着当记录。"""
    old = {name: c for name, c in written().items() if name not in gone}
    file = ROOT / "contracts" / "retired.json"
    retired = json.loads(file.read_text()) if file.exists() else {}
    bad = []
    for name in sorted(old.keys() | new.keys()):
        was, now = old.get(name, {}).get("now", {}), new.get(name, {})
        bad += contract_kept(was, now, retired)
        if fresh := sorted(now.keys() - was.keys()):
            bad.append(
                f"合同少了新加的 {len(fresh)} 项，比如“{fresh[0]}”。跑一次 checks --accept 写进去"
            )
    return bad


def accept(new: Mapping[str, Contract]) -> None:
    """只把新加的写进去。删掉、改掉的不收，照样报错。"""
    old = written()
    (ROOT / "contracts").mkdir(exist_ok=True)
    for name, now in new.items():
        was = old.get(name, {"now": {}, "old_jobs": []})
        jobs = was["old_jobs"]
        card = registry.current().cards.get(name)
        for run in card.jobs if card else ():
            job = {"task": f"{name}.{run}", "args": runtime.sample(name, run)}
            if job not in jobs:
                jobs = [*jobs, job]
        text = {"now": dict(sorted({**now, **was["now"]}.items())), "old_jobs": jobs}
        if text != was:
            (ROOT / "contracts" / f"{name}.json").write_text(_lines(text))


def _lines(c: Mapping[str, Any]) -> str:
    """一项一行，两个人同时加不容易撞。"""

    def one(x: object) -> str:
        return json.dumps(x, ensure_ascii=False)

    now = ",\n  ".join(f"{one(k)}: {one(v)}" for k, v in c["now"].items())
    jobs = ",\n  ".join(one(j) for j in c["old_jobs"])
    return f'{{\n "now": {{\n  {now}\n }},\n "old_jobs": [\n  {jobs}\n ]\n}}\n'


def lint(cwd: Path = ROOT.parents[1]) -> list[str]:
    """引用方向，交给 import-linter。"""
    tool = Path(sys.executable).parent / "lint-imports"
    config = "sim/wiring/importlinter.toml"
    done = subprocess.run(  # noqa: S603  # 命令是写死的
        [tool, "--config", config, "--no-cache"], cwd=cwd, capture_output=True, text=True
    )
    return (
        [] if done.returncode == 0 else [done.stdout.split("Broken contracts", 1)[-1].strip("\n -")]
    )


def everything(accept_new: bool = False) -> list[str]:
    if bad := static():
        return bad
    admin = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
    name = f"wiring_check_{os.getpid()}"
    try:
        database.create(admin, name)
        with psycopg.connect(database.at(admin, name)) as conn:
            db = facts(conn)
    finally:
        database.drop(admin, name)
    found = links.scan()
    try:
        new = contracts(found.cards, db)
    except registry.BadWiring as e:
        return e.problems
    if accept_new:
        accept(new)
        (ROOT / "map.md").write_text(picture.draw(found))
    bad = [*database_matches(found, db), *blocks_work(found.cards, new)]
    bad += [*_contracts_ok(new, found.gone), *lint()]
    if (ROOT / "map.md").read_text() != picture.draw(found):
        bad.append("map.md 和代码对不上。跑一次 checks --accept 重画")
    return bad


if __name__ == "__main__":
    problems = everything("--accept" in sys.argv)
    print("\n".join(f"不行：{p}" for p in problems) or "接线没问题")
    sys.exit(bool(problems))
