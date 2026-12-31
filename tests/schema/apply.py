"""写入者真正用的那几条 SQL（docs/plan/schema/apply.sql），从排队、领活、交结果，一直跑到这一批做完。

这里的 write() 就是写入者的一步：领一份，照文件里写的次序跑完，提交。程序照抄同一份 SQL。
"""
# ruff: noqa: E501

import json
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import dict_row

from tests.schema.build import MODULES, SCHEMA
from tests.schema.harness import (
    Tx,
    boss,
    check,
    col,
    conn,
    done,
    new_uuid,
    one,
    owner,
    pretend,
    put,
    rows,
    together,
    two_teams,
    web,
    worker,
)

SQL = {
    m[1]: m[2]
    for m in re.finditer(
        r"^-- name: (\w+)\n(.*?)(?=^-- name: |\Z)",
        (SCHEMA / "apply.sql").read_text(encoding="utf-8"),
        re.S | re.M,
    )
}
# ===== 每一段归一块，只碰自己的 =====
NAMES = "|".join(MODULES)
odd = []
for name, text in SQL.items():
    first, body = text.split("\n", 1)[0], re.sub(r"--[^\n]*", "", text)
    me = first[5:12]
    if not re.match(r"-- 归 (collect|catalog)。.", first):
        odd.append((name, first))
        continue
    odd += [
        (name, f"{m}.{t}")
        for m, t in re.findall(rf"\b({NAMES})\.(\w+)", body)
        if m != me and not (MODULES.index(m) < MODULES.index(me) and t.startswith("pub_"))
    ]
check(
    "每一段写明归 collect 还是 catalog；归哪块就只碰哪块的表，看下面那块只读公开视图",
    odd == [],
    odd,
)

HEAD = (SCHEMA / "apply.sql").read_text(encoding="utf-8").split("-- name: ")[0]
#: 哪几种报错号算数据库断了。照 apply.sql 开头那一句，不另抄一份
STARTS, EXACT = re.findall(r"报错号是 ([\w、]+) 开头，或者是 (\w+)：", HEAD)[0]


def down(e):
    """是数据库断了，还是这一份写不进去。断了的不算这一份的错，连上再来。"""
    if code := getattr(e, "sqlstate", None):
        return code.startswith(tuple(STARTS.split("、"))) or code == EXACT
    return isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError))


TRANSLATE = 1  # 写入者自己翻译的版本
DAY = "(now() at time zone 'utc')::date"


def run(k, name, **params):
    """跑文件里的一条，返回一行一个字典。"""
    with k.cursor(row_factory=dict_row) as c:
        c.execute(SQL[name], params)
        return c.fetchall() if c.description else []


#: 昨天。历史按月分开存，写死一个日子，过几个月就没有那张小表了
YDAY = datetime.now(UTC).date() - timedelta(days=1)


def when(x):
    return x.isoformat() if isinstance(x, datetime) else f"{YDAY} {x}+00"


# ===== 一头：排队 =====
def pack(k, b, keys, team=1, purpose="upload", scope="10001", args="{}", after=None):
    """往一批里装一次。返回那一批的状态、装了几个、是哪几包；撤了的一批返回空。"""
    use = {"team": team, "batch": b, "purpose": purpose, "scope": scope}
    got = run(k, "pack", **use, codes=keys, args=args, after=after)
    return got[0] if got else None


def batch(
    keys, purpose="upload", scope="10001", site="US", team=1, kind="product", lane=1, after=None
):
    """建一批，排好名单。返回批次号和几个包。"""
    with Tx(web, team) as k:
        b = k.execute(
            "insert into collect.batches(team_id,kind,purpose,lane,site,scope) values (%s,%s,%s,%s,%s,%s) returning id",
            (team, kind, purpose, lane, site, scope),
        ).fetchone()[0]
        got = pack(k, b, keys, team, purpose, scope, after=after)
        run(k, "filled", team=team, batch=b)
    return b, got["packages"]


# ===== 中间：采集进程 =====
def claim(loose=True):
    """领一包。测试里几点采的多半写死在昨天，所以把“几点以后采到的才算数”放宽；要试它的写 loose=False。"""
    with Tx(col) as k:
        r = k.execute(
            "select id, lease, lane, kind, keys from collect.claim('w1','{0,1,2}')"
        ).fetchone()
    if r and loose:
        pretend("update collect.packages set need_after='2020-01-01' where id=%s", (r[0],))
    return r


def item(key, at="10:00", outcome="ok", **more):
    """一个商品页看到了什么。缺省是样样都有。"""
    if outcome != "ok":
        return {"key": key, "at": when(at), "outcome": outcome, **more}
    seen = {
        "title": f"demo {key}", "brand": "Acme", "brand_key": "acme", "image": "a.jpg", "images": ["a.jpg"], "content_hash": "h", "review_hash": "r", "bullets": ["好"], "manufacturer": "Acme", "description": "好", "specs": {"重量": "1"}, "category_id": 7,
        "price_cents": 1000, "ship_cents": 0, "prime_free": None, "stock": 5, "stock_state": "in_stock", "days": 3, "channel": "FBA", "condition": "new", "seller_id": "S1",
        "rating": 4.5, "reviews": 10, "rank": 77, "rank_root": "厨房", "missing": [],
    }  # fmt: skip
    return {"key": key, "at": when(at), "outcome": "ok", **seen, **more}


def hand(pkg, items, ver=7, fast_by=None, c=col):
    """采集进程交一份。返回这一份的编号。

    测试里几点采的多半写死在昨天，所以不写钟差，和旧采集器每天那份一样。要试钟差的自己写。
    """
    pid, lease, lane, kind, _ = pkg
    u = new_uuid()
    one(
        c,
        None,
        f"insert into collect.inbox(day,submit_id,package_id,lease,worker,lane,kind,format,n,parser_ver,fast_by,body) values ({DAY},%s,%s,%s,'w1',%s,%s,'json',%s,%s,%s,%s)",
        (u, pid, lease, lane, kind, len(items), ver, fast_by, json.dumps(items).encode()),
    )
    return u


# ===== 另一头：写入者 =====
def write(c=put, details=False):
    """领一份写进去。返回每一条的返回；收件箱空了返回空。写不进去的，照 apply.sql 开头写的办。"""
    with Tx(c) as k:
        got = run(k, "take")
        if not got:
            return None
        t = got[0]
        try:
            with k.transaction():
                return _write(k, t, details)
        except (psycopg.Error, ValueError, KeyError) as e:
            if down(e):
                raise
            why = str(e).splitlines()[0]
        if t["tries"] >= 2:
            for rest in (_one_by_one, _give_up):
                try:
                    with k.transaction():
                        return rest(k, t, why)
                except (psycopg.Error, ValueError) as e:
                    if down(e):
                        raise
        out = run(k, "failed", day=t["day"], submit=t["submit_id"], error=why, last=False)
        return {"failed": out}


def _open(k, t):
    """解开。只看解不解得开、是不是一个数组；里面写得对不对，一个一个写的时候再看。"""
    p = run(k, "package", package=t["package_id"])[0]
    data = json.loads(bytes(t["body"]))
    if not isinstance(data, list):
        raise ValueError("里面不是一个数组")
    return p, [{"scope": p["scope"], **x} for x in data]


def _settle(k, package, rows_):
    """没采到的，搜索那一行也要写上。搜成了的，前面已经写过。"""
    p = run(k, "package", package=package)[0]
    failed = [x for x in rows_ if x["outcome"] == "failed"]
    if p["kind"] != "product" and failed:
        run(k, "search_done", team=p["team_id"], rows=json.dumps(failed))
    return [] if p["closed"] else run(k, "settle", package=package, rows=json.dumps(rows_))


def _write(k, t, details):
    p, data = _open(k, t)
    out, use = _store(k, t, p, data)
    if details and t["kind"] != "product":
        ids = [x["product_id"] for x in out["search_found"] if not x["again"]]
        codes = [
            r[0]
            for r in k.execute(
                "select code from catalog.products where id = any (%s) order by id", (ids,)
            )
        ]
        pack(k, p["batch_id"], codes, p["team_id"], scope=p["scope"])
    out["settle"] = []
    if not p["closed"]:
        out["settle"] = run(k, "settle", package=t["package_id"], rows=json.dumps(use))
    run(k, "finish", day=t["day"], submit=t["submit_id"])
    return out


def _store(k, t, p, data):
    """clock 到 obs，或者搜索的那三句。返回每一句的返回，和改好的 rows。"""
    use = {"site": p["site"], "team": p["team_id"], "ver": t["parser_ver"] * 100 + TRANSLATE}
    fix = run(k, "clock", rows=json.dumps(data), day=t["day"], submit=t["submit_id"])[0]["rows"]
    names = ("search_products", "search_found", "search_done")
    if t["kind"] == "product":
        fix = run(k, "gaps", rows=json.dumps(fix), purpose=p["purpose"])[0]["rows"]
        names = (
            "products",
            "details",
            "rank_roots",
            "signals",
            "offers_seen",
            "offers_tried",
            "obs",
        )
    return {n: run(k, n, **use, rows=json.dumps(fix)) for n in names}, fix


def _one_by_one(k, t, why):
    """第三次还不行：一个一个写，好的照写，坏的记成“读不出来”，这一份标坏。"""
    p, data = _open(k, t)
    rows_, bad = [], []
    for x in data:
        try:
            with k.transaction():
                rows_ += _store(k, t, p, [x])[1]
        except psycopg.Error as e:
            if down(e):
                raise
            bad.append(f"{x.get('key')}：{str(e).splitlines()[0]}")
            if x.get("key"):
                rows_.append({"key": x["key"], "outcome": "failed", "reason": "parse_error"})
    done_ = _settle(k, t["package_id"], rows_)
    out = run(
        k, "failed", day=t["day"], submit=t["submit_id"], error="；".join(bad) or why, last=True
    )
    return {"failed": out, "settle": done_}


