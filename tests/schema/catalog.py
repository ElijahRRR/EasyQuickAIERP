"""模块 catalog：站点、商品、报价、历史、搜索。新旧只比（采到时间，解析版本）。写入者是 put 这个账号。"""
# ruff: noqa: E501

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
    pretend,
    products,
    put,
    rights,
    rows,
    two_teams,
    web,
    worker,
)

two_teams()
products(20)
SEEN = """insert into catalog.offers(product_id,zip,for_team,price_cents,ship_cents,prime_free,stock,stock_state,missing,seen_at,parser_ver,tried_at,outcome)
 values (%(p)s,%(zip)s,%(team)s,%(price)s,%(ship)s,%(prime)s,%(stock)s,'in_stock',%(missing)s,%(at)s,%(ver)s,%(at)s,'ok')
 on conflict (product_id,zip,for_team) do update set price_cents=excluded.price_cents, ship_cents=excluded.ship_cents, prime_free=excluded.prime_free, stock=excluded.stock,
 missing=excluded.missing, seen_at=excluded.seen_at, parser_ver=excluded.parser_ver, tried_at=excluded.tried_at, outcome='ok', reason=null"""


def seen(p, at, price, ship=0, **more):
    """2026-12-01 几点几分采到的，记进去。返回改了几行，0 就是作废。"""
    v = {"zip": "10001", "team": None, "prime": None, "stock": 5, "missing": [], "ver": 100}
    return one(
        put,
        None,
        SEEN,
        {**v, "p": p, "at": f"2026-12-01 {at}+00", "price": price, "ship": ship, **more},
    )


def tried(p, at, how, reason=None):
    return one(
        put,
        None,
        "update catalog.offers set tried_at=%s, outcome=%s, reason=%s where product_id=%s and for_team is null",
        (f"2026-12-01 {at}+00", how, reason, p),
    )


def off(p, c):
    return one(web, 1, f"select {c} from catalog.offers where product_id={p} and for_team is null")


def price(p):
    return rows(
        web,
        1,
        "select cost_cents, up_cents from catalog.offers where product_id=%s and for_team is null",
        (p,),
    )[0]


# ===== 站点：加一个站点只加一行 =====
owner.execute(
    r"insert into catalog.sites values ('UK','亚马逊英国','amazon','GBP','^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$','^[A-Z0-9]{10}$','SW1A 1AA')"
)
uk = one(web, 1, "insert into catalog.products(site,code) values ('UK','B000000001') returning id")
check(
    "加一个英国站，只加了一行，商品和报价就存得进来；和美国站同一个编号是两个商品",
    uk > 20 and seen(uk, "08:00", 900, 100, zip="SW1A 1AA") == 1 and off(uk, "site") == "UK",
)
check(
    "默认邮编那一份，每个站点各用各的，查的人不用知道；带着币种，英镑不会当成美元比大小",
    seen(1, "08:00", 500) == 1
    and rows(
        web,
        1,
        "select product_id, cost_cents, currency from catalog.pub_home_offers where product_id in (1,%s) order by 1",
        (uk,),
    )
    == [(1, 500, "USD"), (uk, 1000, "GBP")],
)
fails(
    "英国站的商品写美国的邮编，被拒",
    put,
    None,
    "insert into catalog.offers(product_id,zip) values (%s,'10001')",
    (uk,),
    want="不像 UK 的邮编",
)
fails(
    "没登记的站点，商品存不进去",
    web,
    1,
    "insert into catalog.products(site,code) values ('FR','B000000001')",
    want="violates foreign key",
)
fails(
    "站点写成小写，存不进去",
    web,
    1,
    "insert into catalog.products(site,code) values ('us','B0NEW00003')",
    want="violates foreign key",
)
fails(
    "登记站点时，默认邮编自己都不合规矩，被拒",
    owner,
    None,
    "insert into catalog.sites values ('DE','德国','amazon','EUR','^[0-9]{5}$','^[A-Z0-9]{10}$','1')",
    want="check",
)

