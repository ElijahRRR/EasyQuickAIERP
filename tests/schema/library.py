"""模块 library：商品库列表、标题搜索、别的模块放到列表上的数字。"""
# ruff: noqa: E501

import time

import psycopg

from tests.schema.harness import (
    Tx,
    bad_values,
    boss,
    check,
    col,
    conn,
    done,
    fails,
    isolated,
    one,
    owner,
    products,
    put,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
products(20)
SEEN = """insert into catalog.offers(product_id,zip,for_team,price_cents,ship_cents,stock,days,missing,seen_at,parser_ver,tried_at,outcome)
 values (%(p)s,%(zip)s,%(team)s,%(price)s,0,5,3,'{}',%(at)s,100,%(at)s,'ok')
 on conflict (product_id,zip,for_team) do update set price_cents=excluded.price_cents, seen_at=excluded.seen_at, tried_at=excluded.tried_at, outcome='ok', reason=null"""


def seen(p, at, price, zip_="10001", team=None):
    """2026-12-01 几点几分采到的价，照写入者的办法写进去。"""
    v = {"p": p, "at": f"2026-12-01 {at}+00", "price": price, "zip": zip_, "team": team}
    return one(conn("apply"), None, SEEN, v)


for i in range(1, 13):
    seen(i, "08:00", 1000 + i)
boss.execute("update catalog.products set brand_key='acme', category_id=7 where id<=12")
ADD = "insert into library.team_products(team_id,product_id) select {0},id from catalog.products where id between {1} and {2} order by id"
one(web, 1, ADD.format(1, 1, 12))
one(web, 2, ADD.format(2, 9, 20))
FRESH = "select site, cost_cents, stock, brand_key, live_shops, sold_30 from library.team_products where product_id=5"
fresh = rows(web, 1, FRESH)
#: 加商品的程序在同一个事务里给自己排的那个任务，做的就是这一句
CP = "select library.copy_offers(%s::bigint[])"
for team, new in ((1, range(1, 13)), (2, range(9, 21))):
    one(worker, team, CP, (list(new),))

# ===== 团队隔离 =====
check(
    "写明团队只看到本团队",
    one(web, 1, "select count(*) from library.team_products where team_id=1") == 12,
)
check(
    "漏写团队条件，也只看到本团队", one(web, 1, "select count(*) from library.team_products") == 12
)
check(
    "没说是哪个团队，一行都看不到",
    one(web, None, "select count(*) from library.team_products") == 0,
)
check(
    "改别的团队的行，改到 0 行",
    one(web, 1, "update library.team_products set stock=1 where team_id=2") == 0,
)
fails(
    "往别的团队里加行，被拒",
    web,
    1,
    "insert into library.team_products(team_id,own_key) values (2,'x')",
    want="row-level security",
)
with Tx(web, all_=True) as k:
    check(
        "看全部能看到两个团队",
        k.execute("select count(distinct team_id) from library.team_products").fetchone()[0] == 2,
    )
try:
    with Tx(web, all_=True) as k:
        k.execute("update library.team_products set stock=1")
    check("看全部时写不了", False)
except psycopg.Error as e:
    check("看全部时写不了", "permission denied" in str(e), str(e))
fails(
    "写入者碰不到商品库", put, None, "select * from library.team_products", want="permission denied"
)
fails(
    "采集接口碰不到商品库",
    col,
    None,
    "select * from library.team_products",
    want="permission denied",
)

# ===== 标题搜索 =====
check(
    "搜标题只出本团队的，一个不漏",
    one(web, 1, "select count(*) from library.search_titles('lamp')") == 12
    and one(web, 2, "select count(*) from library.search_titles('lamp')") == 12,
)
one(
    put,
    None,
    "update catalog.products set title='wooden stool', seen_at=now(), parser_ver=1 where id=10",
)
check(
    "标题改了，商品库听到一声、把词重算，搜索就跟上；没变的不写",
    one(worker, 1, "select library.refresh_words(array[9,10]::bigint[])") == 1
    and one(web, 1, "select count(*) from library.search_titles('lamp')") == 11
    and one(web, 2, "select count(*) from library.search_titles('stools')") == 1,
)
one(web, 1, "delete from library.team_products where product_id in (1,2)")
check(
    "本团队拿掉两个，只影响本团队",
    one(web, 1, "select count(*) from library.search_titles('lamp')") == 9
    and one(web, 2, "select count(*) from library.search_titles('lamp')") == 11,
)
WORDS = "select team_ids from library.product_search where product_id=%s"
check(
    "只有进了某个团队商品库的，才占一行搜索；最后一个团队拿掉，那一行也没了",
    rows(boss, None, WORDS, (1,)) == []
    and rows(boss, None, WORDS, (12,)) == [([1, 2],)]
    and one(boss, None, "select count(*) from library.product_search") == 18,
)
check(
    "没进过商品库的，喊了也不给它建",
    one(worker, 1, "select library.refresh_words(array[1]::bigint[])") == 0
    and rows(boss, None, WORDS, (1,)) == [],
)
fails(
    "网页直接读搜索表，被拒",
    web,
    1,
    "select * from library.product_search",
    want="permission denied",
)
fails(
    "网页自己重算搜索词，被拒",
    web,
    1,
    "select library.refresh_words(array[3]::bigint[])",
    want="permission denied",
)
fails(
    "借触发器函数改搜索词，被拒",
    web,
    1,
    "create temp table t0(team_id bigint, product_id bigint); create trigger x after insert on t0 referencing new table as rows_in for each statement execute function library.team_products_follow()",
    want="permission denied",
)
with Tx(web, all_=True) as k:
    check(
        "看全部时也能搜标题",
        k.execute("select count(*) from library.search_titles_all('lamp')").fetchone()[0] == 17,
    )
fails(
    "一个团队的身份，搜不了全部团队的",
    web,
    1,
    "select library.search_titles_all('lamp')",
    want="permission denied",
)
check(
    "挑这一页时，别的团队的商品挑不出来",
    one(web, 1, "select count(*) from library.titles_hit(array[18,19,20],'lamp')") == 0
    and one(web, 2, "select count(*) from library.titles_hit(array[18,19,20],'lamp')") == 3,
)
check("最多取几个，管用", one(web, 2, "select count(*) from library.search_titles('lamp',2)") == 2)
one(
    put,
    None,
    "update catalog.products set brand='Zorpex', seen_at=now(), parser_ver=1 where id=11",
)
one(worker, 2, "select library.refresh_words(array[11]::bigint[])")
check(
    "品牌也搜得到；哪个团队的后台重算都一样，两个团队都跟上",
    [one(web, t, "select count(*) from library.search_titles('zorpex')") for t in (1, 2)] == [1, 1],
)

# ===== 价格抄进列表 =====


def row11():
    with Tx(web, 1) as k:
        return k.execute(
            "select cost_cents, up_cents from library.team_products where product_id=11"
        ).fetchone()


check(
    "刚加进来的那一行什么都是空，不是 0：价格还没抄，几家店在卖、30 天卖几件还没算",
    fresh == [(None,) * 6],
    fresh,
)
check(
    "加完排的那个任务一跑，站点、价格、库存、品牌、类目就抄好，不等下一次采集",
    rows(
        web,
        1,
        "select site, cost_cents, up_cents, stock, days, brand_key, category_id from library.team_products where product_id=5",
    )
    == [("US", 1005, None, 5, 3, "acme", 7)],
)
check(
    "没采到过的也加得进来，价格是空，不是 0",
    rows(web, 2, "select cost_cents, stock from library.team_products where product_id=20")
    == [(None, None)],
)
seen(11, "11:00", 1200)
one(worker, 1, CP, ([11],))
seen(11, "11:05", 1500)
one(worker, 1, CP, ([11],))
a1 = row11()
seen(11, "11:10", 1500)
one(worker, 1, CP, ([11],))
a2 = row11()
boss.execute("update catalog.offers set known_since=now()-interval '8 days' where product_id=11")
last = one(boss, None, "select min(id)-1 from catalog.offers where product_id=11")
ids = one(worker, 1, "select product_ids from catalog.clear_rises(%s, 1)", (last,))
one(worker, 1, CP, (ids,))
check(
    "涨过一次，下一次价没变，列表里的“涨了多少”还在；一星期没再变，每晚清掉以后才是 0",
    (a1, a2) == ((1500, 300), (1500, 300)) and ids == [11] and row11() == (1500, 0),
    (a1, a2, ids, row11()),
)
check("没变的不写，从头全抄一遍也不怕", one(worker, 1, CP, (list(range(1, 21)),)) == 0)
seen(12, "11:00", 1, zip_="60601", team=1)
check(
    "买家邮编的价变了，不碰商品库列表",
    one(worker, 1, CP, ([12],)) == 0
    and one(web, 1, "select cost_cents from library.team_products where product_id=12") == 1012,
)
one(
    put,
    None,
    "update catalog.products set brand_key='newco', category_id=8, seen_at=now(), parser_ver=2 where id=11",
)
check(
    "品牌、类目变了，也由这一处抄",
    one(worker, 1, CP, ([11],)) == 1
    and rows(web, 1, "select brand_key, category_id from library.team_products where product_id=11")
    == [("newco", 8)],
)


def slow():
    with Tx(conn("web"), 1) as k:
        k.execute("update library.team_products set state_at=now() where product_id in (8,9,10,12)")
        time.sleep(0.5)


def copy1():
    time.sleep(0.1)
    one(conn("worker"), 1, CP, ([8, 9, 10, 11, 12],))


def newp():
    time.sleep(0.25)
    seen(11, "11:20", 1700)
    one(conn("worker"), 1, CP, ([11],))


boss.execute("cluster library.team_products using team_products_pkey")
boss.execute("analyze library.team_products")
seen(11, "11:15", 1600)
seen(9, "11:15", 777)
e = together(slow, copy1, newp)
check(
    "几个后台同时抄，慢的不会用旧价盖掉新价",
    e == [None] * 3 and row11() == (1700, 100),
    (e, row11()),
)


def writer():
    with Tx(conn("apply")) as k:
        v = {"p": 13, "at": "2026-12-01 11:30+00", "price": 2000, "zip": "10001", "team": None}
        k.execute(SEEN, v)
        time.sleep(0.5)
    one(conn("worker"), 1, CP, ([13],))  # 写入者喊的那一声，听众去抄


def adder():
    time.sleep(0.2)
    with Tx(conn("web"), 1) as k:
        k.execute("insert into library.team_products(team_id,product_id) values (1,13)")
        time.sleep(0.9)
    one(conn("worker"), 1, CP, ([13],))  # 自己排的那个任务，这一行存好了才轮得到


seen(13, "11:00", 1000)
e = together(writer, adder)
check(
    "写入者正在改价，网页同时加商品：抄到的是新价，不会停在旧价",
    e == [None] * 2
    and one(web, 1, "select cost_cents from library.team_products where product_id=13") == 2000,
    e,
)
one(web, 1, "delete from library.team_products where product_id=13")
fails("网页自己抄价格，被拒", web, 1, CP, ([11],), want="permission denied")
check(
    "建表账号补数据，改得到行",
    owner.execute("update library.team_products set state_reason='补' where team_id=2").rowcount
    == 12,
)

# ===== 别的模块放到列表上的数字 =====
PM = "select library.put_metric(%s,%s::bigint[],%s::integer[])"
check(
    "30 天卖了几件、几家店在卖，都从一个函数进来；没变的不写；别的团队的不动",
    one(worker, 1, PM, ("sold_30", [3, 4, 9], [7, 0, 5])) == 3
    and one(worker, 1, PM, ("sold_30", [3, 4, 9], [7, 0, 6])) == 1
    and one(worker, 1, PM, ("live_shops", [3], [2])) == 1
    and rows(web, 1, "select sold_30, live_shops from library.team_products where product_id=3")
    == [(7, 2)]
    and rows(web, 2, "select sold_30 from library.team_products where product_id=9") == [(None,)],
)
check(
    "算过、没卖过的是 0，没算过的是空，两样分得开",
    rows(web, 1, "select sold_30 from library.team_products where product_id in (4,5) order by id")
    == [(0,), (None,)],
)
one(web, 1, "insert into library.team_products(team_id,own_key) values (1,'OWN-1')")
check(
    "跟卖、自建的没有商品编号，按货号放",
    one(worker, 1, "select library.put_metric_own('sold_30','{OWN-1,没有}','{4,1}')") == 1
    and rows(web, 1, "select sold_30, site from library.team_products where own_key='OWN-1'")
    == [(4, None)],
)
PO = "select library.put_metric_own(%s,%s::text[],%s::integer[])"
one(web, 2, "insert into library.team_products(team_id,own_key) values (2,'OWN-1')")
check(
    "两个团队有同一个货号，甲放数，乙的不动",
    one(worker, 1, PO, ("sold_30", ["OWN-1"], [6])) == 1
    and rows(web, 2, "select sold_30 from library.team_products where own_key='OWN-1'")
    == [(None,)],
)
fails("没登记的数字，放不进来", worker, 1, PM, ("profit", [3], [1]), want="没登记的数字")
owner.execute("call library.add_metric('profit','30 天利润','money','cents',true)")
check(
    "加一个数字：别的模块在自己的建表文件里写一句，加列和登记一次做完，函数一个字不改",
    one(worker, 1, PM, ("profit", [3], [-250])) == 1
    and rows(
        web, 1, "select m_profit from library.team_products where product_id in (3,4) order by id"
    )
    == [(-250,), (None,)]
    and rows(
        web, 1, "select col, unit, can_filter, can_sort from library.metrics where code='profit'"
    )
    == [("m_profit", "cents", True, False)],
)
fails(
    "没写对单位的，加不进来，列也不会留下",
    owner,
    None,
    "call library.add_metric('heat','过季分','season','分',true)",
    want="metrics_unit_check",
)
check(
    "加到一半不成，列表上没有多出一列",
    one(
        boss,
        None,
        "select count(*) from pg_attribute where attrelid='library.team_products'::regclass and attname='m_heat'",
    )
    == 0,
)
fails(
    "网页和后台都加不了数字",
    worker,
    1,
    "call library.add_metric('heat','过季分','season','score_x10',true)",
    want="permission denied",
)
for n, sql in (
    (
        "加进来时",
        "insert into library.team_products(team_id,own_key,sold_30) values (1,'OWN-2',999)",
    ),
    ("以后", "update library.team_products set sold_30=999"),
    (
        "新加的那一列，加进来时",
        "insert into library.team_products(team_id,own_key,m_profit) values (1,'OWN-2',999)",
    ),
    ("新加的那一列，以后", "update library.team_products set m_profit=999"),
):
    fails(f"网页不能自己填这些数字（{n}），被拒", web, 1, sql, want="permission denied")
one(
    web,
    1,
    "insert into library.team_products(team_id,own_key) select 1,'PAR-'||g from generate_series(1,60) g",
)
for code in ("rush_a", "rush_b"):
    owner.execute(f"call library.add_metric('{code}','x','money','count',true)")


def pour(code, way):
    """同一批货号，次序打乱，一轮一轮放。"""

    def f():
        c = conn("worker")
        for i in range(12):
            keys = sorted((f"PAR-{g}" for g in range(1, 61)), key=lambda k: hash((k, way, i)))
            one(c, 1, PO, (code, keys, [i * 10 + way] * 60))

    return f


e = together(pour("sold_30", 1), pour("rush_a", 2), pour("rush_b", 3), pour("live_shops", 4))
check("几块同时给跟卖、自建的放数，不会互相等死", e == [None] * 4, e)

# ===== 关掉一块、拆掉一块 =====
#: 页面和接口取列表上有哪几个数，都用这一句
SHOWN = (
    "select code from library.metrics where core.is_on(owner, core.current_team()) order by code"
)
all_ = [r_[0] for r_ in rows(web, 1, SHOWN)]
one(worker, 1, "insert into core.switches(module,team_id,why,by_whom) values ('money',1,'试','甲')")
off = [r_[0] for r_ in rows(web, 1, SHOWN)]
check(
    "关掉一块，它放在列表上的数就不出现、也选不到；别的团队照旧，再打开就回来",
    set(all_) - set(off) == {"profit", "rush_a", "rush_b"}
    and "sold_30" in off
    and [r_[0] for r_ in rows(web, 2, SHOWN)] == all_
    and one(worker, 1, "delete from core.switches where module='money'") == 1
    and [r_[0] for r_ in rows(web, 1, SHOWN)] == all_,
    (all_, off),
)
owner.execute("call library.drop_metric('rush_a')")
LEFT = "select (select count(*) from library.metrics where code=%s) + (select count(*) from pg_attribute where attrelid='library.team_products'::regclass and attname='m_'||%s)"
check(
    "拆掉一块，它的数连登记带列一起拿走，不留半个",
    one(boss, None, LEFT, ("rush_a", "rush_a")) == 0
    and one(boss, None, LEFT, ("rush_b", "rush_b")) == 2,
)
fails(
    "拿走以后，放数的报错，不会悄悄丢掉", worker, 1, PM, ("rush_a", [3], [1]), want="没登记的数字"
)
owner.execute("call library.drop_metric('rush_b')")
owner.execute("call library.add_metric('rush_b','又加回来','money','count',true)")
check(
    "拿走了还能再加，加回来是空的，不会带着旧数",
    rows(web, 1, "select distinct m_rush_b from library.team_products") == [(None,)],
)
owner.execute("call library.drop_metric('rush_b')")
for code in ("sold_30", "live_shops", "没有这个"):
    fails(
        f"{code}：不是用 add_metric 加的，拿不掉",
        owner,
        None,
        f"call library.drop_metric('{code}')",
        want="拿不掉",
    )
fails(
    "网页和后台都拿不走数字",
    worker,
    1,
    "call library.drop_metric('profit')",
    want="permission denied",
)
one(web, 1, "delete from library.team_products where own_key like 'PAR-%%'")
fails("网页也调不了那个函数", web, 1, PM, ("sold_30", [3], [1]), want="permission denied")
fails("编号和数字个数对不上，被拒", worker, 1, PM, ("sold_30", [3, 4], [1]), want="个数不一样")
MT = "insert into library.metrics values ('x',%s,'x','x','count',true,false)"
fails("登记一个列表上没有的列，被拒", owner, None, MT, ("no_such",), want="没有可以放数字的这一列")
fails(
    "成本那一列归商品库自己，别人登记不了",
    owner,
    None,
    MT,
    ("cost_cents",),
    want="没有可以放数字的这一列",
)
fails("状态那一列不是数字，登记不了", owner, None, MT, ("state",), want="没有可以放数字的这一列")
fails("两个数字抢同一列，被拒", owner, None, MT, ("sold_30",), want="metrics_col_key")

# ===== 一次加很多个，几个人一起加 =====
boss.execute(
    "insert into catalog.products(site,code,title) select 'US','C0'||lpad(g::text,8,'0'),'zebra rug '||g from generate_series(1,12000) g"
)
boss.execute(
    "insert into library.team_products(team_id,product_id,added_at) select 1,id,now()+id*interval '1 ms' from catalog.products where title like 'zebra%'"
)
new50 = one(
    web,
    1,
    "select array_agg(product_id) from (select product_id from library.team_products order by added_at desc,id desc limit 50) x",
)
check(
    "很常见的词，搜出来第一页是最新的 50 个",
    one(
        web,
        1,
        "select array_agg(product_id) from (select product_id from library.team_products where product_id in (select library.search_titles('zebra')) order by added_at desc,id desc limit 50) x",
    )
    == new50,
)
boss.execute("update library.team_products set sold_30 = id % 997 where team_id=1 and id % 3 = 0")
boss.execute("analyze library.team_products")
SOLD = "select id, sold_30 from library.team_products where team_id=1 order by sold_30 desc nulls last, id desc limit 50"
plan = "\n".join(r[0] for r in rows(web, 1, "explain " + SOLD))
check(
    "卖得多的在前：一大半还没算过，照样沿着索引取，不把整张表排一遍",
    "tp_sold" in plan and "Sort" not in plan,
    plan,
)
top = rows(web, 1, SOLD)
check(
    "还没算过的排在最后，不会排到卖得最多的前面",
    top[0][1] == 996
    and top == sorted(top, key=lambda r: (-r[1], -r[0]))
    and rows(
        web,
        1,
        "select sold_30 from library.team_products where team_id=1 order by sold_30 desc nulls last, id desc limit 1 offset 12000",
    )
    == [(None,)],
    top[:3],
)
check(
    "沿排序看一段再挑，答案一样",
    one(
        web,
        1,
        "select array_agg(product_id) from (select product_id from (select * from library.team_products order by added_at desc,id desc limit 3000) t where product_id in (select library.titles_hit(array(select product_id from library.team_products order by added_at desc,id desc limit 3000),'zebra')) order by added_at desc,id desc limit 50) x",
    )
    == new50,
)


def load(c, team, order):
    def f():
        for i in range(0, 4000, 500):
            with Tx(c, team) as k:
                k.execute(
                    f"insert into library.team_products(team_id,product_id) select {team},id from (select id from catalog.products where title like 'zebra%%' order by id limit 500 offset {i}) x order by {order} on conflict do nothing"
                )

    return f


one(
    web,
    1,
    "delete from library.team_products where product_id in (select library.search_titles('zebra'))",
)


def retitle():
    one(
        conn("apply"),
        None,
        "update catalog.products set title=title||'!', seen_at=clock_timestamp(), parser_ver=1 where title like 'zebra%%'",
    )
    ids = one(
        boss,
        None,
        "select array_agg(id order by id desc) from catalog.products where title like 'zebra%%'",
    )
    one(conn("worker"), 1, "select library.refresh_words(%s)", (ids,))


bad3 = []
for _ in range(3):
    bad3 += [
        x
        for x in together(load(conn("web"), 1, "id"), load(conn("web"), 2, "id desc"), retitle)
        if x
    ]
    for t in (1, 2):
        one(
            web,
            t,
            "delete from library.team_products where product_id in (select library.search_titles('zebra'))",
        )
check("两个团队同时加同一批，采集同时改标题，不会互相等死", bad3 == [], bad3)
one(
    web,
    1,
    "insert into library.team_products(team_id,product_id) select 1,id from catalog.products where title like 'zebra%%' order by id limit 30",
)


def same(t):
    return lambda: one(
        conn("web"),
        t,
        "insert into library.team_products(team_id,product_id) select core.current_team(),id from catalog.products where title like 'zebra%%' and id%%7=0 order by id on conflict do nothing",
    )


together(same(1), same(2))
check(
    "同时加同一批，两个团队的标记都在",
    boss.execute(
        "select count(*) from library.product_search s join catalog.products p on p.id=s.product_id where p.title like 'zebra%' and p.id%7=0 and not s.team_ids @> array[1,2]"
    ).fetchone()[0]
    == 0,
)

# ===== 加进来以后不能改的，不许重复的 =====
fails(
    "加进来的商品，不能改成另一个",
    owner,
    None,
    "update library.team_products set product_id=5 where product_id=3",
    want="不能改",
)
fails(
    "改到别的团队，被拒",
    owner,
    None,
    "update library.team_products set team_id=2 where product_id=3 and team_id=1",
    want="不能改",
)
fails(
    "自建货号改成另一个，被拒",
    owner,
    None,
    "update library.team_products set own_key='OWN-9' where own_key='OWN-1'",
    want="不能改",
)
fails(
    "既没有商品编号也没有货号，存不进去",
    web,
    1,
    "insert into library.team_products(team_id) values (1)",
    want="check",
)
for n, t, sql, w in (
    (
        "同一个商品加进同一个团队两次",
        2,
        "insert into library.team_products(team_id,product_id) values (2,20)",
        "team_products_product",
    ),
    (
        "同一个自建货号加两次",
        1,
        "insert into library.team_products(team_id,own_key) values (1,'OWN-1')",
        "team_products_own",
    ),
    (
        "指着没有的商品（商品库）",
        2,
        "insert into library.team_products(team_id,product_id) values (2,99999999)",
        "violates foreign key",
    ),
    (
        "团队编号写错成没有的团队（商品库）",
        99,
        "insert into library.team_products(team_id,own_key) values (99,'X')",
        "violates foreign key",
    ),
):
    fails(n + "，被拒", web, t, sql, want=w)

bad_values(
    "library.team_products.state=zzz;library.metrics.code=大写;library.metrics.unit=zzz;library.product_search.team_ids={}"
)
isolated("library")
rights(
    "library",
    """team_products(team_id,product_id,own_key,brand_key,category_id,cost_cents,stock,days,state,state_at,state_reason) team insert
       team_products team delete
       team_products(state,state_at,state_reason,brand_key,category_id,cost_cents,stock,days) team update""",
    hidden="product_search:team product_search:all",
)
done()