def _give_up(k, t, why):
    """整份解不开：那一包还没有结果的，都当没读出来。"""
    done_ = []
    for x in run(k, "unreadable", package=t["package_id"], lease=t["lease"]):
        done_ += _settle(k, x["package"], x["rows"])
    out = run(k, "failed", day=t["day"], submit=t["submit_id"], error=why, last=True)
    return {"failed": out, "settle": done_}


def lost(c=put):
    """写入者每 10 秒问一次的那一句：没有回音的拆成两半，拆到一个还没有的记成没采到。返回记了几个。"""
    with Tx(c) as k:
        got = run(k, "lost")
        for x in got:
            _settle(k, x["package"], x["rows"])
    return len(got)


def counts(b):
    """这一批：状态，要几个，直接用的、采到的、缺资料的、没有了的、没采到的。"""
    return rows(
        boss,
        None,
        "select state, n_total, n_reused, n_ok, n_partial, n_gone, n_failed from collect.batches where id=%s",
        (b,),
    )[0]


def offer(code, cols="cost_cents, up_cents", zip_="10001", site="US"):
    r = rows(
        web,
        1,
        f"select {cols} from catalog.pub_offers o join catalog.pub_products p on p.id=o.product_id where p.code=%s and p.site=%s and zip=%s",
        (code, site, zip_),
    )
    return r[0] if r else None


def log(b, key):
    r = rows(
        web,
        1,
        "select outcome, reason, missing, tries from collect.batch_log where batch_id=%s and key=%s",
        (b, key),
    )
    return r[0] if r else None


two_teams()

# ===== 新装好、没统计过的库，也不翻整张表 =====
#: 大表，和找它的时候必须给的那一列
BY = {"products": "code", "offers": "product_id", "product_details": "product_id", "product_signals": "product_id"}  # fmt: skip


def scans(node):
    """执行计划里碰这几张大表的每一步。"""
    if "Scan" in node["Node Type"] and node.get("Relation Name") in BY:
        yield node
    for x in node.get("Plans", ()):
        yield from scans(x)


def whole_scans(c, names):
    """哪几句会翻整张表，或者整个站点。只看计划，不执行。"""
    given = {"rows": json.dumps([{"key": f"B0PLAN{i:04d}", "scope": "10001"} for i in range(100)]), "site": "US", "team": 1, "ver": 1,
             "purpose": "upload", "scope": "10001", "codes": ["B0PLAN0001"], "after": None}  # fmt: skip
    out, seen_ = [], 0
    for name in names:
        plan = c.execute("explain (format json) " + SQL[name], given).fetchone()[0][0]["Plan"]
        for x in scans(plan):
            seen_ += 1
            if BY[x["Relation Name"]] not in x.get("Index Cond", ""):
                out.append((name, x["Node Type"], x.get("Index Cond")))
    return out, seen_


WRITES = ("products", "details", "signals", "offers_seen", "offers_tried", "obs")
got = [whole_scans(boss, (*WRITES, "reuse")), whole_scans(put, WRITES)]
check(
    "新装好、一行都没有的库上看执行计划：找商品、找报价都是拿着编号一个一个找，不翻整张表；写入者的账号也一样",
    [x[0] for x in got] == [[], []] and all(x[1] >= 7 for x in got),
    got,
)
SWITCH = [f"enable_{x}" for x in ("hashjoin", "mergejoin", "seqscan", "bitmapscan")]
got = [[one(c, None, f"show {x}") for x in SWITCH] for c in (put, web)]
check(
    "写入者的账号一登录，四种整张翻的走法就是关着的；网页的不关",
    got == [["off"] * 4, ["on"] * 4],
    got,
)

owner.execute(
    "insert into collect.lines(line,label,proxy_sealed,max_pages_per_s,max_opens_per_s,max_in_flight) values ('a','一号线路','\\x01',5,5,50)"
)
owner.execute(
    "insert into collect.workers(worker,token_hash,kinds,line) values ('w1','\\x01','{product,keyword,seller}','a')"
)
A, B, C, D, E = (f"B00000000{x}" for x in "ABCDE")

# ===== 一批从头走到尾 =====
b1, p1 = batch([A, B, A, C])
check(
    "名单里重复的只排一次，总数跟着返回的走",
    counts(b1)[:2] == ("running", 3) and len(p1) == 1,
    counts(b1),
)
pk = claim()
check("一包里的编号挨着放，次序不变", pk[4] == [A, B, C], pk)
hand(
    pk, [item(A), item(B, missing=["shot", "weight"]), item(C, price_cents=None, missing=["price"])]
)
r = write()
check(
    "一份写完：商品、长资料、评分、报价、历史都有了",
    [
        one(boss, None, f"select count(*) from catalog.{t}")
        for t in (
            "products",
            "product_details",
            "product_signals",
            "offers",
            "offer_obs",
            "rank_roots",
        )
    ]
    == [3, 3, 3, 3, 3, 1],
)
check(
    "够不够用照用途判：上传名单不看截图和重量，缺价格才算缺资料",
    (log(b1, B), log(b1, C)) == (("ok", None, None, 1), ("partial", None, ["price"], 1)),
    (log(b1, B), log(b1, C)),
)
check(
    "最后一个有了结果，这一批就是做完，数一个不差",
    counts(b1) == ("done", 3, 0, 2, 1, 0, 0) and r["settle"][0]["state"] == "done",
    counts(b1),
)
check("缺价格的，成本是空", offer(C) == (None, None))
check(
    "第一次采到的都要喊一声",
    [x["changed"] for x in r["offers_seen"]] == [True] * 3
    and [x["born"] for x in r["products"]] == [True] * 3,
)

# ===== 重交、晚到、重放 =====
hand(pk, [item(A), item(B), item(C, price_cents=None, missing=["price"])])
r = write()
check(
    "同一包又交一遍：数不变，历史不加，也不喊",
    counts(b1) == ("done", 3, 0, 2, 1, 0, 0)
    and one(boss, None, "select count(*) from catalog.offer_obs") == 3
    and r["products"] == []
    and not any(x["changed"] for x in r["offers_seen"]),
    (counts(b1), r),
)
b2, _ = batch([A])
hand(claim(), [item(A, "11:00", price_cents=1200)])
r = write()
check(
    "价变了，喊一声，说得出涨了多少",
    [x["changed"] for x in r["offers_seen"]] == [True] and offer(A) == (1200, 200),
    (r, offer(A)),
)
b3, _ = batch([A])
hand(claim(), [item(A, "09:00", price_cents=1, title="旧的")])
r = write()
check(
    "更早打开的页面晚到：盖不掉新的，不喊；历史照记；这一批照样算完",
    offer(A) == (1200, 200)
    and (r["products"], r["offers_seen"]) == ([], [])
    and counts(b3) == ("done", 1, 0, 1, 0, 0, 0)
    and one(
        web,
        1,
        "select count(*) from catalog.offer_obs h join catalog.offers o on o.id=h.offer_id join catalog.products p on p.id=o.product_id where p.code=%s",
        (A,),
    )
    == 3,
    (offer(A), r),
)
u = one(boss, None, "select submit_id from collect.inbox order by got_at offset 2 limit 1")
TRANSLATE = 2
one(put, None, "update collect.inbox set state='new' where submit_id=%s", (u,))
boss.execute(
    "update collect.inbox set body=%s where submit_id=%s",
    (json.dumps([item(A, "11:00", price_cents=1100)]).encode(), u),
)
r = write()
check(
    "翻译改对了重放：同一次采集盖得上，涨了多少和更早那次比，历史也改对，数不变",
    offer(A) == (1100, 100)
    and [x["changed"] for x in r["offers_seen"]] == [True]
    and one(
        boss, None, "select price_cents from catalog.offer_obs where seen_at=%s", (when("11:00"),)
    )
    == 1100
    and counts(b2) == ("done", 1, 0, 1, 0, 0, 0),
    (offer(A), counts(b2)),
)
one(put, None, "update collect.inbox set state='new' where submit_id=%s", (u,))
r = write()
check(
    "再放一遍，什么都不变",
    r["products"] == []
    and not any(x["changed"] for x in r["offers_seen"])
    and offer(A) == (1100, 100),
)

# ===== 什么时候喊 =====


def again(at, key=A, **more):
    """再采一次，返回写入者拿到的几张“改了哪几个”的单子。"""
    batch([key])
    hand(claim(), [item(key, at, **{"price_cents": 1100, **more})])
    return write()


check(
    "价没变再采两次，一声都不喊，涨了多少也不清掉",
    [x["changed"] for x in again("12:00")["offers_seen"]] == [False]
    and [x["changed"] for x in again("12:05")["offers_seen"]] == [False]
    and offer(A) == (1100, 100),
    offer(A),
)
batch([B])
hand(claim(), [item(B, "12:06")])
got = write()["offers_seen"]
check(
    "第二次采价没变：涨了多少还是空，不变成 0，也就不会为这个多喊一声",
    [x["changed"] for x in got] == [False] and offer(B) == (1000, None),
    (got, offer(B)),
)
check(
    "只有库存变了，也喊", [x["changed"] for x in again("12:10", stock=1)["offers_seen"]] == [True]
)
r = again("12:15", stock=1, brand="Newco", brand_key="newco")
check(
    "品牌变了，喊资料变了，不喊报价",
    ([x["changed"] for x in r["products"]], [x["changed"] for x in r["offers_seen"]])
    == ([True], [False]),
    r,
)
r = again("12:20", stock=1, brand="Newco", brand_key="newco", review_hash="r2")
check(
    "卖点或描述变了，说得出要重审；列表上看不见的变化不喊资料变了",
    [(x["changed"], x["review_changed"]) for x in r["products"]] == [(False, True)],
    r["products"],
)
r = again(
    "12:25",
    stock=1,
    title=None,
    brand=None,
    brand_key=None,
    price_cents=None,
    missing=["title", "brand", "price"],
)
check(
    "这次没看到标题和牌子：资料留着旧的；没看到价格：报价就是空，不拿旧价充数",
    rows(web, 1, "select title, brand, brand_key from catalog.products where code=%s", (A,))
    == [(f"demo {A}", "Newco", "newco")]
    and offer(A, "price_cents, cost_cents, missing") == (None, None, ["title", "brand", "price"]),
    offer(A, "price_cents, cost_cents, missing"),
)
check(
    "价格又看到了，还能和最近一次知道的比",
    [x["changed"] for x in again("12:30", price_cents=1150)["offers_seen"]] == [True]
    and offer(A) == (1150, 50),
    offer(A),
)
r = again("12:35", prime_free=True, ship_cents=599)
check(
    "会员免运费：成本就是商品价，那个只对非会员的运费不存",
    offer(A, "cost_cents, ship_cents, prime_free") == (1100, None, True),
    offer(A, "cost_cents, ship_cents, prime_free"),
)