# ===== 商品编号 =====
check(
    "网页能补一个新 ASIN 的编号",
    one(web, 1, "insert into catalog.products(site,code) values ('US','B0NEW00001') returning id")
    > 0,
)
fails(
    "小写的 ASIN 存不进去",
    web,
    1,
    "insert into catalog.products(site,code) values ('US','b0new00002')",
    want="不像 US 的商品编号",
)
fails(
    "同一个 ASIN 建两个商品，被拒",
    web,
    1,
    "insert into catalog.products(site,code) values ('US','B000000005')",
    want="products_site_code_key",
)
fails(
    "网页建新商品时带标题，被拒",
    web,
    1,
    "insert into catalog.products(site,code,title) values ('US','B0NEW00009','x')",
    want="permission denied",
)
fails(
    "网页改共用商品资料，被拒",
    web,
    1,
    "update catalog.products set title='x'",
    want="permission denied",
)
fails(
    "网页建不了报价，要采就去排队",
    web,
    1,
    "insert into catalog.offers(product_id,zip) values (5,'10001')",
    want="permission denied",
)
fails(
    "是哪个商品，存进来以后不能改",
    put,
    None,
    "update catalog.products set code='B0OTHER001', seen_at=now(), parser_ver=1 where id=5",
    want="不能改",
)

# ===== 旧的盖不掉新的：报价 =====
check(
    "第一次采到，“涨了多少”是空，不是 0", (seen(11, "08:00", 1000), price(11)) == (1, (1000, None))
)
check("采到新价，记下涨了多少", (seen(11, "09:00", 1200), price(11)) == (1, (1200, 200)), price(11))
check(
    "同一份结果再交一次，涨价标记还在；同一次采集换了个价再交，不收",
    (seen(11, "09:00", 1200), price(11)) == (1, (1200, 200))
    and (seen(11, "09:00", 1250), price(11)) == (0, (1200, 200)),
    price(11),
)
check(
    "更早采的晚到，盖不掉新价", seen(11, "08:40", 900) == 0 and price(11) == (1200, 200), price(11)
)
check(
    "更早采的，解析版本再高也盖不掉",
    seen(11, "08:40", 900, ver=900) == 0 and price(11) == (1200, 200),
    price(11),
)
check(
    "解析改对了重放同一次：版本更高才盖得上，“涨了多少”和更早那次比，不和自己比",
    seen(11, "09:00", 1300, ver=101) == 1
    and price(11) == (1300, 300)
    and seen(11, "09:00", 1, ver=100) == 0,
    price(11),
)
check(
    "涨过一次，下一次价没变：“涨了多少”还在，不清掉",
    seen(11, "09:30", 1300) == 1 and price(11) == (1300, 300),
    price(11),
)
check(
    "重放价没变的那一次，解析出来其实又涨了：和前一次比，不和更早的比",
    seen(11, "09:30", 1350, ver=101) == 1
    and price(11) == (1350, 50)
    and seen(11, "09:30", 1300, ver=102) == 1
    and price(11) == (1300, 0),
    price(11),
)
check(
    "第一次采到的那一份改了解析，没有更早的可以比，“涨了多少”还是空",
    seen(16, "08:00", 500) == 1 and seen(16, "08:00", 700, ver=101) == 1 and price(16) == (700, None),
    price(16),
)  # fmt: skip
check(
    "一直是一个价，“涨了多少”一直是空，不变成 0",
    seen(16, "08:30", 700) == 1 and price(16) == (700, None),
    price(16),
)
check(
    "降价记成负的",
    seen(16, "08:40", 650) == 1 and price(16) == (650, -50),
    price(16),
)
check(
    "这次没采到，照样能记",
    tried(11, "09:40", "failed", "blocked") == 1 and off(11, "price_cents") == 1300,
)
fails(
    "没采到的原因写没登记的，被拒",
    put,
    None,
    "update catalog.offers set tried_at=now(), outcome='failed', reason='zzz' where product_id=11",
    want="violates foreign key",
)
check(
    "只改价不写新的采到时间，改不动",
    one(put, None, "update catalog.offers set price_cents=1 where product_id=11") == 0,
)
check(
    "把采到的时间清成空，改不动",
    one(put, None, "update catalog.offers set seen_at=null, parser_ver=null where product_id=11")
    == 0,
)

