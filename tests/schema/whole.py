"""整个结构一起看：分层、隔离、谁能碰什么、拔掉一块别的坏不坏。全是对着数据库自己的目录查，不靠人记得。"""
# ruff: noqa: E501

import re

import psycopg

from tests.schema.build import FILES, GROUPS, MODULES
from tests.schema.harness import boss, check, col, done, login, owner

HERE = "nspname = any(%(m)s)"
M = {"m": MODULES}


def ask(sql, **more):
    return boss.execute(sql, {**M, **more}).fetchall()


def names(sql, **more):
    return [r[0] for r in ask(sql, **more)]


def code(text):
    """去掉注释，和引号里的中文。"""
    return re.sub(r"--[^\n]*", "", text)


TABLES = names(
    f"select format('%%s.%%s', nspname, relname) from pg_class c join pg_namespace n on n.oid=relnamespace where {HERE} and relkind in ('r','p') and not relispartition order by 1"
)

# ===== 一、每个文件只建自己的，只用下面的 =====
PLAN = (FILES[0].parents[1] / "15-architecture.md").read_text(encoding="utf-8")
#: 别的块能往里加一行的：15 第四节登记的那几张表（写着用 call 的不算），和关掉一块的 core.switches
OPENED = {
    "core.switches",
    *re.findall(
        r"^\| `(\w+\.\w+)`(?!.*`call )", PLAN.split("\n## 四、")[1].split("\n## ")[0], re.M
    ),
}


def outside(me, whole):
    """一个文件里不守规矩的地方：开头不对，动了别人分区里的东西，名字没写全。"""
    text = code(whole)
    good = f"create schema {me};" in text and whole.startswith(f"-- 模块 {me}：")
    bad = [] if good else ["开头不对"]
    for built, altered, added, on in re.findall(
        r"create (?:table|view|function|procedure) (\S+?)[ (]|alter table (\S+)|insert into ([^\s(]+)|create trigger \w+ [^;]*? on (\S+)",
        text,
    ):
        n = built or altered or added or on
        if "." in n and "%" not in n and not n.startswith(f"{me}.") and added not in OPENED:
            bad.append(n)
    return bad + re.findall(r"create (?:table|view|function|procedure) ([a-z_]+)[ (]", text)


odd, up = [], []
for f in FILES:
    me, text = f.stem[3:], code(f.read_text(encoding="utf-8"))
    odd += [(me, x) for x in outside(me, f.read_text(encoding="utf-8"))]
    up += [
        (me, x)
        for x in re.findall(rf"\b({'|'.join(MODULES)})\.[a-z_]+", text)
        if MODULES.index(x) > MODULES.index(me)
    ]
check("一个文件只建自己那个 schema 里的东西，名字都写全", odd == [], odd)
NEW = "-- 模块 messages：假的新一块\ncreate schema messages;\ncreate table messages.threads (id bigint);\n"
LISTED = "insert into submit.actions (action) values ('reply');\ninsert into core.switches(module) values ('messages');\n"
WRONG = {
    "insert into submit.gate default values;": ["submit.gate"],
    "insert into shops.shops(name) values ('x');": ["shops.shops"],
    "insert into library.metrics values ('x');": ["library.metrics"],
    "alter table submit.actions add column x int;": ["submit.actions"],
    "create table submit.extra (id int);": ["submit.extra"],
}
seen = {x: outside("messages", NEW + x) for x in WRONG}
check(
    "新加一块照 15 往登记表里加一行，不报；往别的表里加、改别人的表，照样报",
    outside("messages", NEW + LISTED) == [] and seen == WRONG,
    (outside("messages", NEW + LISTED), seen),
)
check("下面的文件一个字都不提上面的模块", up == [], up)
bare = [
    f.stem
    for f in FILES
    if re.search(
        r"set (?:local )?search_path *(?:=|to)(?! *pg_catalog)", code(f.read_text(encoding="utf-8"))
    )
]
check("没有一处把 search_path 设成别的", bare == [], bare)
missing = [
    m
    for m in MODULES
    if (
        m != "core"
        and not (FILES[0].parents[3] / "tests" / "schema" / f"{m}.py")
        .read_text(encoding="utf-8")
        .count(f'isolated("{m}")')
    )
    or not (FILES[0].parents[3] / "tests" / "schema" / f"{m}.py")
    .read_text(encoding="utf-8")
    .count("rights(")
]
check("每个模块都有同名的测试文件，都试过隔离、对过授权", missing == [], missing)