# ===== 没采到 =====
b4, _ = batch([D, E])
hand(
    claim(),
    [item(D, outcome="failed", reason="blocked"), item(E, outcome="failed", reason="variant")],
)
r = write()
left = rows(
    boss,
    None,
    "select keys, tries, state, round(extract(epoch from ready_at-now())/60) from collect.packages where batch_id=%s and state<>'done'",
    (b4,),
)
check(
    "被挡的十分钟以后再来，等到整分钟；等着的不算结果；打开的是别的规格，一次就定",
    left in ([([D], 1, "ready", 10)], [([D], 1, "ready", 11)])
    and counts(b4) == ("running", 2, 0, 0, 0, 0, 1)
    and log(b4, D) is None
    and log(b4, E) == ("failed", "variant", None, 1),
    (left, counts(b4)),
)
check(
    "没采到的也有报价那一行，写着几点去过、为什么",
    offer(D, "outcome, reason, price_cents") == ("failed", "blocked", None),
    offer(D, "outcome, reason, price_cents"),
)
check("没到点，领不到", claim() is None)
for i in range(8):
    pretend(
        "update collect.packages set ready_at=now()-interval '1 s' where batch_id=%s and state='ready'",
        (b4,),
    )
    hand(claim(), [item(D, f"13:{i:02d}", outcome="failed", reason="blocked")])
    write()
check(
    "试到这种原因登记的次数，才算没采到，这一批做完",
    log(b4, D) == ("failed", "blocked", None, 9) and counts(b4) == ("done", 2, 0, 0, 0, 0, 2),
    (log(b4, D), counts(b4)),
)
b5, _ = batch([D])
hand(claim(), [item(D, "13:30", outcome="failed", reason="从没见过的原因")])
write()
check(
    "报上来的原因没登记过：当“说不清”，过几分钟再来，不会整份写不进去",
    rows(
        boss,
        None,
        "select keys, tries from collect.packages where batch_id=%s and state='ready'",
        (b5,),
    )
    == [([D], 1)],
)
one(web, 1, "update collect.batches set state='stopped' where id=%s", (b5,))
pretend(
    "update collect.packages set ready_at=now(), state='leased', worker='w1', leased_at=now() where batch_id=%s and state='held'",
    (b5,),
)
pid = one(boss, None, "select id from collect.packages where batch_id=%s and state='leased'", (b5,))
hand((pid, 1, 1, "product", [D]), [item(D, "13:40", outcome="failed", reason="timeout")])
write()
check(
    "这一批停着，要再试的那几个也跟着停",
    rows(boss, None, "select state from collect.packages where batch_id=%s and keys<>'{}'", (b5,))
    == [("held",)],
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b5,))

b6, _ = batch([A])
hand(claim(), [item(A, "14:00", outcome="gone")])
r = write()
check(
    "亚马逊上没有了，喊一声；价格留着，几点没的记着",
    [x["changed"] for x in r["offers_tried"]] == [True]
    and offer(A, "price_cents, outcome, gone_at is not null") == (1100, "gone", True)
    and counts(b6) == ("done", 1, 0, 0, 0, 1, 0),
    (r, counts(b6)),
)
b7, _ = batch([A])
hand(claim(), [item(A, "14:05", outcome="gone")])
check("还是没有，不再喊", [x["changed"] for x in write()["offers_tried"]] == [False])
check(
    "又有了，喊一声",
    [x["changed"] for x in again("14:10")["offers_seen"]] == [True]
    and offer(A, "gone_at") == (None,),
)

# ===== 租约到点，两边都交 =====
b8, _ = batch([B, C])
first = claim()
hand(first, [item(B, "15:00")])
write()
check(
    "交了一半：剩下的还在包里，数记了一半",
    counts(b8)[3] == 1
    and rows(boss, None, "select keys, state from collect.packages where id=%s", (first[0],))
    == [([C], "leased")],
)
pretend("update collect.packages set ready_at=now()-interval '1 s' where id=%s", (first[0],))
second = claim()
check(
    "到点没交齐，只再发剩下的那个", (second[0], second[1], second[4]) == (first[0], 2, [C]), second
)
hand(first, [item(C, "15:01"), item(B, "15:01")])
hand(second, [item(C, "15:02")])
write()
write()
check("晚到的和重发的都交了，每个只数一次", counts(b8) == ("done", 2, 0, 2, 0, 0, 0), counts(b8))

# ===== 每天例行的，采到了的不逐个记 =====
b9, _ = batch([A, B], purpose="daily", lane=2)
hand(claim(), [item(A, "16:00"), item(B, "16:00", channel=None, missing=["channel"])])
write()
check(
    "每天例行的：采到的只计数，缺资料的才记下来",
    counts(b9) == ("done", 2, 0, 1, 1, 0, 0)
    and log(b9, A) is None
    and log(b9, B) == ("partial", None, ["channel"], 1),
    counts(b9),
)

# ===== 买家邮编 =====
was = offer(A)[0]
b10, _ = batch([A], purpose="order_check", scope="60601", lane=0)
hand(claim(), [item(A, "16:30", price_cents=1300)])
r = write()
check(
    "按买家邮编采的，归要的那个团队，别的团队看不到，默认邮编的价不动",
    offer(A, "cost_cents, for_team", zip_="60601") == (1300, 1)
    and one(web, 2, "select count(*) from catalog.pub_offers where zip='60601'") == 0
    and offer(A)[0] == was
    and r["offers_seen"][0]["for_team"] == 1,
)

# ===== 两个站点 =====
owner.execute(
    r"insert into catalog.sites values ('UK','亚马逊英国','amazon','GBP','^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$','^[A-Z0-9]{10}$','SW1A 1AA')"
)
b11, _ = batch([A], site="UK", scope="SW1A 1AA")
hand(claim(), [item(A, "17:00", price_cents=700)])
write()
check(
    "英国站同一个编号，另是一个商品，美国的一个字不动",
    offer(A, "cost_cents", site="UK", zip_="SW1A 1AA") == (700,)
    and offer(A)[0] == was
    and counts(b11)[0] == "done",
)
seq = one(boss, None, "select last_value from catalog.rank_roots_id_seq")
check(
    "大类的编号不会白白用掉：写了二十几份，只有两个大类就只用了两个号",
    seq == one(boss, None, "select count(*) from catalog.rank_roots") == 2,
    seq,
)

# ===== 刚采过的直接用 =====
b12, _ = batch([A, B, C, E], purpose="recollect")
hand(
    claim(),
    [
        item(A, "17:30"),
        item(B, "17:30", price_cents=None, missing=["price"]),
        item(C, "17:30", outcome="gone"),
        item(E, "17:30", missing=["shot"]),
    ],
)
write()
for x in ("seen_at", "tried_at"):
    pretend(f"update catalog.offers set {x}=now()-interval '1 hour' where {x}=%s", (when("17:30"),))


def reuse(purpose, after=None):
    with Tx(web, 1) as k:
        got = run(
            k,
            "reuse",
            purpose=purpose,
            site="US",
            scope="10001",
            codes=[A, B, C, D, E],
            after=after,
        )
        return sorted(x["code"] for x in got)


now_ = [reuse("upload"), reuse("recollect"), reuse("upload", datetime.now(UTC))]
check(
    "一小时前采过、必须有的都有，或者已经没有了的，直接用；缺价格的、没采到的重采；“重采”，或者人说只要这一刻以后的，一个都不许用旧的",
    now_ == [[A, C, E], [], []],
    now_,
)

with Tx(web, 1) as k:
    got = run(k, "reuse", purpose="upload", site="US", scope="10001", codes=[A, C], after=None)
got = {x["code"]: x["seen_at"] for x in got}
check(
    "直接用的，写的是几点采的：没有了的，写几点发现没有的，不写上一次看到页面是几点",
    (got[A],) == offer(A, "o.seen_at")
    and (got[C],) == offer(C, "o.tried_at")
    and offer(C, "o.tried_at - o.seen_at > interval '1 hour'") == (True,),
    got,
)

# ===== 按关键词找，搜到的接着采详情 =====
with Tx(web, 1) as k:
    b13 = k.execute(
        "insert into collect.batches(team_id,kind,purpose,lane,site,scope,options) values (1,'keyword','keyword',1,'US','10001','{\"detail\":true}') returning id"
    ).fetchone()[0]
    s1 = k.execute(
        "insert into catalog.searches(team_id,batch_id,kind,site,query) values (1,%s,'keyword','US','{\"q\":\"lamp\"}') returning id",
        (b13,),
    ).fetchone()[0]
    pack(k, b13, [str(s1)], purpose="keyword", args='{"q":"lamp"}')
    run(k, "filled", team=1, batch=b13)