seen(13, "10:00", 1200)
tried(13, "10:05", "gone")
tried(13, "10:10", "failed", "blocked")
check(
    "亚马逊上没有了，下一次被拦，“没有了”还在",
    off(13, "gone_at") is not None and off(13, "outcome") == "failed",
)
since = off(13, "gone_at")
tried(13, "10:12", "gone")
check("又一次说没有了，“从几点起”不往后挪", off(13, "gone_at") == since)
seen(13, "10:15", 1200)
check("真的又采到，“没有了”才清掉", off(13, "gone_at") is None)
seen(14, "10:05", 1200)
check(
    "晚到的旧“没有了”，盖不掉更新的“采到了”",
    tried(14, "10:00", "gone") == 0 and off(14, "outcome") == "ok",
)
tried(14, "10:30", "gone")
check(
    "晚到的旧“采到了”，盖不掉更新的“没有了”",
    seen(14, "10:25", 1300) == 0 and off(14, "outcome") == "gone",
)

# ===== 没看到就是空 =====
check(
    "没读到运费，成本是空，不当免运费",
    seen(12, "10:00", 100, None, missing=["ship"]) == 1 and off(12, "cost_cents") is None,
)
check(
    "会员免运费：成本就是商品价，不用等运费",
    seen(12, "10:10", 100, None, prime=True) == 1 and off(12, "cost_cents") == 100,
)
fails(
    "又说会员免运费，又写一个运费，被拒：那个数是谁要付的说不清",
    put,
    None,
    SEEN,
    {
        "p": 12,
        "zip": "10001",
        "team": None,
        "price": 100,
        "ship": 500,
        "prime": True,
        "stock": 1,
        "missing": [],
        "at": "2026-12-01 10:20+00",
        "ver": 100,
    },
    want="check",
)
check(
    "会员不免的，加上人人都要付的运费",
    seen(12, "10:30", 100, 599, prime=False) == 1 and price(12) == (699, 599),
    price(12),
)
check(
    "中间一次没读到运费，成本是空，“涨了多少”不动；知道的成本不丢，下次还能比出涨了多少",
    seen(12, "10:40", 100, None, prime=False, missing=["ship"]) == 1
    and price(12) == (None, 599)
    and seen(12, "10:50", 200, 599, prime=False) == 1
    and price(12) == (799, 100),
    price(12),
)
fails(
    "采到了却不写缺哪几样，被拒：不写就分不清是都看到了，还是忘了报",
    put,
    None,
    SEEN,
    {
        "p": 15,
        "zip": "10001",
        "team": None,
        "price": 1,
        "ship": 0,
        "prime": None,
        "stock": 1,
        "missing": None,
        "at": "2026-12-01 10:20+00",
        "ver": 100,
    },
    want="check",
)
fails(
    "只写采到时间不写解析版本，被拒",
    put,
    None,
    "insert into catalog.offers(product_id,zip,seen_at,missing) values (15,'10001',now(),'{}')",
    want="check",
)

# ===== 修数据 =====
FIX = "update catalog.offers set ship_cents=%s where product_id=11 and for_team is null"
check(
    "建表账号搬旧数据，盖不掉更新的报价",
    owner.execute(FIX, (599,)).rowcount == 0
    and owner.execute(
        "update catalog.offers set seen_at=seen_at-interval '20 hours', tried_at=tried_at-interval '20 hours', stock=50 where product_id=11"
    ).rowcount
    == 0,
)
with owner.transaction():
    owner.execute("set local app.fix_offers='on'")
    fixed = owner.execute(FIX, (599,)).rowcount
    owner.execute(FIX, (0,))
check("建表账号写明了是修数据，才改得到行", fixed == 1)
with put.transaction():
    put.execute("set local app.fix_offers='on'")
    slip = put.execute(FIX, (599,)).rowcount