# ===== 二、表：属于哪个模块，装没装隔离 =====
#: 没有团队的表，为什么可以没有。加一张共用的，就要在这里写一行理由
SHARED = {
    "core.teams": "团队自己，按 id 隔离",
    "core.timed_tables": "登记表",
    "core.switches": "关着的模块。整个系统都关的没有团队；只对一个团队关的有自己的规则",
    "core.failures": "没做成的任务，只给看全部的人和后台",
    "core.done_jobs": "任务编号，没有内容，网页读不到",
    "core.site": "一行，程序账号都读不到",
    "core.health": "哪个程序还活着，磁盘还剩多少。和团队无关，网页账号读不到",
    "core.sealed": "密钥，网页只能交，只有后台能取，用完就删",
    "shops.platforms": "登记表",
    "shops.exits": "出口大家共用，地址读不回来，网页改不了",
    "shops.calls": "平台的次数，网页读不到",
    "shops.holds": "同上",
    "collect.kinds": "登记表",
    "collect.purposes": "登记表",
    "collect.reasons": "登记表",
    "collect.lines": "出口线路大家共用，代理地址读不回来",
    "collect.workers": "采集进程大家共用，口令读不回来",
    "collect.pace": "一条线路一个总闸",
    "collect.pace_log": "同上",
    "collect.inbox": "原件，网页读不到",
    "catalog.sites": "登记表",
    "catalog.products": "公开的商品资料，大家共用",
    "catalog.product_details": "同上",
    "catalog.product_signals": "同上",
    "catalog.rank_roots": "大类的名字",
    "catalog.offers": "默认邮编的大家共用；买家邮编的有自己的规则",
    "catalog.offer_obs": "历史，不写是哪一批。默认邮编的大家共用；买家邮编的有自己的规则",
    "submit.actions": "登记表",
    "submit.removal_sources": "登记表",
    "submit.gate": "总闸只有一个",
    "library.metrics": "登记表",
    "library.product_search": "网页读不到，只能通过函数",
}
stray = names(
    "select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace where relkind in ('r','p','v','m','f') and nspname !~ '^pg_' and nspname<>'information_schema' and not nspname = any(%(m)s)"
)
check(f"{len(TABLES)} 张表都在 {len(MODULES)} 个模块里，外面一张都没有", stray == [], stray)
POL = ask(
    "select schemaname||'.'||tablename, policyname, cmd, roles::text, qual, with_check from pg_policies where schemaname = any(%(m)s)"
)
MINE = "(team_id = ( SELECT core.current_team() AS current_team))"
TEAM = {
    ("one_team", "ALL", "{eqe_g_team}", MINE, MINE),
    ("all_teams", "SELECT", "{eqe_g_all}", "true", None),
}
by = {t: {p[1:] for p in POL if p[0] == t} for t in TABLES}
isolated = {t for t in TABLES if by[t] >= TEAM}
extra = {t: by[t] - TEAM for t in isolated if by[t] - TEAM}
check(
    "每张表要么装了统一的隔离（规则原文一字不差，两条都在），要么在“共用表”名单里写了理由",
    set(TABLES) - isolated == set(SHARED),
    (sorted(set(TABLES) - isolated - set(SHARED)), sorted(set(SHARED) - (set(TABLES) - isolated))),
)
check(
    "跨团队干活的那条规则，只给了采集接口和写入者，只在它们要写的表上；另有“放一放”“推过没有”两张给后台",
    all(
        p[0] == "across"
        and set(p[2][1:-1].split(","))
        <= ({"eqe_g_worker"} if t.startswith("board.") else {"eqe_g_collect", "eqe_g_apply"})
        for t, ps in extra.items()
        for p in ps
    )
    and set(extra)
    == {
        "collect.batches",
        "collect.packages",
        "collect.turns",
        "collect.batch_log",
        "collect.files",
        "catalog.searches",
        "catalog.found",
        "board.snoozes",
        "board.pushes",
    },
    extra,
)
check(
    "共用表里只有五张另有规则：团队自己、报价和它的历史、关着的模块、没做成的任务",
    {
        t: sorted(p[3] for p in by[t] if p[0] in ("one_team", "shared_or_mine"))
        for t in SHARED
        if by[t]
    }
    == {
        "core.teams": ["(id = ( SELECT core.current_team() AS current_team))"],
        "core.switches": [
            "((team_id IS NULL) OR (team_id = ( SELECT core.current_team() AS current_team)))"
        ],
        "core.failures": [],
        "catalog.offers": [
            "((for_team IS NULL) OR (for_team = ( SELECT core.current_team() AS current_team)))"
        ],
        "catalog.offer_obs": [
            "((for_team IS NULL) OR (for_team = ( SELECT core.current_team() AS current_team)))"
        ],
    },
)
check(
    "除了报价、它的历史、关着的模块那三条，规则里没有“或者”；每个账号每张表最多一条",
    sorted(p[0] for p in POL if " or " in str(p[4]).lower())
    == ["catalog.offer_obs", "catalog.offers", "core.switches"]
    and ask(
        "select 1 from (select schemaname, tablename, r from pg_policies, unnest(roles) r group by 1,2,3 having count(*)>1) x"
    )
    == [],
)
off = names(
    f"select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace join pg_attribute a on a.attrelid=c.oid and attname in ('team_id','for_team') where {HERE} and relkind in ('r','p') and not relrowsecurity"
)
check("凡是有团队那一列的表，都真的打开了隔离", off == [], off)