pk = claim()
check(
    "搜索也是一包：编号是搜索的编号，种类说清是搜索", (pk[3], pk[4]) == ("keyword", [str(s1)]), pk
)
hand(pk, [{"key": str(s1), "at": when("18:00"), "outcome": "ok", "pages_done": 2, "truncated": True, "missing": [], "items": [
    {"code": "B0FOUND001", "page_no": 1, "rank": 1, "title": "lamp", "price_cents": 900}, {"code": A, "page_no": 1, "rank": 2, "sponsored": True}, {"code": "B0FOUND001", "page_no": 2, "rank": 9}]}])  # fmt: skip
r = write(details=True)
check(
    "搜到的记在这次搜索下面，同一个只记一次，没见过的补一个编号",
    rows(
        web,
        1,
        "select p.code, page_no, rank, sponsored from catalog.found f join catalog.products p on p.id=f.product_id where search_id=%s order by rank",
        (s1,),
    )
    == [("B0FOUND001", 1, 1, False), (A, 1, 2, True)]
    and rows(
        web,
        1,
        "select state, found, pages_done, truncated from catalog.searches where id=%s",
        (s1,),
    )
    == [("done", 2, 2, True)],
)
check(
    "接着采详情：总数跟着加，不会先算做完",
    counts(b13) == ("running", 3, 0, 1, 0, 0, 0),
    counts(b13),
)
with Tx(web, 1) as k:
    bk = k.execute(
        "insert into collect.batches(team_id,kind,purpose,lane,site,scope) values (1,'keyword','keyword',1,'US','10001') returning id"
    ).fetchone()[0]
    pack(k, bk, ["999999"], purpose="keyword")
    run(k, "filled", team=1, batch=bk)
one(web, 1, "update collect.batches set bumped_at=now() where id=%s", (bk,))
hand(claim(), [{"key": "999999", "at": when("18:05"), "outcome": "ok", "items": []}])
write()
check(
    "搜索交上来没写缺不缺，也不当成都有",
    log(bk, "999999") == ("partial", None, ["codes"], 1),
    log(bk, "999999"),
)
pk = claim()
hand(pk, [item(A, "18:10"), item("B0FOUND001", "18:10")])
write()
check(
    "详情也采完，这一批才做完",
    pk[3] == "product" and counts(b13) == ("done", 3, 0, 3, 0, 0, 0),
    counts(b13),
)


# ===== 发出去就没有回音 =====
def adds_up(b):
    """还在包里的，加上已经有结果的，等于要采的。拆包、放回去、重试，走到哪一步都要对得上。"""
    left = one(
        boss,
        None,
        "select coalesce(sum(cardinality(keys)), 0) from collect.packages where batch_id=%s",
        (b,),
    )
    n = counts(b)
    return left + sum(n[2:]) == n[1]


def life(killers):
    """一个采集进程的一辈子：能领多少领多少。手上有要命的，一个都没交就死了，起来先放手；没有就全交上去。返回领到几包。"""
    mine = []
    while pk := claim():
        mine.append(pk)
    if killers & {x for pk in mine for x in pk[4]}:
        one(col, None, "select collect.let_go('w1')")
        return len(mine)
    for pk in mine:
        hand(pk, [item(x, "18:30") for x in pk[4]])
    while write():
        pass
    return len(mine)


def sizes(b):
    return rows(
        boss,
        None,
        "select cardinality(keys), state, lease from collect.packages where batch_id=%s and keys<>'{}' order by id",
        (b,),
    )


KILLER = "B0KILLER01"
rest = [f"B0GOOD{i:04d}" for i in range(99)]
b18, _ = batch([*rest[:36], KILLER, *rest[36:]], purpose="daily", lane=2)
b28, _ = batch([f"B0NEAR{i:04d}" for i in range(50)])
b29, _ = batch(["B0ORDER001"], purpose="order_check", lane=0)
steps, sums = [], []
for turn in range(40):
    took = life({KILLER})
    if turn < 2:
        lost()  # 头一次放手，还轮不到拆
        steps.append(sizes(b18))
    if turn == 1:
        one(col, None, "select count(*) from collect.claim('w1', '{}')")  # 哪条道都不看，只收回来
        steps.append(sizes(b18))
        steps.append(lost())
        steps.append(sizes(b18))
    lost()
    sums += [adds_up(x) for x in (b18, b28, b29)]
    if all(counts(x)[0] == "done" for x in (b18, b28, b29)):
        break
check(
    "没有回音的，先整包再发一次；又没有回音，拆成两半，各是一个新包，接着数第几次",
    steps[:1] == [[(100, "leased", 1)]]
    and steps[2] == [(100, "silent", 2)]
    and steps[3:] == [0, [(50, "ready", 2), (50, "ready", 2)]],  # 0：拆的那一回一个都不记成没采到
    steps,
)
check(
    "一百个里一个要命的：最后只丢它一个，别的都采到，批次照样做得完",
    counts(b18) == ("done", 100, 0, 99, 0, 0, 1)
    and log(b18, KILLER) == ("failed", "lost", None, 1),
    (counts(b18), sizes(b18)),
)
check(
    "和它同在一个进程手上的别的包，一个都不丢，只有一个商品的审单也不丢",
    counts(b28) == ("done", 50, 0, 50, 0, 0, 0) and counts(b29) == ("done", 1, 0, 1, 0, 0, 0),
    (counts(b28), counts(b29)),
)
check("二十来回就拆完了，不会没完没了", turn < 30, turn)
check("每走一步，还在包里的加上有了结果的，都等于要采的", all(sums) and len(sums) > 9, sums)
check("再问一次，没有了", lost() == 0)

LATE = "update collect.packages set state='silent', worker='w1', leased_at=now(), lease=2 where batch_id=%s and state in ('ready','held')"
b30, _ = batch([A, B, C, D, E], purpose="daily", lane=2)
pk = claim()
pretend(LATE.replace("('ready','held')", "('leased')"), (b30,))
hand((pk[0], 2, *pk[2:]), [item(A, "18:40"), item(B, "18:40")])
asked = lost()
mid = sizes(b30)
write()
lost()
check(
    "交上来了、还没写的先不拆；写完了再拆剩下的，晚到的照样算数",
    (asked, mid) == (0, [(5, "silent", 2)])
    and sizes(b30) == [(1, "ready", 2), (2, "ready", 2)]
    and counts(b30)[3] == 2
    and adds_up(b30),
    (asked, mid, sizes(b30), counts(b30)),
)
one(web, 1, "update collect.batches set state='stopped' where id=%s", (b30,))
pretend(LATE, (b30,))
lost()
halt = [x[1] for x in sizes(b30)]
pretend(LATE, (b30,))
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b30,))
check(
    "停着的一批，拆出来的两半也停着；撤掉的一批，等着拆的跟着撤",
    halt[:2] == ["held"] * 2 and {x[1] for x in sizes(b30)} == {"cancelled"} and lost() == 0,
    (halt, sizes(b30)),
)
b31, _ = batch([f"B0RACE{i:04d}" for i in range(5)])
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b31,))
pretend("update collect.packages set state='silent', lease=2 where batch_id=%s", (b31,))
asked = lost()
check(
    "撤的那一刻正好标成等着拆的：拆出来也是撤掉的，不会又发出去",
    asked == 0 and sizes(b31) == [(2, "cancelled", 2), (3, "cancelled", 2)] and claim() is None,
    (asked, sizes(b31)),
)


# ===== 写坏了 =====
def box(u, cols="state, tries, error"):
    return rows(boss, None, f"select {cols} from collect.inbox where submit_id=%s", (u,))[0]


F1, F2, F3 = "B0BROKEN01", "B0BROKEN02", "B0BROKEN03"
b14, _ = batch([F1, F2, F3])
bad = hand(claim(), [item(F1, "19:00"), item(F2, "19:00", days=99999), item(F3, "19:00")])
got = [write() for _ in range(2)]
check(
    "一份里有一个写不进去：头两次整份退回，一个字都没写，马上再试",
    [x["failed"][0]["state"] for x in got] == ["new", "new"]
    and offer(F1) is None
    and counts(b14)[3] == 0,
    got,
)
got = write()
check(
    "第三次：好的两个照写照数，坏的那个记成“读不出来”，整份标坏，写明是哪一个、为什么",
    got["failed"][0]["state"] == "bad"
    and (offer(F1), offer(F2), offer(F3)) == ((1000, None), None, (1000, None))
    and counts(b14) == ("running", 3, 0, 2, 0, 0, 0)
    and F2 in box(bad)[2]
    and F1 not in box(bad)[2]
    and "smallint" in box(bad)[2],
    (got, box(bad), counts(b14)),
)
check(
    "坏的那个从原来那包里拿走了，过几分钟另装一包再来，不会一直重采",
    sizes(b14) == [(1, "ready", 0)]
    and one(boss, None, "select tries from collect.packages where batch_id=%s and state='ready'", (b14,)) == 1
    and adds_up(b14),
    sizes(b14),
)  # fmt: skip
check("坏的那份不挡后面的", write() is None)
for i in range(8):
    pretend("update collect.packages set ready_at=now() where batch_id=%s and state='ready'", (b14,))  # fmt: skip
    hand(claim(), [item(F2, f"19:{i + 1:02d}", days=99999)])
    for _ in range(3):
        write()
check(
    "一直写不进去的，试到登记的次数为止，记成没采到，这一批做得完",
    counts(b14) == ("done", 3, 0, 2, 0, 0, 1) and log(b14, F2) == ("failed", "parse_error", None, 9),
    (counts(b14), log(b14, F2)),
)  # fmt: skip
boss.execute("update collect.inbox set body=convert_to(replace(convert_from(body,'utf8'),'99999','9'),'utf8') where submit_id=%s", (bad,))  # fmt: skip
one(put, None, "update collect.inbox set state='new' where submit_id=%s", (bad,))
write()
check(
    "程序改好以后把原件放回去，写不进去的那个就写进去了，批次的数不变",
    offer(F2) == (1000, None)
    and box(bad)[0] == "done"
    and counts(b14) == ("done", 3, 0, 2, 0, 0, 1),
    (offer(F2), box(bad), counts(b14)),
)