check("写入者写了那一句也没用，旧的照样盖不掉新的", slip == 0)

# ===== 涨了多少，留一个星期 =====
boss.execute("delete from catalog.offers")
for p, (now_, was) in enumerate(((1200, 1000), (900, 1000), (1300, 1000), (1000, 1000)), 1):
    seen(p, "06:00", was)
    seen(p, "07:00", now_)
SINCE = "update catalog.offers set known_since=now()-%s::interval where product_id = any(%s)"
pretend(SINCE, ("7 days 1 hour", [1, 2, 4]))
pretend(SINCE, ("6 days 23 hours", [3]))
CLEAR = "select upto, product_ids from catalog.clear_rises(%s, %s)"
last, got = 0, []
while last is not None:
    last, ids = rows(worker, 1, CLEAR, (last, 3))[0]
    got.append(ids)
check(
    "每晚清一遍：成本一星期没再变的清成 0，返回是哪几个商品好去喊一声；还不到一星期的、一直是空的不动",
    [price(p) for p in (1, 2, 3, 4)] == [(1200, 0), (900, 0), (1300, 300), (1000, None)]
    and [sorted(x) for x in got] == [[1, 2], [], []],
    (got, [price(p) for p in (1, 2, 3, 4)]),
)
check(
    "清完了还照样比：下一次真的涨了，从现在的价算起",
    seen(1, "09:00", 1250) == 1 and price(1) == (1250, 50),
    price(1),
)
busy = conn("apply")
pretend(SINCE, ("8 days", [1, 3]))
with Tx(busy) as k:
    k.execute("update catalog.offers set tried_at=now(), outcome='failed', reason='blocked' where product_id=1")  # fmt: skip
    try:
        with Tx(worker, 1) as w:
            w.execute("set local lock_timeout='2s'")  # 真去等了，两秒就当没过，不把测试挂住
            skipped = w.execute(CLEAR, (0, 100)).fetchone()[1]
    except psycopg.errors.LockNotAvailable:
        skipped = "在等写入者"
check("写入者正在改的先跳过，不等它", skipped == [3], skipped)
fails(
    "只有后台能清，网页不行",
    web,
    1,
    CLEAR,
    (0, 100),
    want="permission denied",
)
check(
    "写入者自己写一个“涨了多少”，写不进去",
    one(put, None, "update catalog.offers set up_cents=0, known_since=null where product_id=1") == 1
    and price(1) == (1250, 50),
    price(1),
)
for n in (11, 12):
    seen(n, "10:30", 100, 599, prime=False)

# ===== 买家邮编 =====
seen(12, "11:00", 300, zip="60601", team=1)
check(
    "买家邮编的报价，只有本团队看得到，写入者也看得到",
    [
        one(c, t, "select count(*) from catalog.offers where zip='60601'")
        for c, t in ((web, 1), (web, 2), (put, None))
    ]
    == [1, 0, 1],
)
check(
    "公开视图也一样；默认邮编那一份里没有它",
    one(web, 2, "select count(*) from catalog.pub_offers where zip='60601'") == 0
    and one(web, 1, "select count(*) from catalog.pub_home_offers where product_id=12") == 1,
)
OF = "insert into catalog.offers(product_id,zip,for_team) values (%s,%s,%s)"
fails(
    "买家邮编忘了填团队，存不进去", put, None, OF, (12, "60602", None), want="要写明是哪个团队要的"
)
fails("邮编写错，存不进去", put, None, OF, (12, "9000", 1), want="不像 US 的邮编")
fails(
    "同一个商品同一个邮编两行报价，被拒",
    put,
    None,
    OF,
    (11, "10001", None),
    want="offers_product_id_zip_for_team_key",
)
fails("指着没有的商品（报价），被拒", put, None, OF, (99999999, "10001", None), want="没有这个商品")
fails(
    "报价换成别的邮编，被拒",
    put,
    None,
    "update catalog.offers set zip='60602', tried_at=now() where zip='60601'",
    want="不能改",
)