# ===== 三、按天按月分的，都登记了 =====
parted = set(
    names(
        f"select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace where {HERE} and relkind='p'"
    )
)
listed = set(names("select parent::text from core.timed_tables"))
check(
    f"按天按月分开存的 {len(parted)} 张表，和登记的一张不差：登记漏了的会没有下个月，没有人发现",
    parted == listed and len(parted) > 5,
    parted ^ listed,
)

# ===== 四、视图和函数 =====
VIEWS = names(
    f"select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace where {HERE} and relkind='v' order by 1"
)
bad = names(
    f"select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace where {HERE} and relkind in ('v','m') and not coalesce('security_invoker=true' = any(reloptions), false)"
)
check(
    f"{len(VIEWS)} 个视图都按查的人算（security_invoker），不会露出全部团队",
    bad == [] and len(VIEWS) >= 5,
    bad,
)
check("给别人看的视图都叫 pub_ 开头", [v for v in VIEWS if ".pub_" not in v] == [])
FN = {
    r[0]: (r[1], code(r[2]), r[3], r[4])
    for r in ask(
        f"select p.oid::regprocedure::text, nspname, pg_get_functiondef(p.oid), prosecdef, coalesce(proconfig::text,'') from pg_proc p join pg_namespace n on n.oid=pronamespace where {HERE} and prokind in ('f','p')"
    )
}
SCH = "|".join(MODULES)
writes, reads = [], []
for name, (me, text, _, _) in FN.items():
    writes += [
        (name, x[0])
        for x in re.findall(
            rf"(?:insert into|update|delete from|truncate(?: table)?|merge into|lock table)\s+(?:only\s+)?(({SCH})\.\w+)",
            text,
            re.I,
        )
        if x[1] != me
    ]
    reads += [
        (name, f"{s}.{n}")
        for s, n in re.findall(rf"\b({SCH})\.(\w+)", text)
        if s != me
        and not n.startswith("pub_")
        and not (s == "core" and n in ("current_team", "deny", "add_part", "is_on", "site_ok"))
    ]