b31, _ = batch([F1, F2, F3])
pk = claim()
u = hand(pk, [item(F1, "19:10")])
boss.execute("update collect.inbox set body='\\x00ff' where submit_id=%s", (u,))
got = [write() for _ in range(3)][-1]
check(
    "整份解不开：不知道是哪几个，就当那一包还没有结果的都没读出来，另装一包再采，不留在原来那包里",
    got["failed"][0]["state"] == "bad"
    and sizes(b31) == [(3, "ready", 0)]
    and counts(b31) == ("running", 3, 0, 0, 0, 0, 0)
    and adds_up(b31),
    (got, sizes(b31), counts(b31)),
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b31,))
b33, _ = batch([F1])
u = hand(claim(), [item(F1, "19:10")])
with Tx(put) as k:
    t = run(k, "take")[0]
    last = {"day": t["day"], "submit": u, "error": "连着 3 次把数据库连接弄断", "last": True}
    got = run(k, "failed", **last)
check(
    "连着把连接弄断的那一份：不等第三次，当场标坏，写明为什么，原件留着，不挡后面的",
    got == [{"state": "bad"}]
    and box(u) == ("bad", 1, "连着 3 次把数据库连接弄断")
    and one(boss, None, "select length(body) > 0 from collect.inbox where submit_id=%s", (u,))
    and write() is None,
    (got, box(u)),
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b33,))
boss.execute("update collect.packages set state='cancelled' where batch_id=%s and state<>'done'", (b33,))  # fmt: skip
b34, _ = batch([F1])
hand(claim(), [item(F1, "19:11", outcome="failed", reason="cuts")])
write()
check(
    "一写就把连接弄断的编号，跳过它就记成没采到，只此一次：再采一遍，又要从头断几次",
    counts(b34) == ("done", 1, 0, 0, 0, 0, 1) and log(b34, F1) == ("failed", "cuts", None, 1),
    (counts(b34), log(b34, F1)),
)
b32, _ = batch([F1, F2])
pk = claim()
u = hand(pk, [item(F1, "19:10")])
boss.execute("update collect.inbox set body='\\x00ff', lease=0 where submit_id=%s", (u,))
got = [write() for _ in range(3)][-1]
check(
    "晚到的一份解不开，可这一包已经又发给别人了：只标坏，不动别人手上的",
    got["failed"][0]["state"] == "bad" and sizes(b32) == [(2, "leased", 1)],
    (got, sizes(b32)),
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b32,))
boss.execute("update collect.packages set state='cancelled' where batch_id=%s and state<>'done'", (b32,))  # fmt: skip

# ===== 名单分几次排，中间有人停、有人撤 =====
OPEN = "insert into collect.batches(team_id,kind,purpose,lane,site,scope) values (1,'product','upload',1,'US','10001') returning id"


def turn_to(b, state):
    one(web, 1, "update collect.batches set state=%s where id=%s", (state, b))


def go_on(b, cols=("state",)):
    with Tx(web, 1) as k:
        got = [tuple(x[c] for c in cols) for x in run(k, "go_on", team=1, batch=b)]
        return [x[0] for x in got] if len(cols) == 1 else got


def filled(b):
    with Tx(web, 1) as k:
        return [x["state"] for x in run(k, "filled", team=1, batch=b)]


def more(b, keys):
    with Tx(web, 1) as k:
        return pack(k, b, keys)


b15 = one(web, 1, OPEN)
got = more(b15, [C, C])
check(
    "装包自己加总数，重复的不多算；没有要装的给空名单，返回 0 个",
    (got["state"], got["n"], len(got["packages"])) == ("filling", 1, 1)
    and more(b15, [])["n"] == 0
    and counts(b15)[1] == 1,
    got,
)
hand(claim(), [item(C, "19:30")])
write()
mid = counts(b15)
check(
    "还在排的时候采得再快也不算做完；排完那一刻数对得上，当场算做完",
    mid[0] == "filling" and filled(b15) == ["done"] and counts(b15)[0] == "done",
    (mid, counts(b15)),
)

b19 = one(web, 1, OPEN)
more(b19, [A])
turn_to(b19, "stopped")
got = more(b19, [B])
check(
    "停着的一批，后面排进来的也停着，领不到",
    got["state"] == "stopped" and claim() is None and counts(b19)[1] == 2,
    got,
)
back = go_on(b19)
pk = claim()
hand(pk, [item(x, "19:35") for x in pk[4]])
write()
pk = claim()
hand(pk, [item(x, "19:35") for x in pk[4]])
write()
mid = counts(b19)
last = more(b19, [C])
end = filled(b19)
check(
    "排到一半停一下再接着采：前面的采完了也不算做完，剩下的名单照样排得进去",
    back == ["filling"]
    and mid[:4] == ("filling", 2, 0, 2)
    and last["n"] == 1
    and end == ["running"],
    (back, mid, last, end),
)

# 名单一共几行记在批次上：停在一半，接着采从排到的那一行往下，一个不漏
LIST = [f"B0LIST{i:04d}" for i in range(2500)] + ["认不出的"]
FROM_LIST = "insert into collect.batches(team_id,kind,purpose,lane,site,scope,source_file,list_rows) values (1,'product','daily',2,'US','10001','lists/1.txt',%s) returning id"


def fill(b, at=None):
    """后台排一段：一千行，一个事务。at 是它以为排到了第几行；不写就现读。返回排完这一段以后的样子，没排成是空。"""
    with Tx(worker, 1) as k:
        start = k.execute("select filled_rows from collect.batches where id=%s", (b,)).fetchone()[0]
        start = start if at is None else at
        part = LIST[start : start + 1000]
        bad_ = [x for x in part if not x.startswith("B0")]
        if pack(k, b, [x for x in part if x not in bad_], purpose="daily") is None:
            return None
        got = run(k, "listed", team=1, batch=b, start=start, n=len(part), bad=bad_)
        if not got:
            raise psycopg.Rollback
        return got[0]


bl = one(web, 1, FROM_LIST, (len(LIST),))
first = fill(bl)
turn_to(bl, "stopped")
early = None
try:
    filled(bl)
except psycopg.Error as e:
    early = str(e)
back = go_on(bl, ("state", "filled_rows", "list_rows", "source_file"))
check(
    "名单排到一半停了，再接着采：回到正在排，并且说得出排到第几行、一共几行、名单在哪",
    first == {"state": "filling", "filled_rows": 1000, "list_rows": 2501}
    and back == [("filling", 1000, 2501, "lists/1.txt")],
    (first, back),
)
check("还剩一千多行没排，说排完了，当场报错", "list_not_finished" in str(early), early)
fill(bl)
twice = fill(bl, at=1000)
check(
    "两个任务同时排同一段：后一个一行都不返回，整个退回，不会装两遍",
    twice is None and counts(bl)[1] == 2000,
    (twice, counts(bl)),
)
last = fill(bl)
check(
    "接着排到最后一行，名单上的一个不漏、一个不多；认不出的记在旁边",
    last["filled_rows"] == 2501
    and filled(bl) == ["running"]
    and counts(bl)[1] == 2500
    and rows(boss, None, "select bad_rows, bad_sample from collect.batches where id=%s", (bl,))
    == [(1, ["认不出的"])]
    and rows(
        boss,
        None,
        "select count(*), count(distinct x) from collect.packages, unnest(keys) x where batch_id=%s",
        (bl,),
    )
    == [(2500, 2500)],
    (last, counts(bl)),
)
turn_to(bl, "cancelled")

turn_to(b19, "stopped")
turn_to(b19, "cancelled")
check(
    "撤掉以后再排，一个都不装，返回空，后台据此停手；名单也不用再说排完了",
    more(b19, [D]) is None and claim() is None and counts(b19)[1] == 3 and filled(b19) == [],
    counts(b19),
)

b20 = one(web, 1, OPEN)
slow = conn("web")
slow.execute("select set_config('app.team_id','1',false)")
slow.execute("begin")
slow.execute("update collect.batches set state='cancelled' where id=%s", (b20,))
late = []
th = threading.Thread(target=lambda: late.append(more(b20, [A])))
th.start()
th.join(0.5)
waits = th.is_alive()
slow.execute("commit")
th.join()
check("正在撤的那一刻来装包：等它撤完，一个都不装", waits and late == [None], (waits, late))

b21, _ = batch([A, B])
pk = claim()
turn_to(b21, "stopped")
hand(pk, [item(A, "19:40"), item(B, "19:40")])
write()
mid = counts(b21)
back = go_on(b21)
check(
    "停着的时候刚好收齐：先写着停了，点接着采当场就是做完，不会永远“在采”",
    mid == ("stopped", 2, 0, 2, 0, 0, 0)
    and back == ["done"]
    and counts(b21)[0] == "done"
    and one(boss, None, "select finished_at is not null from collect.batches where id=%s", (b21,)),
    (mid, back),
)
check("没停着的，点接着采什么都不动", go_on(b21) == [])
b22 = one(web, 1, OPEN)
more(b22, [A])
pk = claim()
turn_to(b22, "stopped")
end = filled(b22)
hand(pk, [item(A, "19:45")])
write()
check(
    "停着的时候名单排完了，还是停着；接着采才判是不是做完",
    end == ["stopped"] and counts(b22)[0] == "stopped" and go_on(b22) == ["done"],
    (end, counts(b22)),
)