# ===== 旧的盖不掉新的：资料、长资料、评分 =====
PRD = "update catalog.products set title=%s, seen_at=%s, parser_ver=%s where id=11"
check(
    "晚到的旧资料，盖不掉新的标题；同一次的，解析版本更高才盖得上",
    [
        one(put, None, PRD, x)
        for x in (
            ("新", "2026-12-01 10:00+00", 100),
            ("旧", "2026-12-01 09:00+00", 100),
            ("同", "2026-12-01 10:00+00", 100),
            ("改对了", "2026-12-01 10:00+00", 101),
        )
    ]
    == [1, 0, 0, 1]
    and one(web, 1, "select title from catalog.products where id=11") == "改对了",
)
DT = "insert into catalog.product_details as d(product_id,bullets,seen_at,parser_ver) values (%s,%s,%s,100)"
one(put, None, DT, (5, ["新"], "2026-12-01 10:00+00"))
fails(
    "一个商品两份长资料，被拒",
    put,
    None,
    DT,
    (5, ["x"], "2026-12-01 11:00+00"),
    want="product_details_pkey",
)
fails(
    "指着没有的商品（长资料），被拒",
    put,
    None,
    DT,
    (99999999, [], "2026-12-01 11:00+00"),
    want="violates foreign key",
)
check(
    "长资料也一样，旧的盖不掉新的",
    one(
        put,
        None,
        "update catalog.product_details set bullets='{旧}', seen_at='2026-12-01 09:00+00' where product_id=5",
    )
    == 0,
)
SG = "insert into catalog.product_signals(product_id,rating,reviews,seen_at,parser_ver) values (%s,%s,10,'2026-12-01 10:00+00',100)"
fails("评分写 6 分，被拒", put, None, SG, (5, 6), want="check")
check(
    "评分和排名写入者能写，网页能看",
    one(put, None, SG, (5, 4.5)) == 1
    and one(web, 2, "select reviews from catalog.product_signals where product_id=5") == 10,
)
check(
    "评分也一样，旧的盖不掉新的",
    one(
        put,
        None,
        "update catalog.product_signals set reviews=1, seen_at='2026-12-01 09:00+00' where product_id=5",
    )
    == 0,
)

# ===== 历史 =====
AT_HOME = off(11, "id")
OB = f"insert into catalog.offer_obs(offer_id,seen_at,parser_ver,price_cents,outcome) values ({AT_HOME},date_trunc('hour',now()),%s,%s,'ok')"
one(put, None, OB, (100, 1000))
fails("同一份采集结果记两次，被拒", put, None, OB, (100, 1000), want="_pkey")
UPD = f"update catalog.offer_obs set price_cents=%s, parser_ver=%s where offer_id={AT_HOME}"
check(
    "历史只有一种改法：同一次采集，解析版本更高",
    [one(put, None, UPD, x) for x in ((1, 100), (1, 99), (1100, 101))] == [0, 0, 1]
    and one(
        put,
        None,
        f"update catalog.offer_obs set seen_at=seen_at+interval '1 s', parser_ver=200 where offer_id={AT_HOME}",
    )
    == 0,
)
fails("历史谁都删不了", put, None, "delete from catalog.offer_obs", want="permission denied")
fails(
    "采集记录里不写哪一批，别的团队查不到名单",
    web,
    2,
    "select batch_id from catalog.offer_obs",
    want="does not exist",
)

# 按买家邮编采的那几次，和报价一样只有本团队看得到
MINE = "insert into catalog.offer_obs(offer_id,seen_at,parser_ver,price_cents,seller_id,outcome,for_team) select id,date_trunc('hour',now()),100,4321,'S','ok',%s from catalog.offers where zip='60601'"
one(put, None, MINE, (None,))
SAW = "select count(*) from catalog.offer_obs where price_cents=4321"
with Tx(web, all_=True) as k:
    every = k.execute(SAW).fetchone()[0]