check(f"{len(FN)} 个函数，没有一个写别的模块的表", writes == [], writes)
check("函数要读别的模块，只读它的 pub_ 视图，或者问 core 开着没有、认过没有", reads == [], reads)
trig = ask(
    """select tgrelid::regclass::text, p.oid::regprocedure::text from pg_trigger t join pg_proc p on p.oid=tgfoid join pg_namespace n on n.oid=pronamespace join pg_class c on c.oid=tgrelid
        where not tgisinternal and nspname <> 'core' and relnamespace <> pronamespace"""
)
check("触发器只用自己模块的函数，或者 core 的“碰到就拒绝”", trig == [], trig)
loose = [
    n for n, (_, _, definer, conf) in FN.items() if definer and "search_path=pg_catalog" not in conf
]
check("用建表账号身份跑的函数，都把 search_path 锁成 pg_catalog", loose == [], loose)
other = ask(
    f"""select distinct c.oid::regclass::text, r.oid::regclass::text from pg_rewrite w join pg_class c on c.oid=w.ev_class join pg_namespace n on n.oid=c.relnamespace
         join pg_depend d on d.classid='pg_rewrite'::regclass and d.objid=w.oid and d.refclassid='pg_class'::regclass join pg_class r on r.oid=d.refobjid
         where {HERE} and r.relnamespace<>c.relnamespace"""
)
check("公开视图只从自己模块的表里取", other == [], other)
fk = [
    (a, b)
    for a, b in ask(
        "select distinct conrelid::regclass::text, confrelid::regclass::text from pg_constraint where contype='f' and conparentid=0"
    )
    if MODULES.index(b.split(".")[0]) > MODULES.index(a.split(".")[0])
]
check("外键只往下指", fk == [], fk)

#: 公开视图的列是合同：只许加，不许少，不许改名改类型。加了新列不用动这里
PUB = """shops.pub_shops id:bigint team_id:bigint platform:text name:text status:text platform_state:text payment_state:text goes_by:text in_plan:boolean sell_off:boolean setup_limit:integer items_checked_from:timestamptz items_checked_to:timestamptz stock_checked_from:timestamptz stock_checked_to:timestamptz currency:text quota:text old_runs_it:boolean
shops.pub_platforms code:text label:text needs_shipnode:boolean counts_by:text
collect.pub_batches id:bigint team_id:bigint shop_id:bigint no:text kind:text purpose:text lane:smallint state:text site:text scope:text n_total:integer n_reused:integer n_ok:integer n_partial:integer n_gone:integer n_failed:integer created_at:timestamptz finished_at:timestamptz
collect.pub_batch_log team_id:bigint batch_id:bigint key:text scope:text outcome:text reason:text missing:text[] seen_at:timestamptz
collect.pub_purposes purpose:text label:text kind:text lane:smallint needs:text[] gives:text[] max_age:interval
collect.pub_reasons code:text label:text
catalog.pub_products id:bigint site:text code:text title:text brand:text brand_key:text category_id:bigint image:text review_hash:text seen_at:timestamptz
catalog.pub_offers id:bigint product_id:bigint site:text zip:text for_team:bigint price_cents:integer ship_cents:integer prime_free:boolean cost_cents:integer up_cents:integer stock:integer stock_state:text days:smallint channel:text condition:text seller_id:text missing:text[] seen_at:timestamptz tried_at:timestamptz outcome:text reason:text gone_at:timestamptz
catalog.pub_home_offers product_id:bigint cost_cents:integer up_cents:integer stock:integer stock_state:text days:smallint seen_at:timestamptz gone_at:timestamptz currency:text
listings.pub_listings id:bigint team_id:bigint shop_id:bigint sku:text product_id:bigint own_key:text source_kind:text want:text locked_at:timestamptz dead_at:timestamptz replaced_at:timestamptz moved_at:timestamptz seen_state:text item_id:text title:text price_cents:integer stock:integer missing_since:timestamptz set_price_cents:integer set_stock:integer set_at:timestamptz problem:text sold_30:integer first_seen_at:timestamptz"""
want = {(v, c) for line in PUB.splitlines() for v, *cs in [line.split()] for c in cs}
got = {
    (v, f"{c}:{t.replace('timestamp with time zone', 'timestamptz')}")
    for v, c, t in ask(
        f"select c.oid::regclass::text, attname::text, format_type(atttypid, atttypmod) from pg_class c join pg_namespace n on n.oid=relnamespace join pg_attribute a on a.attrelid=c.oid and attnum>0 where {HERE} and relkind='v'"
    )
}
check("公开视图的列只许加：原来有的一列不少，类型没变", want <= got, sorted(want - got))
check(
    "每个公开视图都写进了合同",
    {v for v, _ in got} == {v for v, _ in want},
    {v for v, _ in got} ^ {v for v, _ in want},
)