# ===== 写入者停了，采集照跑，不重采 =====
late = [f"B0LATE{i:04d}" for i in range(100)]
b23, _ = batch(late, purpose="daily", lane=2)
sent = 0
for _ in range(5):
    if pk := claim():
        sent += len(pk[4])
        hand(pk, [item(x, "19:50") for x in pk[4]])
    pretend(
        "update collect.packages set ready_at=now()-interval '1 s' where batch_id=%s and state='leased'",
        (b23,),
    )
gone = (lost(), sizes(b23))
mid = counts(b23)
write()
check(
    "写入者停着，租约到了五次，交上来的一个都没重采，也不当成丢了；写入者回来一次写完",
    (sent, gone, mid[3]) == (100, (0, [(100, "leased", 1)]), 0)
    and counts(b23) == ("done", 100, 0, 100, 0, 0, 0),
    (sent, gone, mid, counts(b23)),
)

# ===== 拦下来的合着再装 =====
some = [f"B0SOME{i:04d}" for i in range(1000)]
b24, p24 = batch(some, purpose="daily", lane=2)
i = 0
while pk := claim():
    for at in range(0, 100, 8):
        out = []
        for x in pk[4][at : at + 8]:
            i += 1
            out.append(
                item(x, "20:10", outcome="failed", reason="blocked")
                if i % 14 == 0
                else item(x, "20:10")
            )
        hand(pk, out)
        write()
r = rows(
    boss,
    None,
    "select cardinality(keys), tries, ready_at = date_trunc('minute', ready_at) from collect.packages where batch_id=%s and state='ready'",
    (b24,),
)
check(
    "一千个里拦了七十来个，再装成几包，不是一份多一包；一包不超过 100 个，到点都在整分钟",
    len(p24) == 10
    and sum(x[0] for x in r) == i // 14 == 71
    and len(r) <= 4
    and all(x[0] <= 100 and x[1:] == (1, True) for x in r),
    r,
)
turn_to(b24, "cancelled")
b25, _ = batch([A, B, C])
pk = claim()
for x, why in ((A, "blocked"), (B, "blocked"), (C, "timeout")):
    hand(pk, [item(x, "20:20", outcome="failed", reason=why)])
    write()
r = rows(
    boss,
    None,
    "select keys from collect.packages where batch_id=%s and state='ready' order by ready_at desc",
    (b25,),
)
check(
    "等的时间不一样的，不并在一起",
    [sorted(x[0]) for x in r] == [[A, B], [C]],
    r,
)
turn_to(b25, "cancelled")
owner.execute("update collect.reasons set wait_minutes=0 where code='network'")
b27, _ = batch([A])
hand(claim(), [item(A, "20:30", outcome="failed", reason="network")])
write()
check("登记成等 0 分钟的，马上就能再领", (claim() or [0] * 5)[4] == [A])
turn_to(b27, "cancelled")

# ===== 机器的钟不准 =====
now_ = datetime.now(UTC)
hours, minute = timedelta(hours=6), timedelta(minutes=1)
X, Y = "B0CLOCK001", "B0CLOCK002"
bc, _ = batch([X])
pretend("update collect.batches set created_at=now()-interval '1 hour' where id=%s", (bc,))
u = hand(claim(), [item(X, now_ - 30 * minute + hours, price_cents=1000)], fast_by=hours)
write()
fast = offer(X, "o.seen_at")
bc, _ = batch([X])
pretend("update collect.batches set created_at=now()-interval '1 hour' where id=%s", (bc,))
hand(
    claim(),
    [item(X, now_ - 20 * minute, price_cents=2500, stock_state="out_of_stock", stock=0)],
    fast_by=timedelta(0),
)
r = write()
check(
    "一台机器的钟快六小时，照它快多少换过来；十分钟以后钟准的采到新价，盖得上",
    fast == (now_ - 30 * minute,)
    and offer(X, "price_cents, stock_state") == (2500, "out_of_stock")
    and r["offers_seen"][0]["changed"],
    (fast, offer(X, "price_cents, stock_state, o.seen_at")),
)
one(put, None, "update collect.inbox set state='new' where submit_id=%s", (u,))
write()
check(
    "重放那一份，时间算出来一样，历史不多一行",
    one(
        web,
        1,
        "select count(*) from catalog.offer_obs h join catalog.offers o on o.id=h.offer_id join catalog.products p on p.id=o.product_id where p.code=%s",
        (X,),
    )
    == 2,
)
SEEN = "select o.seen_at = b.created_at, o.seen_at = i.got_at from catalog.pub_offers o join catalog.pub_products p on p.id=o.product_id, collect.batches b, collect.inbox i where p.code=%s and b.id=%s and i.submit_id=%s"
bc, _ = batch([X, Y])
u = hand(
    claim(),
    [item(X, now_ + timedelta(days=1000)), item(Y, now_ - timedelta(days=1000))],
    fast_by=timedelta(0),
)
r = write()
check(
    "错得没边的，夹在这一批建立和收到之间，不拖住整份",
    "failed" not in r
    and rows(boss, None, SEEN, (X, bc, u)) == [(False, True)]
    and rows(boss, None, SEEN, (Y, bc, u)) == [(True, False)],
    r,
)
bc, _ = batch([Y])
pretend("update collect.batches set created_at=now()-interval '1 hour' where id=%s", (bc,))
pk = claim()
for road in (0.03, 0.4):
    hand(pk, [item(Y, now_ + 5 * minute)], fast_by=6 * minute - timedelta(seconds=road))
    write()
check(
    "钟差按整秒算，路上快慢的零头不算：同一次打开换个编号再交，时间还是那一刻，历史不多一行",
    one(
        web,
        1,
        "select count(*) from catalog.offer_obs h join catalog.offers o on o.id=h.offer_id join catalog.products p on p.id=o.product_id where p.code=%s and h.seen_at > %s",
        (Y, when("23:00")),
    )
    == 2,
)
Z, W = "B0CLOCK003", "B0CLOCK004"
bc, _ = batch([Z, W])
u = hand(claim(), [item(Z, "09:00"), item(W, now_ + hours)])
write()
check(
    "旧采集器每天那份是几小时前采的，时间照它写的；只拦比收到还晚的",
    offer(Z, "o.seen_at") == (datetime.fromisoformat(when("09:00")),)
    and rows(boss, None, SEEN, (W, bc, u)) == [(False, True)],
    offer(Z, "o.seen_at"),
)

# ===== 缺哪几样，不全信报上来的 =====
NEED = ["title", "stock_state", "price", "ship", "channel", "days", "condition"]
ALL = one(web, 1, "select gives from collect.pub_purposes where purpose='order_check'")


def short(code, **seen):
    """审单采一个，只交这几样。返回记成什么、缺哪几样、报价上写的缺哪几样、成本。"""
    b, _ = batch([code], purpose="order_check", lane=0)
    hand(claim(), [{"key": code, "at": when("21:00"), "outcome": "ok", **seen}])
    write()
    x = log(b, code)
    return (x[0], x[2], *offer(code, "missing, cost_cents"))


check(
    "看到了却没写缺哪几样，当成一样都没看到，不当成都有",
    short("B0SHORT001") == ("partial", NEED, ALL, None),
    short("B0SHORT001"),
)
got = short("B0SHORT002", missing=[], stock_state="in_stock", title="demo")
check(
    "写了没缺，可是有货又没有价格：写入者自己补上缺的那几样",
    got[0] == "partial"
    and sorted(got[1]) == ["channel", "condition", "days", "price", "ship"]
    and set(got[1]) < set(got[2]),
    got,
)
check(
    "这个用途不要的几样，空着的也记在报价上，换个用途直接拿来用的时候看得出缺；算不算缺资料，仍然只看要的那几样",
    {"brand", "images", "seller", "weight", "stock"} <= set(got[2])
    and not {"title", "stock_state", "shot"} & set(got[2]),
    got,
)
got = short("B0SHORT003", missing=[], stock_state="out_of_stock", title="demo")
check(
    "没货的谈不上缺价格、运费、天数、发货方式、成色、卖家，算采到",
    got[:2] == ("ok", None)
    and "brand" in got[2]
    and not {"price", "ship", "days", "channel", "condition", "seller"} & set(got[2]),
    got,
)
got = short(
    "B0SHORT004",
    missing=[],
    title="demo",
    price_cents=5,
    prime_free=True,
    channel="FBA",
    days=2,
    condition="new",
)
check(
    "有没有货没看到，一律算缺；会员免运费的不算缺运费",
    got[:2] == ("partial", ["stock_state"])
    and "stock_state" in got[2]
    and not {"price", "ship"} & set(got[2])
    and got[3] == 5,
    got,
)

# ===== 几个写入者一起写 =====
many = [f"B0MANY{i:04d}" for i in range(400)]
b16, p16 = batch(many)
b17, _ = batch(many, team=2)
while pk := claim():
    half = len(pk[4]) // 2
    hand(pk, [item(x, "20:00") for x in pk[4][:half]])
    hand(pk, [item(x, "20:01") for x in reversed(pk[4])])
ends, errs = [], []


def writer():
    c = conn("apply")
    try:
        while r := write(c):
            if "failed" in r:
                errs.append(r)
            else:
                ends.extend(x["batch_id"] for x in r["settle"] if x["state"] == "done")
    except Exception as e:
        errs.append(str(e))


th = [threading.Thread(target=writer) for _ in range(4)]
for t in th:
    t.start()
for t in th:
    t.join()