check(
    "按买家邮编采的历史，只有要它的团队看得到；是哪个团队的由数据库照报价抄，写入者填空、填错都不算",
    [one(web, t, SAW) for t in (1, 2)] == [1, 0]
    and (every, one(put, None, SAW)) == (1, 1)
    and one(web, 1, "select for_team from catalog.offer_obs where price_cents=4321") == 1,
    [one(web, t, SAW) for t in (1, 2)],
)
check(
    "默认邮编的历史，哪个团队都看得到，不写团队",
    [one(web, t, f"select count(*) from catalog.offer_obs where offer_id={AT_HOME} and for_team is null") for t in (1, 2)] == [1, 1],
)  # fmt: skip
check(
    "重放的时候，也不能把别的团队的那一行改成大家共用",
    one(put, None, "update catalog.offer_obs set for_team=null, parser_ver=200 where price_cents=4321") == 0,
)  # fmt: skip
fails(
    "历史指着没有的报价，被拒",
    put,
    None,
    OB.replace(f"({AT_HOME},", "(99999999,"),
    (100, 1000),
    want="没有这条报价",
)

# ===== 搜索 =====
b1 = one(
    web,
    1,
    "insert into collect.batches(team_id,kind,purpose,lane,state,n_total,site,scope) values (1,'keyword','keyword',1,'running',1,'US','10001') returning id",
)
SQ = "insert into catalog.searches(team_id,batch_id,kind,site,query) values (%s,%s,%s,'US','{\"q\":\"lamp\"}') returning id"
s1 = one(web, 1, SQ, (1, b1, "keyword"))
fails("搜索挂到别人的批次，被拒", web, 2, SQ, (2, b1, "keyword"), want="violates foreign key")
fails("搜索的种类没登记，被拒", web, 1, SQ, (1, b1, "zzz"), want="violates foreign key")
fails(
    "网页不能说搜完了", web, 1, "update catalog.searches set state='done'", want="permission denied"
)
fails("没搜成不写原因，被拒", put, None, "update catalog.searches set state='failed'", want="check")
F = "insert into catalog.found(team_id,search_id,product_id,page_no,rank) values (%s,%s,%s,1,1)"
check("搜到的商品由写入者写", one(put, None, F, (1, s1, 5)) == 1)
fails("搜到的商品网页写不了", web, 1, F, (1, s1, 6), want="permission denied")
fails("搜到的记到别的团队头上，被拒", put, None, F, (2, s1, 6), want="violates foreign key")
fails("采集接口碰不到商品", col, None, "select * from catalog.products", want="permission denied")
fails(
    "后台也不能直接改报价",
    worker,
    1,
    "update catalog.offers set price_cents=1",
    want="permission denied",
)

with Tx(web, all_=True) as k:
    check(
        "看全部看得到各团队的买家邮编报价",
        k.execute("select count(*) from catalog.offers where zip='60601'").fetchone()[0] == 1,
    )
boss.execute("insert into catalog.rank_roots(site,name) values ('US','厨房')")
ROOT = "insert into catalog.rank_roots(site,name) values ('US',repeat('x',%s))"
check("大类的名字，200 个字以内的存得进去", one(put, None, ROOT, (200,)) == 1)
fails("更长的是混进了网页，不收", put, None, ROOT, (201,), want="rank_roots_name_check")

bad_values(
    """catalog.sites.site=us;catalog.sites.currency=usd;catalog.sites.source=;catalog.offers.stock_state=zzz;catalog.offers.channel=zzz;catalog.offers.outcome=zzz;
    catalog.offer_obs.outcome=zzz;catalog.searches.state=zzz;catalog.rank_roots.name=;catalog.searches.skipped=-1;catalog.product_signals.rating=-1"""
)
isolated("catalog")
WRITES = "products product_details offers product_signals offer_obs"
rights(
    "catalog",
    """products(site,code) team insert
       searches team insert
       sites apply select
       searches apply select
       searches(state,reason,found,skipped,pages_done,truncated,done_at) apply update
       found apply select insert
       rank_roots apply select insert
    """
    + "\n".join(f"{t} apply select insert update" for t in WRITES.split()),
)
done()