# ===== 五、谁能碰什么 =====
mine = names(
    f"select c.oid::regclass::text||' '||r.rolname from pg_class c join pg_namespace n on n.oid=relnamespace, pg_roles r where {HERE} and r.rolname = any(%(who)s) and pg_has_role(r.oid, c.relowner, 'member')",
    who=[login(x) for x in ("web", "worker", "collector", "apply")]
    + [f"eqe_g_{g}" for g in GROUPS],
)
check("网页、后台、采集接口、写入者都不是建表账号", mine == [], mine)
CAN = names(
    f"""select g||' '||c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace, unnest(array['eqe_g_collect','eqe_g_apply','eqe_g_audit']) g
         where {HERE} and relkind in ('r','p','v') and (has_any_column_privilege(g, c.oid, 'select,insert,update,references') or has_table_privilege(g, c.oid, 'delete,truncate,trigger'))"""
)
reach = {
    g: {x.split()[1] for x in CAN if x.split()[0] == g}
    for g in ("eqe_g_collect", "eqe_g_apply", "eqe_g_audit")
}
check(
    "采集接口只碰得到 collect 里的表：商品、订单、店铺、登记簿、账本、商品库一张都碰不到",
    {t.split(".")[0] for t in reach["eqe_g_collect"]} == {"collect"}
    and "collect.batch_log" not in reach["eqe_g_collect"],
    sorted(reach["eqe_g_collect"]),
)
#: 03 第一节写着“逐列写明”。整张给的，只有这几张，加一张就要在这里写一行理由
WHOLE = {
    "submit.pending_changes insert": "一行就是人要交的一件事，落定就删",
    "submit.pending_changes update": "同上。占着位的，网页改不了",
    "collect.batches insert": "网页排一批",
    "collect.packages insert": "同上",
    "catalog.searches insert": "同上",
}
given = set(
    names(
        f"select c.oid::regclass::text||' '||p from pg_class c join pg_namespace n on n.oid=relnamespace, unnest(array['insert','update']) p where {HERE} and relkind in ('r','p') and has_table_privilege('eqe_g_team', c.oid, p)"
    )
)
check(
    "网页能写哪几列都逐列写明；整张给的只有名单里那几张",
    given <= set(WHOLE) and "submit.pending_changes update" in given,
    given ^ set(WHOLE),
)
CARDS = re.findall(
    r"\b([a-z]+) {2,}\S", PLAN.split("\n## 二、")[1].split("```text")[1].split("```")[0]
)
strange = names(
    "select action||' '||put_by from submit.actions where not put_by = any(%(c)s) union all select code||' '||owner from submit.removal_sources where not owner = any(%(c)s)",
    c=CARDS + MODULES,
)
check(
    "每一种动作归哪一块放、每一个来源是哪一块提的，写的都是真有的块：15 第二节那几块，或者有自己的建表文件",
    len(CARDS) >= 14 and strange == [],
    (CARDS, strange),
)
tried = []
for t in [*TABLES, *VIEWS]:
    if t.startswith("collect."):
        continue
    try:
        col.execute(f"select * from {t} limit 0")
        tried.append(t)
    except psycopg.errors.InsufficientPrivilege:
        pass