check(
    "四个写入者一起写两个团队的同一批商品，每份都交了一半又交全：数一个不差，“做完了”只报一次，没有互相等死",
    errs == []
    and counts(b16) == ("done", 400, 0, 400, 0, 0, 0) == counts(b17)
    and sorted(ends) == [b16, b17]
    and len(p16) == 8,
    (errs[:1], counts(b16), counts(b17), ends),
)
check(
    "留在收件箱里没写的，一份都没有；坏的只有前面故意弄坏的十一份",
    rows(boss, None, "select state, count(*) from collect.inbox where state<>'done' group by 1")
    == [("bad", 11)],
)
b26 = one(web, 1, OPEN)
with Tx(worker, 1) as k:
    use = {"team": 1, "batch": b26, "scope": "10001"}
    fresh = run(k, "reuse", purpose="selection", site="US", scope="10001", codes=[*many[:3], "B0NEVER001"], after=when("00:00"))  # fmt: skip
    fresh = {x["code"]: x["seen_at"] for x in fresh}
    seen_ = {"codes": list(fresh), "seen": list(fresh.values())}
    got = [
        pack(k, b26, ["B0NEVER001"]),
        *run(k, "reused", **use, **seen_),
        *run(k, "reused", **use, **seen_),
    ]
    run(k, "filled", team=1, batch=b26)
check(
    "刚采过的直接用：记进名单，写着是几点采的，总数和“直接用的”一起加；再记一遍不多算",
    [x["n"] for x in got] == [1, 3, 0]
    and counts(b26) == ("running", 4, 3, 0, 0, 0, 0)
    and log(b26, many[0])[0] == "reused",
    (got, counts(b26)),
)
turn_to(b26, "cancelled")
with Tx(worker, 1) as k:
    check(
        "撤掉的一批，也不往里记",
        run(k, "reused", **use, codes=["B0USED0009"], seen=[when("10:00")]) == [],
    )


# ===== 重试的包，一包不超过这个用途该装的 =====
def clean():
    """前面剩下的包都不要了，后面从头来。"""
    boss.execute("truncate collect.packages, collect.turns")


clean()
over = {}
for purpose, kind, lane, n in (
    ("order_check", "product", 0, 40),
    ("seller", "seller", 1, 60),
    ("keyword", "keyword", 1, 30),
    ("upload", "product", 1, 120),
    ("daily", "product", 2, 250),
):
    names = [f"B0PART{i:04d}" if kind == "product" else str(900000 + i) for i in range(n)]
    bp, _ = batch(names, purpose=purpose, kind=kind, lane=lane)
    while pk := claim():
        hand(pk, [item(x, "10:00", outcome="failed", reason="blocked") for x in pk[4]])
        write()
    most = one(web, 1, "select pack from collect.purposes where purpose=%s", (purpose,))
    got = [x[0] for x in sizes(bp)]
    if sum(got) != n or max(got) > most or len(got) > n // most + 3:
        over[purpose] = (most, got)
    turn_to(bp, "cancelled")
check(
    "整批被拦的，重试时照样并包，可一包不超过这个用途一包装几个：审单 10 个，搜索一次一包",
    over == {},
    over,
)

# ===== 数据库断了，还是写不进去 =====
E_ = psycopg.errors
check(
    "只有连接断了、互相等死、撑不住了、正在重启、等锁太久算数据库断了",
    all(down(x("x")) for x in (E_.ConnectionFailure, E_.DeadlockDetected, E_.SerializationFailure, E_.TooManyConnections, E_.DiskFull, E_.AdminShutdown, E_.CannotConnectNow, E_.LockNotAvailable, psycopg.OperationalError, psycopg.InterfaceError)),
)  # fmt: skip
check(
    "“太长了建不进索引”和“连接断了”在 psycopg 里是同一类，照样算写不进去；没跑到数据库就报错的也算",
    issubclass(E_.ProgramLimitExceeded, psycopg.OperationalError)
    and not any(down(x("x")) for x in (E_.ProgramLimitExceeded, E_.QueryCanceled, E_.CheckViolation, E_.InvalidDatetimeFormat, psycopg.DataError, ValueError)),
)  # fmt: skip
owner.execute("alter table catalog.rank_roots drop constraint rank_roots_name_check")
bh, _ = batch(["B0HUGE0001", "B0HUGE0002"])
junk = "".join(uuid.uuid4().hex for _ in range(300))  # 压不小的九千多个字
u = hand(claim(), [item("B0HUGE0001"), item("B0HUGE0002", rank_root=junk)])
got = [write() for _ in range(3)][-1]
owner.execute("alter table catalog.rank_roots add constraint rank_roots_name_check check (name <> '' and length(name) <= 200)")  # fmt: skip
check(
    "大类名里混进一大段网页，建不进索引：不当成数据库断了，第三次就挑出坏的那一个，好的照写",
    counts(bh) == ("running", 2, 0, 1, 0, 0, 0)
    and "index row" in box(u)[2]
    and "B0HUGE0002" in box(u)[2]
    and box(u)[0] == "bad",
    (got, box(u), counts(bh)),
)
clean()

# ===== 晚写的一份 =====
G = "B0ORDER009"
bd, _ = batch([G], purpose="daily", lane=2)
pd = claim()
bo, _ = batch([G], purpose="order_check", lane=0)
hand(claim(), [item(G, "12:06", outcome="failed", reason="blocked")])
write()
hand(pd, [item(G, "12:05", price_cents=900)])
r = write()
WHAT = "price_cents, outcome, reason, to_char(o.seen_at at time zone 'utc', 'HH24:MI'), to_char(o.tried_at at time zone 'utc', 'HH24:MI')"
check(
    "先写了一次“没采到”，后写的那份里有早一分钟采到的新价：价照收、照喊，后来那次没采到的记号留着",
    offer(G, WHAT) == (900, "failed", "blocked", "12:05", "12:06")
    and [x["changed"] for x in r["offers_seen"]] == [True],
    (offer(G, WHAT), r["offers_seen"]),
)
batch([G])
hand(claim(), [item(G, "12:04", price_cents=1)])
r = write()
check(
    "更早采的，还是盖不掉",
    r["offers_seen"] == [] and offer(G, WHAT) == (900, "failed", "blocked", "12:05", "12:06"),
    offer(G, WHAT),
)

# ===== 资料没看全 =====
H = "B0HASH0001"


def told(r):
    """这一份要不要喊“资料变了”。"""
    return any(x["changed"] or x["review_changed"] for x in r["products"]) or any(
        x["changed"] for x in r["details"]
    )


WHOLE = {"content_hash": "c1", "review_hash": "r1"}
PART = {"content_hash": None, "review_hash": None, "description": None, "missing": ["description"]}
KEPT = "select content_hash, review_hash, description, bullets from catalog.products p join catalog.product_details d on d.product_id=p.id where code=%s"
first = told(again("08:00", H, **WHOLE))
got = [told(again(at, H, **more)) for at, more in (("08:10", PART), ("08:20", WHOLE), ("08:30", PART))]  # fmt: skip
check(
    "描述这次没看到、下次又有了，一个字没变：一声都不喊，不会重新审核两遍；存着的指纹和描述都还在",
    first and got == [False] * 3 and rows(boss, None, KEPT, (H,)) == [("c1", "r1", "好", ["好"])],
    (first, got, rows(boss, None, KEPT, (H,))),
)
one_ = again("08:40", H, **PART, bullets=["换了"])
two_ = again("08:50", H, **PART, bullets=["换了"])
check(
    "没看全的时候卖点真的变了，照样喊得出来；再采一次没变，不喊，长资料也不重写",
    (told(one_), told(two_), two_["details"]) == (True, False, []),
    (one_["details"], two_["details"]),
)

# ===== 搜索 =====


def words(n, team=1, kind="keyword"):
    """一批里搜几个词，或者几个卖家。返回批次号，和几次搜索的编号。"""
    with Tx(web, team) as k:
        b = k.execute(
            "insert into collect.batches(team_id,kind,purpose,lane,site,scope) values (%s,%s,%s,1,'US','10001') returning id",
            (team, kind, kind),
        ).fetchone()[0]
        ids = [
            k.execute(
                "insert into catalog.searches(team_id,batch_id,kind,site,query) values (%s,%s,%s,'US','{}') returning id",
                (team, b, kind),
            ).fetchone()[0]
            for _ in range(n)
        ]
        for s in ids:
            pack(k, b, [str(s)], team, purpose=kind)
        run(k, "filled", team=team, batch=b)
    return b, ids


def hits(pk, codes, **more):
    """这次搜索搜到了哪几个。"""
    found = [{"code": c, "page_no": 1, "rank": i, **more} for i, c in enumerate(codes, 1)]
    return hand(pk, [{"key": pk[4][0], "at": when("18:00"), "outcome": "ok", "missing": [], "pages_done": 1, "items": found}])  # fmt: skip


def search(s, cols="state, reason, found, skipped, done_at is not null"):
    return rows(web, 1, f"select {cols} from catalog.searches where id=%s", (s,))[0]


clean()
bs, (s1,) = words(1)
hits(claim(), [f"B0HITS{i:04d}" for i in range(300)] + ["sponsored-x", "sponsored-x", None])
r = write()
check(
    "搜到的三百个里混进一个不像商品编号的：跳过它，别的照存，说得出有几个认不出",
    "failed" not in r
    and search(s1) == ("done", None, 300, 2, True)
    and counts(bs)[0] == "done"
    and one(boss, None, "select count(*) from catalog.products where code ~ '^sponsored'") == 0,
    (r.get("failed"), search(s1)),
)
for kind, said in (("keyword", "两个词搜到"), ("seller", "两个卖家都在卖")):
    bs, (s1, s2) = words(2, kind=kind)
    packs = [claim(), claim()]
    hits(packs[0], ["B0BOTH0001", "B0BOTH0002"])
    write(details=True)
    hits(packs[1], ["B0BOTH0002", "B0BOTH0003"])
    write(details=True)
    took = []
    while pk := claim():
        took += pk[4]
        hand(pk, [item(x, "18:10") for x in pk[4]])
        write()
    check(
        f"一批里{said}同一个：详情只采一遍，数只加一个；两次搜索下面都记着它",
        [x[3] for x in packs] == [kind] * 2
        and sorted(took) == [f"B0BOTH000{i}" for i in (1, 2, 3)]
        and counts(bs) == ("done", 5, 0, 5, 0, 0, 0)
        and [search(x, "found") for x in (s1, s2)] == [(2,), (2,)],
        (took, counts(bs)),
    )