check(
    f"用采集接口的账号真去读一遍，别的模块 {len([*TABLES, *VIEWS]) - sum(t.startswith('collect.') for t in [*TABLES, *VIEWS])} 张全被拒",
    tried == [],
    tried,
)
check(
    "写入者只碰得到 collect 和 catalog，另外只能看哪一块关着",
    {t.split(".")[0] for t in reach["eqe_g_apply"] - {"core.switches"}} == {"collect", "catalog"}
    and not reach["eqe_g_apply"]
    & {"collect.lines", "collect.workers", "collect.pace", "collect.turns"},
    sorted(reach["eqe_g_apply"]),
)
check(
    "审核账号现在只碰得到后台任务那两张记录",
    reach["eqe_g_audit"] == {"core.failures", "core.done_jobs"},
    reach["eqe_g_audit"],
)
wr = names(
    f"""select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace where {HERE} and relkind in ('r','p','v')
         and (has_any_column_privilege('eqe_g_all', c.oid, 'insert,update') or has_table_privilege('eqe_g_all', c.oid, 'delete,truncate'))"""
)
check("看全部的账号一个写的权限都没有", wr == [], wr)
part = names(
    f"""select c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=relnamespace, unnest(%(g)s::text[]) g where {HERE} and relispartition and relkind='r'
         and (not relrowsecurity or has_any_column_privilege(g, c.oid, 'select,insert,update') or has_table_privilege(g, c.oid, 'delete,truncate'))""",
    g=[f"eqe_g_{g}" for g in GROUPS],
)
check("每天每月的小表谁都不能绕过大表直接碰", part == [], part)
CALL = """collect.claim(text,smallint[],interval,boolean) collect
collect.renew(text,bigint[],integer[],interval) collect
collect.let_go(text) collect
collect.hand_back(text,bigint[],integer[]) collect
collect.no_twins(text[]) team collect apply
catalog.fixing(regclass) apply
catalog.clear_rises(bigint,integer) worker
core.add_part(regclass,date) worker
core.current_team() team all collect apply audit
core.is_on(text,bigint) team all collect apply audit
core.put_counts(text,text,text[],bigint[],integer[]) worker
core.put_sealed(text,text,bytea,text) team
core.report_health(text,boolean,text,text) team worker collect apply audit watch
core.drop_part(regclass,date) worker
core.parts_todo() worker
core.site_kind() team all collect apply audit watch
core.site_ok() team all collect apply audit watch
library.copy_offers(bigint[]) worker
library.put_metric(text,bigint[],integer[]) worker
library.put_metric_own(text,text[],integer[]) worker
library.refresh_words(bigint[]) worker
library.search_titles(text,integer) team
library.search_titles_all(text,integer) all
library.titles_hit(bigint[],text) team
library.titles_hit_all(bigint[],text) all
listings.lock_listings(bigint[]) team
listings.put_sold(bigint[],integer[]) worker
orders.lock_orders(bigint[]) team
orders.put_bought(bigint[],integer[]) team
orders.recalc_orders(bigint[]) team
shops.take_call(text,text,integer,interval,integer) worker
work.clear_runs(integer) worker"""
may = {
    (f, g[6:])
    for f, g in ask(
        f"select p.oid::regprocedure::text, g from pg_proc p join pg_namespace n on n.oid=pronamespace, unnest(%(g)s::text[]) g where {HERE} and has_function_privilege(g, p.oid, 'execute')",
        g=[f"eqe_g_{g}" for g in GROUPS],
    )
}
exp = {(f, g) for line in CALL.splitlines() for f, *gs in [line.split()] for g in gs}
check(
    "谁能调哪个函数，和清单一字不差；没有谁都能调的",
    may == exp,
    (sorted(may - exp), sorted(exp - may)),
)

# ===== 六、拔掉一块，别的坏多少 =====
OBJ = """select 'table '||c.oid::regclass::text, nspname from pg_class c join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and relkind in ('r','p') and not relispartition
 union all select 'view '||c.oid::regclass::text, nspname from pg_class c join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and relkind='v'
 union all select 'function '||p.oid::regprocedure::text, nspname from pg_proc p join pg_namespace n on n.oid=pronamespace where nspname = any(%(m)s)
 union all select 'column '||c.oid::regclass::text||'.'||attname, nspname from pg_attribute a join pg_class c on c.oid=attrelid join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and relkind in ('r','p','v') and not relispartition and attnum>0 and not attisdropped
 union all select 'constraint '||c.oid::regclass::text||' '||conname, nspname from pg_constraint k join pg_class c on c.oid=conrelid join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and contype='f' and not relispartition
 union all select 'trigger '||c.oid::regclass::text||' '||tgname, nspname from pg_trigger t join pg_class c on c.oid=tgrelid join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and not tgisinternal and not relispartition
 union all select 'policy '||schemaname||'.'||tablename||' '||policyname, schemaname from pg_policies where schemaname = any(%(m)s)
 union all select 'default '||c.oid::regclass::text||' '||adnum, nspname from pg_attrdef d join pg_class c on c.oid=adrelid join pg_namespace n on n.oid=relnamespace where nspname = any(%(m)s) and not relispartition"""
before = set(ask(OBJ))
lost = {}
for m in MODULES:
    try:
        with owner.transaction():
            owner.execute("set local client_min_messages = error")
            owner.execute(f"drop schema {m} cascade")
            gone = before - set(owner.execute(OBJ, M).fetchall())
            # plpgsql 函数里提到它的，数据库不记，要自己找
            gone |= {
                (f"text {n}", me)
                for n, (me, text, *_) in FN.items()
                if me != m and re.search(rf"\b{m}\.\w", text)
            }
            lost[m] = sorted((o, s) for o, s in gone if s != m)
            if m != "core":
                lost[m] += [
                    ("每天建小表的清单", "core")
                    for r in owner.execute("select * from core.parts_todo()")
                ]
            raise psycopg.Rollback()
    except psycopg.Error as e:
        lost[m] = [(str(e).splitlines()[0], "出错")]
for m in MODULES:
    hit = sorted({s for _, s in lost[m]}, key=lambda s: MODULES.index(s) if s in MODULES else -1)
    print(f"      拔掉 {m}：别的模块坏 {len(lost[m])} 处 {hit or ''}")  # noqa: T201
LEAVES = ("work", "submit", "library", "orders", "board")
check(
    f"拔掉一块再放回去：{'、'.join(LEAVES)} 拿掉以后，别的模块一处都不坏",
    all(lost[m] == [] for m in LEAVES),
    {m: lost[m][:5] for m in LEAVES if lost[m]},
)
down = {
    m: [x for x in lost[m] if x[1] not in MODULES or MODULES.index(x[1]) < MODULES.index(m)]
    for m in MODULES
}
check(
    "拿掉哪一块，坏的都只在它上面，下面的照旧",
    not any(down.values()),
    {m: x[:3] for m, x in down.items() if x},
)
hard = {
    m: [x for x, s in lost[m] if s != m and x.startswith(("table", "view", "column"))]
    for m in MODULES
    if m != "core"
}
check(
    "除了 core，拿掉哪一块，别人都只断外键、函数读不到它的视图，不丢表、不丢列、不丢视图",
    not any(hard.values()),
    {m: x[:3] for m, x in hard.items() if x},
)
check("拔完放回来，和原来一样", set(ask(OBJ)) == before)

done()