bs, (s1, s2, s3, s4) = words(4)
got = [claim() for _ in range(4)]
pretend("update collect.packages set state='silent', lease=3 where id=%s", (got[0][0],))
n = lost()
u = hits(got[1], ["B0HITS0001"])
boss.execute("update collect.inbox set body='\\x00ff' where submit_id=%s", (u,))
hits(got[2], ["B0HITS0001"], page_no=99999)
hand(got[3], [{"key": str(s4), "at": when("18:00"), "outcome": "gone"}])
while write():
    pass
check(
    "没有回音的、整份解不开的、写不进去的、卖家没有了的：搜索那一行都写上没搜成和为什么，不会一直写着在搜",
    n == 1
    and [search(x)[:2] for x in (s1, s2, s3, s4)]
    == [("failed", x) for x in ("lost", "parse_error", "parse_error", "unknown")]
    and all(search(x)[4] for x in (s1, s2, s3, s4)),
    [search(x) for x in (s1, s2, s3, s4)],
)
pretend("update collect.packages set ready_at=now() where batch_id=%s and state='ready'", (bs,))
hits(claim(), ["B0HITS0001"])
write()
check(
    "没搜成的过几分钟再来，搜成了就改成搜完了",
    sorted(search(x)[:3] for x in (s2, s3)) == [("done", None, 1), ("failed", "parse_error", 0)],
    [search(x) for x in (s2, s3)],
)

# ===== 一份里一个写坏了的 =====
clean()
names = [f"B0TIME{i:04d}" for i in range(6)]
bt, _ = batch(names)
pk = claim()
u = hand(pk, [item(x, "09:00") for x in names])
boss.execute(
    "update collect.inbox set body=%s where submit_id=%s",
    (json.dumps([item(names[0], "09:00"), item(names[1], "09:00") | {"at": None}, item(names[2], "09:00"), item(names[3], "09:00") | {"at": "昨天"}, item(names[4], "09:00"), {"at": when("09:00"), "outcome": "ok"}]).encode(), u),
)  # fmt: skip
got = [write() for _ in range(3)][-1]
check(
    "没写是几点采的、时间写坏了的，只丢那两个，好的照写，不拿收到的时间顶上去；连编号都没写的只记一笔",
    [offer(x, "price_cents") for x in names] == [(1000,), None, (1000,), None, (1000,), None]
    and counts(bt) == ("running", 6, 0, 3, 0, 0, 0)
    and sizes(bt) == [(1, "leased", 1), (2, "ready", 0)]
    and all(x in box(u)[2] for x in (names[1], names[3], "没写是几点打开的", "None：")),
    (counts(bt), sizes(bt), box(u)),
)
clean()
bt, _ = batch(names[:2])
u = hand(claim(), [item(x, "09:00") for x in names[:2]])
boss.execute("""update collect.inbox set body='{"key":1}' where submit_id=%s""", (u,))
for _ in range(3):
    write()
check(
    "里面不是一个数组，算整份解不开",
    sizes(bt) == [(2, "ready", 0)] and box(u)[0] == "bad",
    (sizes(bt), box(u)),
)

# ===== 点了“优先采”，后来排进来的也优先 =====
clean()
old_, _ = batch([f"B0OLD{i:05d}" for i in range(250)])
new_ = one(web, 1, OPEN)
more(new_, [f"B0NEW{i:05d}" for i in range(50)])
one(web, 1, "update collect.batches set bumped_at=now() where id=%s", (new_,))
more(new_, [f"B0NEW{i:05d}" for i in range(50, 250)])
line = []
while pk := claim():
    line.append(one(boss, None, "select batch_id from collect.packages where id=%s", (pk[0],)))
    hand(pk, [item(x, "09:00") for x in pk[4]])
    write()
check(
    "名单排到一半点“优先采”：点完以后才排进来的，也排在老的一批前面",
    line == [new_] * 5 + [old_] * 5,
    [("新" if x == new_ else "老") for x in line],
)

# ===== 几点以后采到的才算数 =====
clean()
Q = [f"B0STALE{i:03d}" for i in range(4)]
now_ = datetime.now(UTC)
bq, _ = batch(Q, purpose="daily", lane=2)
hand(claim(loose=False), [item(Q[0], now_ - timedelta(hours=30)), item(Q[1], now_ - timedelta(hours=30), outcome="gone"), item(Q[2], now_ - timedelta(hours=1)), item(Q[3], now_ - timedelta(hours=30), outcome="failed", reason="variant")])  # fmt: skip
write()
wait = "select keys, tries, ready_at > now() + interval '29 minutes' from collect.packages where batch_id=%s and state='ready'"
mid = (counts(bq), rows(boss, None, wait, (bq,)))
check(
    "每天那一档要 12 小时以内的，30 小时前采的不算采到，过一阵再来；价照样写进商品",
    mid == (("running", 4, 0, 1, 0, 0, 1), [(Q[:2], 1, True)])
    and offer(Q[0], "price_cents") == (1000,)
    and log(bq, Q[3]) == ("failed", "variant", None, 1),
    mid,
)
for _ in range(2):
    pretend("update collect.packages set ready_at=now() where batch_id=%s and state='ready'", (bq,))
    hand(claim(loose=False), [item(x, now_ - timedelta(hours=30)) for x in Q[:2]])
    write()
check(
    "一直只有旧的，记成没采到，写明是太早了，这一批做得完",
    counts(bq) == ("done", 4, 0, 1, 0, 0, 3) and log(bq, Q[0])[:2] == ("failed", "too_old"),
    (counts(bq), log(bq, Q[0])),
)
bq, _ = batch(Q[:1], purpose="recollect")
at = one(boss, None, "select need_after from collect.packages where batch_id=%s", (bq,))
hand(claim(loose=False), [item(Q[0], at - timedelta(milliseconds=600))])
write()
check("钟差按整秒算，差不到一秒的不计较", counts(bq)[:4] == ("done", 1, 0, 1), counts(bq))

# ===== 换过去以前，旧采集器每天那份 =====
clean()
GO = [f"B0PAST{i:04d}" for i in range(3)]
early = now_ - timedelta(hours=13, minutes=30)
bq, _ = batch(GO, purpose="daily", lane=2)
WAITS = "select batch_id, state, tries, keys from collect.packages where cardinality(keys) > 0"
was = (rows(boss, None, WAITS), counts(bq))
with Tx(owner) as k:
    old = run(k, "old_pack", team=1, site="US", scope="10001")[0]
u = hand(
    (old["package"], 0, 2, "product", None),
    [item(GO[0], early), item(GO[1], early, outcome="failed", reason="blocked"), item(GO[2], early, days=99999)],
    c=owner,
)  # fmt: skip
r = [write() for _ in range(3)][-1]
check(
    "旧采集器每天那份进来以后：没有多出等着采的包，太早的、被拦的、写坏的都不排给新采集器；别的批次的数也不动",
    (rows(boss, None, WAITS), counts(bq)) == was
    and was[0] == [(bq, "ready", 0, GO)]
    and counts(old["batch_id"]) == ("done", 0, 0, 0, 0, 0, 0)
    and (claim() or [0])[0] != old["package"]
    and claim() is None,
    (rows(boss, None, WAITS), counts(bq), counts(old["batch_id"])),
)
PAST = "select p.code, h.outcome, h.price_cents from catalog.offer_obs h join catalog.offers o on o.id=h.offer_id join catalog.products p on p.id=o.product_id where p.code like 'B0PAST%%' order by 1"
check(
    "旧的那份只写商品和历史：价写进了商品，时间是它自己写的；写坏的只丢它一个，原件留着",
    offer(GO[0], "price_cents, o.seen_at") == (1000, early)
    and rows(web, 1, PAST) == [(GO[0], "ok", 1000), (GO[1], "failed", None)]
    and r["settle"] == []
    and box(u)[0] == "bad"
    and GO[2] in box(u)[2],
    (offer(GO[0], "price_cents, o.seen_at"), rows(web, 1, PAST), box(u)),
)

# ===== 晚到的一份，撞上有人撤 =====
clean()
bx, _ = batch([A, B])
pk = claim()
pretend("update collect.packages set ready_at=now()-interval '1 s' where id=%s", (pk[0],))
one(col, None, "select count(*) from collect.claim('w1', '{}')")
hand(pk, [item(A, "22:00")])
busy = conn("web")
busy.execute("select set_config('app.team_id','1',false)")
busy.execute("begin")
busy.execute("update collect.batches set hidden_at=now() where id=%s", (bx,))


def cancel():
    one(conn("web"), 1, "update collect.batches set state='cancelled' where id=%s", (bx,))


def late_write():
    time.sleep(0.3)
    write(conn("apply"))


def let():
    time.sleep(0.6)
    busy.execute("commit")


e = together(cancel, late_write, let)
check(
    "晚到的一份正在写，同时有人撤这一批：先后锁的次序一样，两边都成，没有互相等死",
    e == [None] * 3 and counts(bx)[0] == "cancelled" and counts(bx)[3] == 1,
    (e, counts(bx)),
)
check(
    "文件里的每一条都跑过了",
    set(SQL)
    == {
        "take",
        "package",
        "clock",
        "gaps",
        "products",
        "details",
        "rank_roots",
        "signals",
        "offers_seen",
        "offers_tried",
        "obs",
        "search_products",
        "search_found",
        "search_done",
        "settle",
        "finish",
        "lost",
        "failed",
        "unreadable",
        "reuse",
        "pack",
        "reused",
        "listed",
        "filled",
        "go_on",
        "old_pack",
        "keep_steady",  # 在 collect.py 里跑
    },
    set(SQL),
)
done()
