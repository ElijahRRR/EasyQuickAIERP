"""照 docs/plan/schema.sql 建一个空库，逐条试规则拦不拦得住。由 tests/test_schema.py 调用。

用的是程序账号，不是管理员：用管理员试，隔离没生效也看不出来。全部是虚构数据。
每条打印“过”或“没过”，有一条没过就以 1 退出。
"""

import os
import sys
import threading
import time
import uuid

import psycopg
from psycopg.types.json import Jsonb

ok = bad = 0
USERS = {
    x: os.environ[f"EQE_SCHEMA_{x.upper()}"]
    for x in ("owner", "web", "worker", "collector", "admin")
}


def conn(user):
    return psycopg.connect(USERS[user], autocommit=True)


NAME = {x: psycopg.conninfo.conninfo_to_dict(u)["user"] for x, u in USERS.items()}


def check(name, good, extra=""):
    global ok, bad
    ok += good
    bad += not good
    print(("过  " if good else "没过 ") + name + (f"  {extra}" if extra and not good else ""))


class Tx:
    def __init__(s, c, team=None, all_=False, token=None):
        s.c, s.team, s.all_, s.token = c, team, all_, token

    def __enter__(s):
        s.t = s.c.transaction()
        s.t.__enter__()
        if s.all_:
            s.c.execute("select set_config('role','eqe_g_all',true)")
        if s.team:
            s.c.execute("select set_config('app.team_id',%s,true)", (str(s.team),))
        if s.token:
            s.c.execute("select set_config('app.send_token',%s,true)", (s.token,))
        return s.c

    def __exit__(s, *a):
        return s.t.__exit__(*a)


def fails(name, c, team, sql, args=(), want="", token=None):
    try:
        with Tx(c, team, token=token) as k:
            k.execute(sql, args)
        check(name, False, "居然成功了")
    except psycopg.Error as e:
        check(name, want in str(e), str(e).splitlines()[0])


def one(c, team, sql, args=(), token=None):
    with Tx(c, team, token=token) as k:
        r = k.execute(sql, args)
        return r.fetchone()[0] if r.description else r.rowcount


owner, web, worker, col = conn("owner"), conn("web"), conn("worker"), conn("collector")
boss = conn("admin")


def pretend(sql, args=()):  # 代替真等时间：关掉触发器改时间，只有管理员做得到
    boss.execute("set session_replication_role=replica")
    boss.execute(sql, args)
    boss.execute("reset session_replication_role")


def together(*jobs):  # 几段一起跑，返回各自的报错（没报错是空）
    out = [None] * len(jobs)

    def go(i, f):
        try:
            f()
        except psycopg.Error as e:
            out[i] = str(e).splitlines()[0]

    th = [threading.Thread(target=go, args=(i, f)) for i, f in enumerate(jobs)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


boss.execute("truncate app.teams restart identity cascade")
owner.execute("insert into app.teams(name) values ('甲'),('乙')")
boss.execute("""truncate app.shops, app.submission_events, app.destroy_days, app.collect_log, shared.offer_obs, shared.offer_touched, shared.collect_rejects, shared.products, shared.product_offers, app.submissions, app.runs, shared.submit_gate restart identity cascade;
 insert into shared.submit_gate default values; insert into shared.default_zips values ('90001'),('10001') on conflict do nothing;
 insert into app.shops(team_id,platform,name,external_id,status) values (1,'walmart','甲店','W1','active'),(2,'walmart','乙店','W2','active'),(1,'walmart','甲二店','W3','active');
 insert into shared.products(asin,title) select 'B0'||lpad(g::text,8,'0'),'demo lamp '||g from generate_series(1,20) g;
 insert into shared.product_offers(product_id,zip) select id,'90001' from shared.products;
 insert into app.team_products(team_id,product_id) select 1,id from shared.products where id<=12; insert into app.team_products(team_id,product_id) select 2,id from shared.products where id>=9;
""")
print("—— 团队隔离")
check(
    "写明团队只看到本团队",
    one(web, 1, "select count(*) from app.team_products where team_id=1") == 12,
)
check("漏写团队条件，也只看到本团队", one(web, 1, "select count(*) from app.team_products") == 12)
check("没说是哪个团队，一行都看不到", one(web, None, "select count(*) from app.team_products") == 0)
check(
    "改别的团队的行，改到 0 行",
    one(web, 1, "update app.team_products set stock=1 where team_id=2") == 0,
)
fails(
    "往别的团队里加行，被拒",
    web,
    1,
    "insert into app.team_products(team_id,own_key) values (2,'x')",
    want="row-level security",
)
with Tx(web, all_=True) as k:
    check(
        "看全部能看到两个团队",
        k.execute("select count(distinct team_id) from app.team_products").fetchone()[0] == 2,
    )
try:
    with Tx(web, all_=True) as k:
        k.execute("update app.team_products set stock=1")
    check("看全部时写不了", False)
except psycopg.Error as e:
    check("看全部时写不了", "permission denied" in str(e), str(e))
check(
    "搜标题只出本团队的，一个不漏",
    one(web, 1, "select count(*) from app.search_titles('lamp')") == 12
    and one(web, 2, "select count(*) from app.search_titles('lamp')") == 12,
)
one(col, None, "update shared.products set title='wooden stool' where id=10")
check(
    "标题改了，搜索马上跟上",
    one(web, 1, "select count(*) from app.search_titles('lamp')") == 11
    and one(web, 2, "select count(*) from app.search_titles('stools')") == 1,
)
one(web, 1, "delete from app.team_products where product_id in (1,2)")
check(
    "本团队拿掉两个，只影响本团队",
    one(web, 1, "select count(*) from app.search_titles('lamp')") == 9
    and one(web, 2, "select count(*) from app.search_titles('lamp')") == 11,
)
check(
    "团队加进来的商品，自动记一笔等着抄价格",
    one(worker, 1, "select count(distinct product_id) from shared.offer_touched") == 20,
)
one(worker, 1, "delete from shared.offer_touched")
UP = """insert into shared.product_offers as o (product_id,zip,price_cents,ship_cents,seen_at,known_cost_cents,up_cents) values (11,'90001',%s,0,%s,%s,0)
 on conflict (product_id,zip,for_team) do update set price_cents=excluded.price_cents, ship_cents=excluded.ship_cents, seen_at=excluded.seen_at, up_cents=excluded.known_cost_cents-coalesce(o.known_cost_cents,excluded.known_cost_cents), known_cost_cents=excluded.known_cost_cents"""


def got(c, at):
    return one(col, None, UP, (c, f"2026-12-01 {at}+00", c))


def now11():
    with Tx(col) as k:
        return k.execute(
            "select price_cents, up_cents from shared.product_offers where product_id=11"
        ).fetchone()


got(1000, "08:00")
got(1200, "09:00")
check("采到新价，记下涨了多少", now11() == (1200, 200), now11())
check(
    "同一份结果再交一次，涨价标记还在", got(1200, "09:00") == 0 and now11() == (1200, 200), now11()
)
check("更早采的晚到，盖不掉新价", got(900, "08:40") == 0 and now11() == (1200, 200), now11())
check(
    "这次没采到，照样能记",
    one(
        col,
        None,
        "update shared.product_offers set tried_at=now(), outcome='failed', reason='拦截页' where product_id=11",
    )
    == 1,
)
check(
    "价变了才记一笔，重复的、作废的、没采到的都不记",
    one(worker, 1, "select count(*) from shared.offer_touched where product_id=11") == 2,
    one(worker, 1, "select count(*) from shared.offer_touched where product_id=11"),
)
with Tx(worker, 1) as k:
    check(
        "几个后台一起领，不会领重",
        len(
            k.execute(
                "select id from shared.offer_touched order by id limit 1 for update skip locked"
            ).fetchall()
        )
        == 1,
    )
fails(
    "网页直接读搜索表，被拒",
    web,
    1,
    "select * from shared.product_search",
    want="permission denied",
)
for t in ("orders", "shops", "listings", "team_products"):
    fails(f"采集账号读 {t}，被拒", col, None, f"select * from app.{t}", want="permission denied")
fails(
    "网页改共用商品资料，被拒",
    web,
    1,
    "update shared.products set title='x'",
    want="permission denied",
)
check(
    "网页能补一个新 ASIN 的编号",
    one(
        web,
        1,
        "insert into shared.products(source,site,asin) values ('amazon','US','B0NEW00001') returning id",
    )
    > 0,
)
fails(
    "小写的 ASIN 存不进去",
    web,
    1,
    "insert into shared.products(source,site,asin) values ('amazon','US','b0new00002')",
    want="check",
)
with Tx(boss) as k:
    n = k.execute(
        """select count(*) from pg_policies where schemaname='app' and not (policyname='collector') and qual ~* ' or '"""
    ).fetchone()[0]
    m = k.execute(
        """select count(*) from pg_class c join pg_namespace n on n.oid=relnamespace where nspname='app' and relkind in ('r','p') and not relrowsecurity"""
    ).fetchone()[0]
    d = k.execute(
        """select count(*) from (select tablename, r from pg_policies, unnest(roles) r where schemaname='app' group by 1,2 having count(*)>1) x"""
    ).fetchone()[0]
    o = k.execute(
        """select count(*) from pg_class c join pg_namespace n on n.oid=relnamespace where nspname in ('app','shared') and relkind in ('r','p') and (pg_get_userbyid(relowner) = any(%(all)s) or pg_has_role(%(web)s,relowner,'member') or pg_has_role(%(worker)s,relowner,'member') or pg_has_role(%(collector)s,relowner,'member'))""",
        {**NAME, "all": [NAME[x] for x in ("web", "worker", "collector")]},
    ).fetchone()[0]
    v = k.execute(
        """select string_agg(oid::regprocedure::text,', ') from pg_proc where pronamespace in ('app'::regnamespace,'shared'::regnamespace) and has_function_privilege('eqe_g_audit',oid,'execute') and proname<>'current_team'"""
    ).fetchone()[0]
check(
    "团队区每张表都有隔离，规则里没有“或者”，每个账号每张表一条", (n, m, d) == (0, 0, 0), (n, m, d)
)
check("网页、后台、采集都不是建表账号，也没有谁都能调的函数", o == 0 and v is None, (o, v))
fails(
    "借触发器函数改搜索词，被拒",
    web,
    1,
    "create temp table t0(id bigint, brand text, title text); create trigger x after insert on t0 for each row execute function shared.words_follow()",
    want="permission denied",
)
fails(
    "站点写成小写，存不进去",
    web,
    1,
    "insert into shared.products(source,site,asin) values ('amazon','us','B0NEW00003')",
    want="check",
)
print("—— 建表账号、看全部、采集批次")
OF = "update shared.product_offers set {} where product_id={}"
at = lambda m: f"'2026-12-01 10:{m:02d}+00'"


def off(p, c="outcome"):
    return one(
        col, None, f"select {c} from shared.product_offers where product_id={p} and zip='90001'"
    )


def ok_(p, m, price):
    return one(
        col,
        None,
        OF.format(
            f"price_cents={price}, ship_cents=0, stock=5, seen_at={at(m)}, tried_at={at(m)}, outcome='ok', reason=null",
            p,
        ),
    )


def miss_(p, m, how):
    return one(col, None, OF.format(f"tried_at={at(m)}, outcome='{how}'", p))


ok_(13, 0, 1200)
miss_(13, 5, "gone")
one(worker, 1, "delete from shared.offer_touched")
miss_(13, 10, "failed")
check(
    "亚马逊上没有了，下一次被拦，“没有了”还在，也不通知列表",
    off(13, "gone_at is not null")
    and one(worker, 1, "select count(*) from shared.offer_touched") == 0,
)
ok_(13, 15, 1200)
check(
    "真的又采到，“没有了”才清掉，并记一笔",
    off(13, "gone_at is null") and one(worker, 1, "select count(*) from shared.offer_touched") == 1,
)
ok_(14, 5, 1200)
check("晚到的旧“没有了”，盖不掉更新的“采到了”", miss_(14, 0, "gone") == 0 and off(14) == "ok")
miss_(14, 30, "gone")
check("晚到的旧“采到了”，盖不掉更新的“没有了”", ok_(14, 25, 1300) == 0 and off(14) == "gone")
FIX_ = "update shared.product_offers set ship_cents=%s where product_id=11 and zip='90001'"
check(
    "建表账号搬旧数据，盖不掉更新的报价",
    owner.execute(FIX_, (599,)).rowcount == 0
    and owner.execute(
        "update shared.product_offers set seen_at=seen_at-interval '20 hours', tried_at=tried_at-interval '20 hours', stock=50 where product_id=11 and zip='90001'"
    ).rowcount
    == 0,
)
with owner.transaction():
    owner.execute("set local app.fix_offers='on'")
    fixed_ = owner.execute(FIX_, (599,)).rowcount
    owner.execute(FIX_, (0,))
check("建表账号写明了是修数据，才改得到行", fixed_ == 1)
with col.transaction():
    col.execute("set local app.fix_offers='on'")
    slip_ = col.execute(FIX_, (599,)).rowcount
check("采集账号写了那一句也没用，旧的照样盖不掉新的", slip_ == 0)
one(web, 1, "insert into shared.product_offers(product_id,zip,for_team) values (12,'60601',1)")
check(
    "买家邮编的报价，只有本团队看得到，采集也看得到",
    [
        one(web, 1, "select count(*) from shared.product_offers where zip='60601'"),
        one(web, 2, "select count(*) from shared.product_offers where zip='60601'"),
        one(col, None, "select count(*) from shared.product_offers where zip='60601'"),
    ]
    == [1, 0, 1],
)
fails(
    "买家邮编忘了填团队，存不进去",
    web,
    1,
    "insert into shared.product_offers(product_id,zip) values (12,'60602')",
    want="foreign key",
)
fails(
    "替别的团队要买家邮编的报价，被拒",
    web,
    1,
    "insert into shared.product_offers(product_id,zip,for_team) values (12,'60603',2)",
    want="row-level security",
)
one(worker, 1, "delete from shared.offer_touched")
one(col, None, "update shared.product_offers set price_cents=1, seen_at=now() where zip='60601'")
check(
    "买家邮编的价变了，不碰商品库列表",
    one(worker, 1, "select count(*) from shared.offer_touched") == 0,
)
cp = lambda: one(worker, 1, "select app.copy_offers(array[11]::bigint[],'90001')")


def row11():
    with Tx(web, 1) as k:
        return k.execute(
            "select cost_cents, up_cents from app.team_products where product_id=11"
        ).fetchone()


def price11(c, m):
    return one(
        col,
        None,
        UP.replace("known_cost_cents,up_cents)", "known_cost_cents,up_cents,tried_at)").replace(
            "%s,0)", "%s,0,now())"
        ),
        (c, f"2026-12-01 11:{m:02d}+00", c),
    )


price11(1200, 0)
cp()
price11(1500, 5)
cp()
a1 = row11()
one(worker, 1, "delete from shared.offer_touched")
price11(1500, 10)
t1_ = one(worker, 1, "select count(*) from shared.offer_touched where product_id=11")
cp()
check(
    "涨过一次，下一次没再涨，列表里的“涨了多少”会回到 0",
    a1 == (1500, 300) and t1_ == 1 and row11() == (1500, 0),
    (a1, t1_, row11()),
)
one(worker, 1, "delete from shared.offer_touched")
one(col, None, "update shared.products set review_hash='h1' where id=11")
t2_ = one(worker, 1, "select count(*) from shared.offer_touched where product_id=11")
one(col, None, "update shared.products set review_hash='h1' where id=11")
check(
    "卖点或描述变了，数据库自己记一笔，后台才知道要重审；没变不记",
    t2_ == 1
    and one(worker, 1, "select count(*) from shared.offer_touched where product_id=11") == 1,
    t2_,
)
cp()


def slow():
    with Tx(conn("web"), 1) as k:
        k.execute("update app.team_products set state_at=now() where product_id in (8,9,10,12)")
        time.sleep(0.5)


def copy1():
    time.sleep(0.1)
    one(conn("worker"), 1, "select app.copy_offers(array[8,9,10,11,12]::bigint[],'90001')")


def newp():
    time.sleep(0.25)
    price11(1700, 20)
    one(conn("worker"), 1, "select app.copy_offers(array[11]::bigint[],'90001')")


boss.execute("cluster app.team_products using team_products_pkey")
boss.execute("analyze app.team_products")
price11(1600, 15)
one(
    col,
    None,
    "update shared.product_offers set price_cents=777, ship_cents=0, seen_at=now(), tried_at=now(), outcome='ok' where product_id=9 and for_team is null",
)
e = together(slow, copy1, newp)
check(
    "几个后台同时抄，慢的不会用旧价盖掉新价",
    e == [None] * 3 and row11() == (1700, 100),
    (e, row11()),
)
fails(
    "网页自己抄价格，被拒",
    web,
    1,
    "select app.copy_offers(array[11]::bigint[],'90001')",
    want="permission denied",
)
check(
    "建表账号补数据，改得到行",
    owner.execute("update app.team_products set state_reason='补' where team_id=2").rowcount == 12,
)
one(
    web,
    1,
    "insert into app.collect_batches(team_id,kind,lane,state,n_total) values (1,'upload',1,'running',2)",
)
one(
    web,
    1,
    "insert into app.collect_queue(team_id,batch_id,offer_id,need_after) values (1,1,99999999,now())",
)
try:
    owner.execute(
        "alter table app.collect_queue add constraint tmp_fk foreign key (offer_id) references shared.product_offers"
    )
    check("补外键时，坏数据报得出来", False)
    owner.execute("alter table app.collect_queue drop constraint tmp_fk")
except psycopg.Error as e:
    check("补外键时，坏数据报得出来", "is not present" in str(e) or "violates" in str(e), str(e))
with Tx(web, all_=True) as k:
    check(
        "看全部时也能搜标题",
        k.execute("select count(*) from app.search_titles_all('lamp')").fetchone()[0] == 17,
    )
fails(
    "一个团队的身份，搜不了全部团队的",
    web,
    1,
    "select app.search_titles_all('lamp')",
    want="permission denied",
)
boss.execute(
    "insert into shared.products(asin,title) select 'C0'||lpad(g::text,8,'0'),'zebra rug '||g from generate_series(1,12000) g; insert into app.team_products(team_id,product_id,added_at) select 1,id,now()+id*interval '1 ms' from shared.products where title like 'zebra%'"
)
new50 = one(
    web,
    1,
    "select array_agg(product_id) from (select product_id from app.team_products order by added_at desc,id desc limit 50) x",
)
check(
    "很常见的词，搜出来第一页是最新的 50 个",
    one(
        web,
        1,
        "select array_agg(product_id) from (select product_id from app.team_products where product_id in (select app.search_titles('zebra')) order by added_at desc,id desc limit 50) x",
    )
    == new50,
)
check(
    "沿排序看一段再挑，答案一样",
    one(
        web,
        1,
        "select array_agg(product_id) from (select product_id from (select * from app.team_products order by added_at desc,id desc limit 3000) t where product_id in (select app.titles_hit(array(select product_id from app.team_products order by added_at desc,id desc limit 3000),'zebra')) order by added_at desc,id desc limit 50) x",
    )
    == new50,
)


def load(c, team, order):
    def f():
        for i in range(0, 4000, 500):
            with Tx(c, team) as k:
                k.execute(
                    f"insert into app.team_products(team_id,product_id) select {team},id from (select id from shared.products where title like 'zebra%%' order by id limit 500 offset {i}) x order by {order} on conflict do nothing"
                )

    return f


one(web, 1, "delete from app.team_products where product_id in (select app.search_titles('zebra'))")
bad3 = [
    x
    for _ in range(3)
    for x in together(
        load(conn("web"), 1, "id"),
        load(conn("web"), 2, "id desc"),
        lambda: one(
            conn("collector"),
            None,
            "update shared.products set title=title||'!' where title like 'zebra%%'",
        ),
    )
    + [
        one(
            web,
            t,
            "delete from app.team_products where product_id in (select app.search_titles('zebra'))",
        )
        and None
        for t in (1, 2)
    ]
    if x
]
check("两个团队同时加同一批，采集同时改标题，不会互相等死", bad3 == [], bad3)
one(
    web,
    1,
    "insert into app.team_products(team_id,product_id) select 1,id from shared.products where title like 'zebra%%' order by id limit 30",
)


def mark(t):
    return lambda: one(
        conn("web"),
        t,
        f"insert into app.team_products(team_id,product_id) select {t},id from shared.products where title like 'zebra%%' and id%%50={t} order by id",
    )


def same(t):
    return lambda: one(
        conn("web"),
        t,
        "insert into app.team_products(team_id,product_id) select app.current_team(),id from shared.products where title like 'zebra%%' and id%%7=0 order by id on conflict do nothing",
    )


together(same(1), same(2))
check(
    "同时加同一批，两个团队的标记都在",
    boss.execute(
        "select count(*) from shared.product_search s join shared.products p on p.id=s.product_id where p.title like 'zebra%' and p.id%7=0 and not s.team_ids @> array[1,2]"
    ).fetchone()[0]
    == 0,
)
fails(
    "加进来的商品，不能改成另一个",
    web,
    1,
    "update app.team_products set product_id=5 where product_id=3",
    want="不能改",
)
fails(
    "采集记录里不写哪一批，别的团队查不到名单",
    web,
    2,
    "select batch_id from shared.offer_obs",
    want="does not exist",
)
fails(
    "坏数据的原文，团队看不到",
    web,
    2,
    "select * from shared.collect_rejects",
    want="permission denied",
)
one(
    col,
    None,
    "insert into app.collect_log(team_id,batch_id,offer_id,outcome,reason) values (1,1,11,'failed','拦截页')",
)
check(
    "刚采过、直接用的，后台排队时能记进名单",
    one(
        worker,
        1,
        "insert into app.collect_log(team_id,batch_id,offer_id,outcome,seen_at) values (1,1,12,'reused',now())",
    )
    == 1,
)
fails(
    "后台往别的团队的名单里记，被拒",
    worker,
    1,
    "insert into app.collect_log(team_id,batch_id,offer_id,outcome) values (2,1,12,'reused')",
    want="row-level security",
)
one(
    web,
    1,
    "insert into app.collect_searches(team_id,batch_id,kind,query) values (1,1,'keyword','{\"q\":\"lamp\"}')",
)
check(
    "关键词能排，采集能领",
    one(
        col,
        None,
        "update app.collect_searches set state='running', lease=1, worker='m1' where state='waiting'",
    )
    == 1,
)
check(
    "点批次号，看得到每个没采到的原因；别的团队看不到",
    one(web, 1, "select reason from app.collect_log where batch_id=1 and outcome='failed'")
    == "拦截页"
    and one(web, 2, "select count(*) from app.collect_log where batch_id=1") == 0,
)
fails(
    "采集账号把批次改到别的团队，被拒",
    col,
    None,
    "update app.collect_batches set team_id=2 where id=1",
    want="permission denied",
)
one(web, 1, "update app.collect_batches set state='cancelled' where id=1")
fails(
    "已经取消的一批，采集不能改成做完",
    col,
    None,
    "update app.collect_batches set state='done' where id=1",
    want="已经结束",
)
boss.execute(
    "create temp table z as select id from shared.products where title like 'zebra%'; delete from app.team_products where product_id in (select id from z); delete from shared.product_search where product_id in (select id from z); delete from shared.products where id in (select id from z)"
)
print("—— SKU 登记簿")
L = "insert into app.listings(team_id,shop_id,sku,minted,product_id,source_by) values (%s,%s,%s,%s,%s,%s) returning id"
l1 = one(web, 1, L, (1, 1, "ABCDEFGH2345", True, 1, "mint"))
fails(
    "同一家店同一货源，发第二个活码被拒",
    web,
    1,
    L,
    (1, 1, "ABCDEFGH2346", True, 1, "mint"),
    want="listings_one_live",
)
fails(
    "同一个码用在另一家店，被拒",
    web,
    1,
    L,
    (1, 3, "ABCDEFGH2345", True, 2, "mint"),
    want="listings_minted",
)
l2 = one(web, 1, L, (1, 1, "B000000003", False, 3, "legacy"))
check(
    "拉商品先建的行，同步时能改成系统发的码",
    one(web, 1, "update app.listings set source_by='legacy', minted=false where id=%s", (l2,)) == 1,
)
l3 = one(
    web, 1, "insert into app.listings(team_id,shop_id,sku) values (1,1,'ABCDEFGH2377') returning id"
)
check(
    "不知道货源的行，登记簿同步能补上货源和码",
    one(
        web,
        1,
        "update app.listings set minted=true, product_id=4, source_by='legacy' where id=%s",
        (l3,),
    )
    == 1,
)
one(
    web,
    1,
    "update app.listings set dead_at=now(), dead_reason='delete_verified' where id=%s",
    (l1,),
)
fails(
    "作废的码复活，被拒",
    web,
    1,
    "update app.listings set dead_at=null, dead_reason=null where id=%s",
    (l1,),
    want="不能复活",
)
check("旧码作废以后，能发新码", one(web, 1, L, (1, 1, "ABCDEFGH2347", True, 1, "mint")) > 0)
fails(
    "登记的行删不掉",
    web,
    1,
    "delete from app.listings where id=%s",
    (l1,),
    want="permission denied",
)
fails(
    "改 SKU 名字，被拒",
    web,
    1,
    "update app.listings set sku='X' where id=%s",
    (l2,),
    want="不能改名",
)
own = "insert into app.listings(team_id,shop_id,sku,minted,own_key,source_by) values (1,1,%s,true,'00012345678905','mint')"
one(web, 1, own, ("BABCDEFGH234",))
fails(
    "跟卖和自建的货，同一家店也只有一个活码",
    web,
    1,
    own,
    ("BABCDEFGH235",),
    want="listings_one_live_own",
)
fails(
    "自己发的码说不出货源，被拒",
    web,
    1,
    "insert into app.listings(team_id,shop_id,sku,minted,source_by) values (1,1,'CABCDEFGH234',true,'mint')",
    want="check",
)
fails(
    "12 位纯数字不算系统发的码",
    web,
    1,
    "insert into app.listings(team_id,shop_id,sku,minted,product_id,source_by) values (1,1,'234567892345',true,15,'mint')",
    want="check",
)
o1 = one(web, 1, L, (1, 1, "DABCDEFGH234", True, 16, "mint"))
one(web, 1, "update app.listings set replaced_at=now() where id=%s", (o1,))
H = "insert into app.listings(team_id,shop_id,sku,minted,product_id,source_by,replaces_id) values (1,1,%s,true,16,'mint',%s)"
check("先标旧码再发新码，改码走得通", one(web, 1, H, ("DABCDEFGH235", o1)) == 1)
fails(
    "同一个旧码，不能有两个接替的",
    web,
    1,
    "insert into app.listings(team_id,shop_id,sku,minted,product_id,source_by,replaces_id) values (1,1,'DABCDEFGH236',true,17,'mint',%s)",
    (o1,),
    want="listings_one_heir",
)
s4 = one(
    web,
    1,
    "insert into app.shops(team_id,platform,name,external_id,status) values (1,'walmart','甲三店','W4','closed') returning id",
)
fails(
    "解绑过的店重新登记成新的一行，被拒（要接回原来那一行）",
    web,
    1,
    "insert into app.shops(team_id,platform,name,external_id,status) values (1,'walmart','甲三店','W4','active')",
    want="shops_once_per_team",
)
check(
    "先存草稿，再把旧行改回来，走得通",
    one(
        web,
        1,
        "insert into app.shops(team_id,platform,name,external_id) values (1,'walmart','草稿','W4')",
    )
    == 1
    and one(web, 1, "update app.shops set status='active' where id=%s", (s4,)) == 1,
)
m1 = one(web, 1, L, (1, s4, "MABCDEFGH234", True, 18, "legacy"))
s5 = one(
    web,
    2,
    "insert into app.shops(team_id,platform,name,external_id) values (2,'walmart','换过来的店','W4') returning id",
)
fails(
    "店没换走，别的团队用不了它的码",
    web,
    2,
    L,
    (2, s5, "MABCDEFGH234", True, 18, "legacy"),
    want="listings_minted",
)
one(web, 1, "update app.listings set moved_at=now() where shop_id=%s", (s4,))
check(
    "店换到别的团队，码能跟着店走", one(web, 2, L, (2, s5, "MABCDEFGH234", True, 18, "legacy")) > 0
)
fails(
    "换走的登记，不能在这边接着用",
    web,
    1,
    "update app.listings set moved_at=null where id=%s",
    (m1,),
    want="换走的店",
)
one(
    web,
    1,
    "insert into app.variant_groups(shop_id,family_key,team_id,group_code) values (1,'B0PARENT01',1,'GABCDEFGH234')",
)
fails(
    "同一族商品，不能有第二个组号",
    web,
    1,
    "insert into app.variant_groups(shop_id,family_key,team_id,group_code) values (1,'B0PARENT01',1,'GABCDEFGH235')",
    want="variant_groups_pkey",
)
r = []


def mint(c, i):
    try:
        r.append(one(c, 1, L, (1, 1, f"ABCDEFGH24{i}5", True, 7, "mint")))
    except psycopg.Error as e:
        r.append(str(e)[:40])


th = [threading.Thread(target=mint, args=(conn("web"), i)) for i in range(2, 8)]
[t.start() for t in th]
[t.join() for t in th]
check("六个人同时点上架，只发出一个码", sum(isinstance(x, int) for x in r) == 1, r)
print("—— 往平台提交")


def switch(shop, act, cap=None, epoch=1):
    one(
        web,
        1,
        "insert into app.submit_switches(team_id,shop_id,action,is_on,cleared_epoch,daily_cap,handed_over_at) values (1,%s,%s,true,%s,%s,now()) on conflict (shop_id,action) do update set cleared_epoch=excluded.cleared_epoch",
        (shop, act, epoch, cap),
    )


fails(
    "没确认旧系统已停，开关打不开",
    web,
    1,
    "insert into app.submit_switches(team_id,shop_id,action,is_on) values (1,1,'price',true)",
    want="check",
)
fails(
    "没填每天上限，删除开不了",
    web,
    1,
    "insert into app.submit_switches(team_id,shop_id,action,is_on,handed_over_at) values (1,1,'delete',true,now())",
    want="check",
)
switch(1, "price")
switch(1, "list")
switch(1, "delete", cap=5)


def batch(act="price", n=2, epoch=1, h=None, good=None, hold=True, ch="feed"):
    with Tx(worker, 1) as k:
        s = k.execute(
            "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,good_until,fact) values (1,1,%s,%s,%s,%s,%s,%s,'f',%s,'装好了') returning id",
            (act, ch, act, epoch, n, h or uuid.uuid4().bytes, good),
        ).fetchone()[0]
        for i in range(n):
            x = k.execute(
                "insert into app.listings(team_id,shop_id,sku) values (1,1,%s) returning id",
                (f"L-{s}-{i}",),
            ).fetchone()[0]
            k.execute(
                "insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select month,id,%s,1,%s,'s','{}' from app.submissions where id=%s",
                (i, x, s),
            )
            if hold:
                k.execute(
                    "insert into app.pending_changes(team_id,shop_id,listing_id,action,want,set_by,submission_id) values (1,1,%s,%s,'{}','甲',%s)",
                    (x, act, s),
                )
        return s


def free(s):
    one(worker, 1, "delete from app.pending_changes where submission_id=%s", (s,))


SEND = "update app.submissions set state='sending', posts=posts+1, token_hash=sha256(%s::bytea), deadline_at=now()+interval '1 day', fact='开始发' where id=%s and state=%s"


def send(s, frm="prepared", tok="t1", c=None):
    return one(c or worker, 1, SEND, (tok.encode(), s, frm), token=tok)


def to(s, state, extra="", fact="走一步", tok="t1"):
    if "closed_at=now()" in extra:
        free(s)
    return one(
        worker,
        1,
        f"update app.submissions set state='{state}', fact='{fact}'{extra} where id={s}",
        token=tok,
    )


fails(
    "网页账号往提交账本里写，被拒",
    web,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,'\\x00','f','x')",
    want="permission denied",
)
b = batch()
fails("总闸关着，发不出去", worker, 1, SEND, (b"t", b, "prepared"), want="总闸")
fails(
    "程序账号自己开闸，被拒",
    worker,
    1,
    "update shared.submit_gate set is_open=true",
    want="permission denied",
)
owner.execute("update shared.submit_gate set is_open=true")
r = []


def go(c):
    try:
        r.append(send(b, c=c))
    except psycopg.Error as e:
        r.append(str(e)[:30])


th = [threading.Thread(target=go, args=(conn("worker"),)) for _ in range(8)]
[t.start() for t in th]
[t.join() for t in th]
check("八个线程同时发同一批，只有一个发得出去", sorted(map(str, r)) == ["0"] * 7 + ["1"], r)
fails(
    "变化时不写凭什么，被拒",
    worker,
    1,
    "update app.submissions set state='unknown' where id=%s",
    (b,),
    want="凭什么",
)
to(b, "unknown", fact="读超时")
fails(
    "没回音，直接说成“没发”，被拒",
    worker,
    1,
    "update app.submissions set state='prepared', posts=0, fact='x' where id=%s",
    (b,),
    want="不许从",
)
fails("没回音，马上补交，被拒", worker, 1, SEND, (b"t1", b, "unknown"), want="不许补交", token="t1")
one(
    worker,
    1,
    "update app.submissions set probe1_at='2020-01-01', probe2_at=now()+interval '30 seconds' where id=%s",
    (b,),
)
check(
    "查的时间由数据库盖，填将来的不算",
    one(
        worker,
        1,
        "select probe2_at - probe1_at < interval '1 second' and probe1_at > now()-interval '1 minute' from app.submissions where id=%s",
        (b,),
    ),
)
fails("一秒内连查两次，不算数", worker, 1, SEND, (b"t1", b, "unknown"), want="不许补交", token="t1")
fails(
    "重启后的程序想换掉口令，被拒",
    worker,
    1,
    "update app.submissions set token_hash=sha256('new'::bytea) where id=%s",
    (b,),
    want="口令",
)
pretend(
    "update app.submissions set post_started_at=now()-interval '2 min', probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b,),
)
fails(
    "没回音，没编号，直接收口，被拒",
    worker,
    1,
    f"update app.submission_items set receipt='unconfirmed' where submission_id={b}; delete from app.pending_changes where submission_id={b}; update app.submissions set state='closed', closed_at=now(), fact='算了' where id={b}",
    want="check constraint",
)
fails(
    "重启后的程序（没有口令）补交，被拒",
    worker,
    1,
    "update app.submissions set state='sending', posts=2, fact='x' where id=%s",
    (b,),
    want="不许补交",
)
check("当场那个线程，隔 30 秒查过两遍，补交一次", send(b, "unknown") == 1)
for n in (0, 1):
    fails(
        f"补交时没连上，想退回“准备提交”（次数写 {n}），被拒，第一次可能已经到了",
        worker,
        1,
        f"update app.submissions set state='prepared', posts={n}, fact='x' where id=%s",
        (b,),
        want="只能算不明",
    )
fails(
    "变成不明时，顺手把次数改小，被拒",
    worker,
    1,
    "update app.submissions set state='unknown', posts=0, fact='x' where id=%s",
    (b,),
    want="只在开始发时",
)
try:
    with Tx(worker, 1) as k:
        k.execute("update app.submission_items set receipt='refused' where submission_id=%s", (b,))
        k.execute("delete from app.pending_changes where submission_id=%s", (b,))
        k.execute(
            "update app.submissions set state='refused', http_status=400, closed_at=now(), fact='x' where id=%s",
            (b,),
        )
    check("补交后收到 4xx，想记成拒收，被拒", False)
except psycopg.Error as e:
    check(
        "补交后收到 4xx，想记成拒收，被拒（第一次那份仍要查）", "check constraint" in str(e), str(e)
    )
to(b, "unknown", fact="又没回音")
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b,),
)
fails("查过两遍也不能发第三次", worker, 1, SEND, (b"t1", b, "unknown"), want="posts", token="t1")
to(b, "sent", ", feed_id='F1'", fact="查到了")
fails(
    "平台给的编号改成别的，被拒",
    worker,
    1,
    "update app.submissions set feed_id='F9' where id=%s",
    (b,),
    want="编号不能改",
)
fails(
    "已经开始发的，不能再往里加商品",
    worker,
    1,
    "insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select month,id,9,1,%s,'s','{}' from app.submissions where id=%s",
    (l2, b),
    want="不能再往里加",
)
fails(
    "还有商品没结论，收不了口",
    worker,
    1,
    "update app.submissions set state='closed', closed_at=now(), fact='x' where id=%s",
    (b,),
    want="没有结论",
)
one(worker, 1, "update app.submission_items set receipt='not_sent' where submission_id=%s", (b,))
fails(
    "到过平台的，明细写成“没发”收不了口",
    worker,
    1,
    "update app.submissions set state='closed', closed_at=now(), fact='x' where id=%s",
    (b,),
    want="对不上",
)
one(
    worker,
    1,
    "update app.submission_items set receipt='accepted', receipt_at=now() where submission_id=%s",
    (b,),
)
to(b, "closed", ", closed_at=now()")
check("每个商品都有结论，收口", True)
fails(
    "平台说过“接受”的，改成“拒绝”，被拒",
    worker,
    1,
    "update app.submission_items set receipt='refused' where submission_id=%s",
    (b,),
    want="不许改",
)
check(
    "流水从头到尾都在",
    one(web, 1, "select count(*) from app.submission_events where submission_id=%s", (b,)) == 7,
    one(web, 1, "select count(*) from app.submission_events where submission_id=%s", (b,)),
)
h = uuid.uuid4().bytes
b2 = batch(h=h)
fails(
    "同店同接口同内容，再装一批，被拒",
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,%s,'f','x')",
    (h,),
    want="submissions_same",
)
send(b2)
fails(
    "重启后的程序说“没连上”，不算数",
    worker,
    1,
    "update app.submissions set state='prepared', posts=0, fact='x' where id=%s",
    (b2,),
    want="只有当场",
)
check("确定没连上（第一次），能退回等着再发", to(b2, "prepared", ", posts=0", "没连上") == 1)
one(
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,%s,'f','x') on conflict do nothing",
    (h,),
)
check(
    "重复装的那一批没进去，流水里也没有它",
    boss.execute(
        "select count(*) from app.submission_events e where not exists (select from app.submissions s where s.id=e.submission_id)"
    ).fetchone()[0]
    == 0,
)
with Tx(worker, 1) as k:
    bx = k.execute(
        "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,3,'\\x77','f','x') returning id"
    ).fetchone()[0]
fails(
    "清单个数和总数对不上，发不出去", worker, 1, SEND, (b"t", bx, "prepared"), want="对不上不许发"
)
check("装错的一批，能直接撤掉", to(bx, "cancelled", ", closed_at=now()", "装错了") == 1)
bh = batch(hold=False)
fails("商品没在待交清单里占住，发不出去", worker, 1, SEND, (b"t", bh, "prepared"), want="占住")
one(worker, 1, "update app.submission_items set receipt='cancelled' where submission_id=%s", (bh,))
fails("撤到一半的，发不出去", worker, 1, SEND, (b"t", bh, "prepared"), want="正在撤")
to(bh, "cancelled", ", closed_at=now()", "撤完")
fails(
    "没恢复过备份，不能从“准备提交”直接说成“可能发过”",
    worker,
    1,
    "update app.submissions set state='unknown', posts=1, fact='x' where id=%s",
    (batch(),),
    want="补记",
)
b3 = batch(good="2020-01-01")
fails("过期的价格，发不出去", worker, 1, SEND, (b"t", b3, "prepared"), want="过期")
used = lambda: one(
    web, 1, "select coalesce(sum(used),0) from app.destroy_days where action='delete'"
)
d1, d2, d3 = batch("delete", 3), batch("delete", 3), batch("delete", 2)
check("删除只装好没发，不占今天的上限", used() == 0)
send(d1)
to(d1, "sent", ", feed_id='D1'", "编号")
fails("上限 5，发过 3 个以后再发 3 个，被拒", worker, 1, SEND, (b"t", d2, "prepared"), want="上限")
send(d3)
check("再发 2 个，正好用满", used() == 5, used())
to(d3, "prepared", ", posts=0", "没连上")
check("确定没连上，额度退回来", used() == 3, used())
send(d3)
to(d3, "unknown", fact="读超时")
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (d3,),
)
send(d3, "unknown")
check("补交同一批，不重复占额度", used() == 5, used())
fails(
    "程序自己把删除计数改小，被拒",
    worker,
    1,
    "update app.destroy_days set used=0",
    want="permission denied",
)
fails(
    "程序自己写流水，被拒",
    worker,
    1,
    "insert into app.submission_events(team_id,submission_id,to_state,fact,posts) values (1,1,'closed','x',1)",
    want="permission denied",
)
lost = batch("list", 2)
lostd = batch("delete", 6)
owner.execute("update shared.submit_gate set epoch=2, reason='恢复过备份'")
one(
    worker,
    1,
    "update app.submissions set state='unknown', posts=1, deadline_at=now()+interval '1 day', fact='平台查到，备份以后交过' where id=%s",
    (lost,),
)
to(lost, "sent", ", feed_id='LOST'", "编号")
one(worker, 1, "update app.submission_items set receipt='accepted' where submission_id=%s", (lost,))
check(
    "恢复备份以后，丢掉的那一批能补记、能收口",
    to(lost, "closed", ", closed_at=now()", "查到结果") == 1,
)
fails(
    "补记不写期限，被拒：不然永远收不了口，商品一直占着",
    worker,
    1,
    "update app.submissions set state='unknown', posts=1, fact='平台查到' where id=%s",
    (lostd,),
    want="check",
)
u0 = used()
check(
    "补记的删除也算进当天，超过上限也要如实记",
    one(
        worker,
        1,
        "update app.submissions set state='unknown', posts=1, deadline_at=now()+interval '3 days', fact='平台查到' where id=%s",
        (lostd,),
    )
    == 1
    and used() == u0 + 6,
)
fails("恢复备份以后，旧的一批发不出去", worker, 1, SEND, (b"t", b2, "prepared"), want="恢复备份")
b4 = batch(epoch=2)
fails(
    "恢复备份以后新装的一批，不能说成“可能发过”",
    worker,
    1,
    "update app.submissions set state='unknown', posts=1, fact='x' where id=%s",
    (b4,),
    want="补记",
)
fails(
    "恢复备份以后，没核对过的店，新的一批也发不出去",
    worker,
    1,
    SEND,
    (b"t", b4, "prepared"),
    want="没有放行",
)
switch(1, "price", epoch=2)
check("核对完放行这家店，能发了", send(b4) == 1)
fails(
    "已经放行的店，不能再补记",
    worker,
    1,
    "update app.submissions set state='unknown', posts=1, fact='x' where id=%s",
    (b2,),
    want="补记",
)
print("—— 待交清单")
P = "insert into app.pending_changes(team_id,shop_id,listing_id,action,want,set_by) values (1,1,%s,'price',%s,%s) on conflict (listing_id,action) where submission_id is null do update set want=excluded.want, set_by=excluded.set_by returning old.set_by"
one(web, 1, P, (l1, Jsonb({"c": 1200}), "甲"))
check(
    "后来的人改同一个商品，能知道盖掉了谁", one(web, 1, P, (l1, Jsonb({"c": 1100}), "乙")) == "甲"
)
check(
    "等着交的只有一条",
    one(web, 1, "select count(*) from app.pending_changes where listing_id=%s", (l1,)) == 1,
)
print("—— 订单状态")
o = one(web, 1, "insert into app.orders(team_id,shop_id,po) values (1,1,'P1') returning id")


def order(po, *lines, days=0):
    x = one(
        web,
        1,
        "insert into app.orders(team_id,shop_id,po,ordered_at) values (1,1,%s,now()-%s*interval '1 day') returning id",
        (po, days),
    )
    for i, (price, verdict, st) in enumerate(lines):
        one(
            web,
            1,
            "insert into app.order_lines(team_id,order_id,line_no,sku,goods_cents,verdict,status) values (1,%s,%s,'s',%s,%s,%s)",
            (x, str(i + 1), price, verdict, st),
        )
    one(web, 1, "select app.recalc_orders(array[%s]::bigint[])", (x,))
    with Tx(web, 1) as k:
        return k.execute(
            "select status, review, total_cents from app.orders where id=%s", (x,)
        ).fetchone()


check(
    "有一行还没审过，进“等资料”，不当成通过",
    order("Q1", (1000, "pass", "created"), (500, None, "created")) == ("created", "waiting", 1500),
)
check(
    "有一行没拿到价，整单金额是空，不是偏小的数",
    order("Q2", (1000, "pass", "created"), (None, "pass", "created")) == ("created", "pass", None),
)
check(
    "取消的行不算金额，也不用审",
    order("Q3", (1000, "pass", "acknowledged"), (None, None, "cancelled"))
    == ("acknowledged", "pass", 1000),
)
check(
    "机审通过、还没发货的，在“通过”那一页找得到",
    order("Q10", (1000, "pass", "created")) == ("created", "pass", 1000),
)
check(
    "发了一半的单，整单算没发的那一半，不会从“待发货”里消失",
    order("Q11", (1000, "pass", "shipped"), (500, "pass", "acknowledged"))
    == ("acknowledged", "pass", 1500),
)
check(
    "一行建议拒绝、一行通过，整单算建议拒绝",
    order("Q12", (1000, "pass", "created"), (500, "reject", "created"))
    == ("created", "reject", 1500),
)
check(
    "送达和退款各一行，算送达",
    order("Q13", (1000, None, "refund"), (500, None, "delivered")) == ("delivered", None, 1500),
)
check(
    "已经发货的不用再审；全取消才算取消",
    order("Q4", (1000, None, "shipped")) == ("shipped", None, 1000)
    and order("Q5", (1000, None, "cancelled")) == ("cancelled", None, None),
)
check(
    "刚拉到的新单，就算漏写了“等着审”，也在“等资料”里看得到",
    order("Q14", (1000, None, "created")) == ("created", "waiting", 1000),
)
check(
    "启用店铺时拉回来的老单，从来没审过的，不进待审页",
    order("Q15", (1000, None, "created"), days=40) == ("created", None, 1000),
)
check(
    "已经在等着审的，过了几天也不会从待审页消失",
    order("Q16", (1000, "waiting", "created"), days=9) == ("created", "waiting", 1000),
)
check(
    "老单里只要有一行审过，整单就在待审页，没审的那行算等资料",
    order("Q17", (1000, "pass", "created"), (500, None, "created"), days=9)
    == ("created", "waiting", 1500),
)
for i in (1, 2):
    one(
        web,
        1,
        "insert into app.order_lines(team_id,order_id,line_no,sku,goods_cents,verdict) values (1,%s,%s,'s',1000,'waiting')",
        (o, str(i)),
    )
one(web, 1, "select app.recalc_orders(array[%s]::bigint[])", (o,))
check(
    "两行都在等资料，整单是“等资料”",
    one(web, 1, "select review from app.orders where id=%s", (o,)) == "waiting",
)
c1, c2 = conn("worker"), conn("web")


def job(c, sql, wait):
    with Tx(c, 1) as k:
        k.execute("select app.lock_orders(array[%s]::bigint[])", (o,))
        k.execute(sql)
        k.execute("select app.recalc_orders(array[%s]::bigint[])", (o,))
        time.sleep(wait)


t1 = threading.Thread(
    target=job,
    args=(
        c1,
        f"update app.order_lines set verdict='unsure' where order_id={o} and line_no='1'",
        0.6,
    ),
)
t1.start()
time.sleep(0.2)
job(
    c2,
    f"update app.order_lines set verdict='unsure', decision='approved' where order_id={o} and line_no='2'",
    0,
)
t1.join()
check(
    "机审和人同时改同一单的两行，结果没算错",
    one(web, 1, "select review from app.orders where id=%s", (o,)) == "decide",
    one(web, 1, "select review from app.orders where id=%s", (o,)),
)


def pull():
    with Tx(conn("worker"), 1) as k:
        k.execute(
            "insert into app.orders(team_id,shop_id,po) values (1,1,'P1') on conflict do nothing"
        )
        k.execute("select app.lock_orders(array[%s]::bigint[])", (o,))
        time.sleep(0.4)
        k.execute(
            "insert into app.order_lines(team_id,order_id,line_no,sku,goods_cents) values (1,%s,'1','s',1200) on conflict (order_id,line_no) do update set goods_cents=excluded.goods_cents",
            (o,),
        )
        k.execute("select app.recalc_orders(array[%s]::bigint[])", (o,))


def approve():
    time.sleep(0.1)
    with Tx(conn("web"), 1) as k:
        k.execute("select app.lock_orders(array[%s]::bigint[])", (o,))
        k.execute(
            "update app.order_lines set decision='approved' where order_id=%s and line_no='1'", (o,)
        )
        time.sleep(0.2)
        k.execute("select app.recalc_orders(array[%s]::bigint[])", (o,))


def add(line):
    def f():
        with Tx(conn("worker"), 1) as k:
            k.execute(
                "insert into app.order_lines(team_id,order_id,line_no,sku,goods_cents) values (1,%s,%s,'s',100)",
                (o, line),
            )
            time.sleep(0.3)
            k.execute("select app.recalc_orders(array[%s]::bigint[])", (o,))

    return f


e = together(pull, approve)
check("拉订单和人批同一单同时来，都成功", e == [None, None], e)
e = together(add("8"), add("9"))
check(
    "两边同时给老订单加一行，都成功，金额对",
    e == [None, None]
    and one(web, 1, "select total_cents from app.orders where id=%s", (o,)) == 2400,
    (e, one(web, 1, "select total_cents from app.orders where id=%s", (o,))),
)
fails(
    "平台没给行号，存不进去，要报出来",
    web,
    1,
    "insert into app.order_lines(team_id,order_id,line_no,sku) values (1,%s,'','s')",
    (o,),
    want="check",
)
click = uuid.uuid4()
R = "insert into app.runs(team_id,kind,by_whom,click_id) values (1,'price','甲',%s) on conflict do nothing returning id"
a = one(web, 1, R, (click,))
with Tx(web, 1) as k:
    check("断网重发同一次点击，只有一张单", k.execute(R, (click,)).fetchone() is None and a > 0)
one(worker, 1, "update app.runs set state='stopped' where id=%s", (a,))
fails(
    "停掉的单，卡住的旧线程改不回来",
    worker,
    1,
    "update app.runs set state='running' where id=%s",
    (a,),
    want="已经结束",
)
one(worker, 1, "insert into shared.platform_holds values (3,'price',now()+interval '10 min')")
TC = "select shared.take_call(%s,'price',2,interval '1 hour')"
got3 = [one(worker, 1, TC, (1,)) for _ in range(3)]
check(
    "一小时两个名额，第三次要等，几个进程合起来数",
    [x.total_seconds() > 0 for x in got3] == [False, False, True]
    and 3000 < got3[2].total_seconds() <= 3600,
    got3,
)
check("平台说过几点再来，就等到几点", 500 < one(worker, 1, TC, (3,)).total_seconds() <= 600)
fails("网页领不了提交的名额", web, 1, TC, (1,), want="permission denied")
LC = "select shared.take_link_call(%s,%s)"
link_ = [one(web, 1, LC, (1, "settings.shipnodes")).total_seconds() > 0 for _ in range(6)]
check(
    "网页测试连接，领得到名额，换过去之前一分钟 5 个，和后台合起来数",
    link_ == [False] * 5 + [True]
    and one(
        worker, 1, "select shared.take_call(1,'settings.shipnodes',5,interval '1 minute')"
    ).total_seconds()
    > 0,
)
fails("网页拿测试连接的名额去改价，拿不到", web, 1, LC, (1, "price"), want="只能测试连接")
fails(
    "网页不能替别的团队的店测试连接",
    web,
    1,
    LC,
    (2, "settings.shipnodes"),
    want="不是这个团队的店",
)
one(worker, 1, "select shared.add_month('shared.offer_obs','2025-10-01')")
check(
    "满一年的月份，后台能整月拿掉",
    one(worker, 1, "select shared.drop_month('shared.offer_obs','2025-10-01')")
    == "offer_obs_202510",
)
fails(
    "没到期的月份，拿不掉",
    worker,
    1,
    "select shared.drop_month('shared.offer_obs',(now()-interval '3 months')::date)",
    want="还没到期",
)
fails(
    "别的表，拿不掉",
    worker,
    1,
    "select shared.drop_month('app.orders','2020-01-01')",
    want="不按月拿",
)


def receipts(ids, col_):
    def f():
        for _ in range(8):
            with Tx(conn("worker"), 1) as k:
                k.execute("select app.lock_listings(%s)", (ids,))
                [k.execute(f"update app.listings set {col_}=1 where id=%s", (i,)) for i in ids]

    return f


ls = [
    x[0]
    for x in boss.execute(
        "select id from app.listings where team_id=1 order by id limit 12"
    ).fetchall()
]
e = together(receipts(ls, "set_price_cents"), receipts(ls[::-1], "set_stock"))
check("改价和改库存同时收回执，不会互相等死", e == [None, None], e)


def month():
    one(conn("worker"), 1, "select shared.add_month('app.run_items','2027-11-01')")


e = together(month, month, month)
check("几个后台同时建下个月的小表，都成功", e == [None] * 3, e)
owner.execute("drop table app.run_items_202711")
print("—— 补的：平台店、团队之间不能串")
F = "violates foreign key"
U = "duplicate key"
own_shop = "insert into app.shops(team_id,platform,name,external_id,status) values (%s,'walmart','重登','W1',%s)"
fails("甲在用的平台店，乙不能也登记成在用", web, 2, own_shop, (2, "active"), want="shops_external")
one(web, 1, "update app.shops set status='paused' where id=1")
fails("甲暂停着的平台店，乙也不能登记", web, 2, own_shop, (2, "active"), want="shops_external")
one(web, 1, "update app.shops set status='active' where id=1")
XS = [
    (
        "在线商品挂到别人的店",
        web,
        "insert into app.listings(team_id,shop_id,sku) values (2,1,'X1')",
    ),
    (
        "新码指着别人的旧码",
        web,
        f"insert into app.listings(team_id,shop_id,sku,replaces_id) values (2,2,'X2',{l1})",
    ),
    ("订单挂到别人的店", web, "insert into app.orders(team_id,shop_id,po) values (2,1,'X')"),
    (
        "订单行挂到别人的订单",
        web,
        f"insert into app.order_lines(team_id,order_id,line_no,sku) values (2,{o},'77','s')",
    ),
    (
        "采集批次挂到别人的店",
        web,
        "insert into app.collect_batches(team_id,shop_id,kind,lane) values (2,1,'daily',2)",
    ),
    (
        "往别人的采集批次里排",
        web,
        "insert into app.collect_queue(team_id,batch_id,offer_id,need_after) values (2,1,5,now())",
    ),
    (
        "采集名单写到别人的批次",
        col,
        "insert into app.collect_log(team_id,batch_id,offer_id,outcome) values (2,1,5,'ok')",
    ),
    (
        "变化记录挂到别人的商品",
        web,
        f"insert into app.listing_changes(team_id,listing_id,what,seen_by) values (2,{l1},'state','pull')",
    ),
    (
        "UPC 挂到别人的商品",
        web,
        f"insert into app.upcs(upc,team_id,state,listing_id) values ('000000000017',2,'used',{l1})",
    ),
    (
        "清单挂到别人的操作单",
        web,
        f"insert into app.run_items(month,run_id,seq,team_id,target_type,target_key) select date_trunc('month',now() at time zone 'utc')::date,{a},1,2,'x','1'",
    ),
    (
        "提交开关挂到别人的店",
        web,
        "insert into app.submit_switches(team_id,shop_id,action) values (2,1,'edit')",
    ),
    (
        "待交清单挂到别人的商品",
        web,
        f"insert into app.pending_changes(team_id,shop_id,listing_id,action,want,set_by) values (2,2,{l1},'edit','{{}}','x')",
    ),
    (
        "提交账挂到别人的店",
        worker,
        "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (2,1,'price','feed','price',2,1,'\\x55','f','x')",
    ),
    (
        "提交明细挂到别人的批次",
        worker,
        f"insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select date_trunc('month',now() at time zone 'utc')::date,{b4},7,2,{l1},'s','{{}}'",
    ),
    (
        "指着没有的商品（商品库）",
        web,
        "insert into app.team_products(team_id,product_id) values (2,99999999)",
    ),
    (
        "指着没有的商品（在线商品）",
        web,
        "insert into app.listings(team_id,shop_id,sku,product_id) values (2,2,'X3',99999999)",
    ),
    (
        "指着没有的商品（报价）",
        col,
        "insert into shared.product_offers(product_id,zip) values (99999999,'90001')",
    ),
    (
        "指着没有的商品（长资料）",
        col,
        "insert into shared.product_details(product_id) values (99999999)",
    ),
    ("指着没有的商品（订单行）", web, None),
]
o2 = one(web, 2, "insert into app.orders(team_id,shop_id,po) values (2,2,'O2') returning id")
XS[-1] = (
    "指着没有的商品（订单行）",
    web,
    f"insert into app.order_lines(team_id,order_id,line_no,sku,product_id) values (2,{o2},'1','s',99999999)",
)
for n, c, s in XS:
    fails(n + "，被拒", c, 2, s, want=F)
print("—— 补的：不许重复")
one(
    web, 1, "insert into app.listings(team_id,shop_id,sku,first_seen_at) values (1,1,'DUP-1',now())"
)
one(web, 1, "insert into app.team_products(team_id,own_key) values (1,'OWN-1')")
one(web, 1, "insert into app.upcs(upc,team_id) values ('000000000024',1)")
one(
    web,
    1,
    "insert into app.collect_batches(team_id,kind,lane,state,n_total) values (1,'upload',1,'running',2)",
)
b9 = one(web, 1, "select max(id) from app.collect_batches")
one(
    web,
    1,
    f"insert into app.collect_queue(team_id,batch_id,offer_id,need_after) values (1,{b9},5,now())",
)
one(
    col,
    None,
    "insert into shared.offer_obs(offer_id,seen_at,outcome) values (5,date_trunc('hour',now()),'ok')",
)
one(col, None, "insert into shared.product_details(product_id) values (5)")
one(
    web,
    1,
    "insert into app.list_counts(team_id,list,tab,n,counted_at) values (1,'products','all',1,now())",
)
RI = "insert into app.run_items(month,run_id,seq,team_id,target_type,target_key) select month,id,1,1,'listing','1' from app.runs where id=%s"
a2 = one(
    web,
    1,
    "insert into app.runs(team_id,kind,by_whom,click_id,state,busy_key) values (1,'pull','甲',gen_random_uuid(),'queued','listings:1') returning id",
)
one(web, 1, RI, (a2,))
P2 = "insert into app.pending_changes(team_id,shop_id,listing_id,action,want,set_by,submission_id) values (1,1,%s,'price','{}','甲',%s)"
fails("网页把商品放上路，被拒", web, 1, P2, (l2, b2), want="只有后台")
one(worker, 1, P2, (l2, b2))
fails(
    "在路上的，网页放不掉",
    web,
    1,
    "delete from app.pending_changes where submission_id=%s and listing_id=%s",
    (b2, l2),
    want="只有后台",
)
DS = [
    (
        "同一家店同一个 SKU 登记两行",
        web,
        1,
        "insert into app.listings(team_id,shop_id,sku) values (1,1,'DUP-1')",
        "listings_shop_id_sku_key",
    ),
    (
        "同一家店同一个 PO 存两单",
        web,
        1,
        "insert into app.orders(team_id,shop_id,po) values (1,1,'P1')",
        "orders_shop_id_po_key",
    ),
    (
        "同一个订单行存两遍",
        web,
        1,
        f"insert into app.order_lines(team_id,order_id,line_no,sku) values (1,{o},'1','s')",
        "order_lines_order_id_line_no_key",
    ),
    (
        "同一个 ASIN 建两个商品",
        web,
        1,
        "insert into shared.products(source,site,asin) values ('amazon','US','B000000005')",
        "products_source_site_asin_key",
    ),
    (
        "同一个商品同一个邮编两行报价",
        web,
        1,
        "insert into shared.product_offers(product_id,zip) values (5,'90001')",
        "product_offers_product_id_zip_for_team_key",
    ),
    (
        "一个 UPC 归两个团队",
        web,
        2,
        "insert into app.upcs(upc,team_id) values ('000000000024',2)",
        "upcs_pkey",
    ),
    (
        "同一个商品加进同一个团队两次",
        web,
        2,
        "insert into app.team_products(team_id,product_id) values (2,20)",
        "team_products_product",
    ),
    (
        "同一个自建货号加两次",
        web,
        1,
        "insert into app.team_products(team_id,own_key) values (1,'OWN-1')",
        "team_products_own",
    ),
    (
        "同一批同一个商品排两次",
        web,
        1,
        f"insert into app.collect_queue(team_id,batch_id,offer_id,need_after) values (1,{b9},5,now())",
        "collect_queue_batch_id_offer_id_key",
    ),
    (
        "同一份采集结果记两次",
        col,
        None,
        "insert into shared.offer_obs(offer_id,seen_at,outcome) values (5,date_trunc('hour',now()),'ok')",
        "_pkey",
    ),
    (
        "一个商品两份长资料",
        col,
        None,
        "insert into shared.product_details(product_id) values (5)",
        "product_details_pkey",
    ),
    (
        "同一个标签存两个数",
        web,
        1,
        "insert into app.list_counts(team_id,list,tab,n,counted_at) values (1,'products','all',1,now())",
        "list_counts_pkey",
    ),
    (
        "同一件事已经在排队，再排一张单",
        web,
        1,
        "insert into app.runs(team_id,kind,by_whom,click_id,state,busy_key) values (1,'pull','乙',gen_random_uuid(),'queued','listings:1')",
        "runs_busy",
    ),
    ("清单同一行写两遍", web, 1, RI % a2, "_pkey"),
    ("同一个商品同一个动作，两条在路上", worker, 1, P2 % (l2, b4), "pending_on_way"),
]
for n, c, t_, s, w in DS:
    fails(n + "，被拒", c, t_, s, want=w)
one(worker, 1, f"update app.runs set state='running' where id={a2}")
fails("同一件事正在做，再排一张单，被拒", web, 1, DS[12][3], want="runs_busy")
b5 = batch(epoch=2)
fails(
    "同店同接口正在发一批，第二批发不出去",
    worker,
    1,
    SEND,
    (b"t", b5, "prepared"),
    want="submissions_one_sending",
)
to(b4, "sent", ", feed_id='F4'", "编号")
send(b5)
fails(
    "同一个平台编号记到两批上，被拒",
    worker,
    1,
    f"update app.submissions set state='sent', feed_id='F4', fact='编号' where id={b5}",
    want="submissions_feed",
)
fails(
    "提交明细同一行写两遍，被拒",
    worker,
    1,
    f"insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select month,submission_id,seq,1,listing_id,'s','{{}}' from app.submission_items where submission_id={b2} limit 1",
    want="_pkey",
)
fails("总闸只能有一行", owner, None, "insert into shared.submit_gate default values", want=U)
fails(
    "两个团队同名，被拒",
    owner,
    None,
    "insert into app.teams(name) values ('甲')",
    want="teams_name_key",
)
print("—— 补的：提交账本")
fails(
    "没写平台编号，不能算“已提交”",
    worker,
    1,
    f"update app.submissions set state='sent', fact='x' where id={b5}",
    want="check constraint",
)
fails(
    "新的一批直接写成“正在发”，被拒",
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,state) values (1,1,'price','feed','price',2,1,'\\x56','f','x','sending')",
    want="只能从",
)
fails(
    "新的一批把发送次数写成 1，被拒",
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,posts) values (1,1,'price','feed','price',2,1,'\\x56','f','x',1)",
    want="只能从",
)
fails(
    "新的一批不写凭什么，被拒",
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path) values (1,1,'price','feed','price',2,1,'\\x56','f')",
    want="凭什么",
)
fails(
    "新的一批先把编号填好，被拒",
    worker,
    1,
    "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,feed_id) values (1,1,'price','feed','price',2,1,'\\x56','f','x','F0')",
    want="只能从",
)
fails(
    "状态不变，偷改发送次数，被拒",
    worker,
    1,
    f"update app.submissions set posts=0 where id={b5}",
    want="不许改发送次数",
)
fails(
    "还没回音就写查过的时间，被拒",
    worker,
    1,
    f"update app.submissions set probe1_at=now() where id={b5}",
    want="谈不上查",
)
to(b5, "unknown", fact="读超时")
for x in ("now()-interval '1 hour'", "null"):
    fails(
        f"把期限改成 {x}，被拒",
        worker,
        1,
        f"update app.submissions set deadline_at={x} where id={b5}",
        want="期限",
    )
one(worker, 1, f"update app.submission_items set receipt='unconfirmed' where submission_id={b5}")
fails(
    "没到期限，不能算“确认不了”",
    worker,
    1,
    f"update app.submissions set state='unconfirmed', closed_at=now(), fact='x' where id={b5}",
    want="还没到期限",
)
for s_ in ("prepared", "cancelled", "not_sent", "refused"):
    fails(
        f"没回音的一批改成 {s_}，被拒",
        worker,
        1,
        f"update app.submissions set state='{s_}', closed_at={'null' if s_ == 'prepared' else 'now()'}, http_status=400, fact='x{s_}' where id={b5}",
        want="不许从",
    )
P3 = "update app.submissions set state='sending', posts=posts+1, fact='补交' where id=%s"
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails("有口令字段但口令原文不对，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="别人")
pretend(
    "update app.submissions set probe1_at=now()-interval '10 min', probe2_at=now()-interval '5 min' where id=%s",
    (b5,),
)
fails("查过两遍但已经是 5 分钟前，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update app.submissions set probe1_at=now()-interval '10 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails("两遍只隔 5 秒，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=null where id=%s",
    (b5,),
)
fails("只查过一遍，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails(
    "补交时次数不加一，被拒",
    worker,
    1,
    f"update app.submissions set state='sending', fact='补交' where id={b5}",
    want="加一",
    token="t1",
)
pretend("update app.submissions set deadline_at=now()-interval '1 minute' where id=%s", (b5,))
fails(
    "还占着商品没放，收不了口",
    worker,
    1,
    f"update app.submissions set state='unconfirmed', closed_at=now(), fact='到期' where id={b5}",
    want="还占着",
)
free(b5)
fails(
    "收口不写时间，被拒",
    worker,
    1,
    f"update app.submissions set state='unconfirmed', fact='到期' where id={b5}",
    want="check constraint",
)
check("到了期限，能算“确认不了”", to(b5, "unconfirmed", ", closed_at=now()", "到期") == 1)
fails("已经收口的，不能再发", worker, 1, P3, (b5,), want="不许从", token="t1")
fails(
    "平台说过“拒绝”的也不能改",
    worker,
    1,
    f"with x as (update app.submission_items set receipt='refused' where submission_id={b2} and seq=0 returning 1) select 1/0 from x",
    want="division",
)
one(
    worker,
    1,
    f"update app.submission_items set receipt='refused' where submission_id={b2} and seq=0",
)
fails(
    "平台说过“拒绝”的，改成“接受”，被拒",
    worker,
    1,
    f"update app.submission_items set receipt='accepted' where submission_id={b2} and seq=0",
    want="不许改",
)
fails(
    "发出去的内容（目标值）改不了",
    worker,
    1,
    f"update app.submission_items set want='{{}}' where submission_id={b2}",
    want="permission denied",
)
fails(
    "提交账的商品个数改不了",
    worker,
    1,
    f"update app.submissions set item_count=1 where id={b2}",
    want="permission denied",
)
fails(
    "提交账删不掉",
    worker,
    1,
    f"delete from app.submissions where id={b2}",
    want="permission denied",
)
switch(1, "retire", cap=1, epoch=2)
r1 = batch("retire", 2, epoch=2)
fails("停用也算进每天上限", worker, 1, SEND, (b"t", r1, "prepared"), want="上限")
one(web, 1, "update app.submit_switches set is_on=false where shop_id=1 and action='price'")
b6 = batch(epoch=2)
fails("这个动作的开关关着，发不出去", worker, 1, SEND, (b"t", b6, "prepared"), want="没有放行")
one(web, 1, "update app.submit_switches set is_on=true where shop_id=1 and action='price'")
fails(
    "不写口令，发不出去",
    worker,
    1,
    f"update app.submissions set state='sending', posts=1, fact='开始发' where id={b6}",
    want="要写口令",
)
fails(
    "每天上限填 0，存不进去",
    web,
    1,
    "update app.submit_switches set daily_cap=0 where shop_id=1 and action='retire'",
    want="daily_cap_check",
)
fails(
    "停用没填上限，开不了",
    web,
    1,
    "insert into app.submit_switches(team_id,shop_id,action,is_on,handed_over_at) values (1,3,'retire',true,now())",
    want="check",
)
send_ = lambda i: one(worker, 1, SEND, (b"t1", i, "prepared"), token="t1")
bd = batch(epoch=2, ch="direct")
r0 = boss.execute(
    "select state from app.submissions where shop_id=1 and endpoint='price' and state='sending'"
).fetchall()
send_(bd) if not r0 else None
fails(
    "平台编号是空字符串，不能算“已提交”",
    worker,
    1,
    f"update app.submissions set state='sent', feed_id='', fact='x' where id={bd}",
    want="check",
)
to(bd, "unknown", fact="超时")
one(
    worker, 1, "update app.submission_items set receipt='unconfirmed' where submission_id=%s", (bd,)
)
free(bd)
fails(
    "eBay 当场回结果的，没有明确结果收不了口",
    worker,
    1,
    f"update app.submissions set state='closed', closed_at=now(), fact='算了' where id={bd}",
    want="当场回结果",
)
one(worker, 1, "update app.submission_items set receipt='accepted' where submission_id=%s", (bd,))
check("eBay 查到已经改好了，不用编号也能收口", to(bd, "closed", ", closed_at=now()", "查到了") == 1)
bz = batch(epoch=2)
xz = one(web, 1, "insert into app.listings(team_id,shop_id,sku) values (1,1,'LATE') returning id")


def addlate():
    with Tx(conn("worker"), 1) as k:
        k.execute(
            f"insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select month,id,8,1,{xz},'s','{{}}' from app.submissions where id={bz}"
        )
        time.sleep(0.5)


def sendz():
    time.sleep(0.15)
    send(bz, c=conn("worker"))


e = together(addlate, sendz)
check(
    "正在往一批里加商品时来发的，等它加完再判，对不上就不发",
    e[0] is None and "对不上" in (e[1] or ""),
    e,
)
print("—— 补的：采集和列表")


def touched(sql, c=col):
    one(worker, 1, "delete from shared.offer_touched")
    one(c, None, sql)
    return one(worker, 1, "select count(*) from shared.offer_touched where product_id=11")


check(
    "品牌变了，记一笔",
    touched("update shared.products set brand='B', brand_key='b' where id=11") == 1,
)
check(
    "亚马逊上没有了，记一笔",
    touched("update shared.product_offers set tried_at=now(), outcome='gone' where product_id=11")
    == 1,
)
one(col, None, "update shared.product_offers set outcome='ok' where product_id=11")
check(
    "只有库存变了，也记一笔",
    touched(
        "update shared.product_offers set seen_at=now(), stock=3, stock_state='in_stock' where product_id=11"
    )
    == 1,
)
check(
    "价没变，不记",
    touched(
        "update shared.product_offers set seen_at=now()+interval '1 s', tried_at=now() where product_id=11"
    )
    == 0,
)
check(
    "新建一行就带价格的，也记一笔",
    touched(
        "insert into shared.product_offers(product_id,zip,seen_at,price_cents) values (11,'10001',now(),1)"
    )
    == 1,
)
check(
    "没读到运费，成本是空，不当免运费",
    one(
        col,
        None,
        "update shared.product_offers set price_cents=100, ship_cents=null, seen_at=now()+interval '2 s' where product_id=11 and zip='10001' returning cost_cents",
    )
    is None,
)
check(
    "品牌也搜得到",
    one(col, None, "update shared.products set brand='Zorpex' where id=11") == 1
    and one(web, 1, "select count(*) from app.search_titles('zorpex')") == 1,
)
check(
    "挑这一页时，别的团队的商品挑不出来",
    one(web, 1, "select count(*) from app.titles_hit(array[18,19,20],'lamp')") == 0
    and one(web, 2, "select count(*) from app.titles_hit(array[18,19,20],'lamp')") == 3,
)
check("最多取几个，管用", one(web, 2, "select count(*) from app.search_titles('lamp',2)") == 2)
fails(
    "改到别的团队，被拒",
    owner,
    None,
    "update app.team_products set team_id=2 where product_id=3 and team_id=1",
    want="不能改",
)
fails(
    "自建货号改成另一个，被拒",
    web,
    1,
    "update app.team_products set own_key='OWN-9' where own_key='OWN-1'",
    want="不能改",
)
fails(
    "既没有商品编号也没有货号，存不进去",
    web,
    1,
    "insert into app.team_products(team_id) values (1)",
    want="check",
)
one(col, None, f"update app.collect_batches set state='done' where id={b9}")
fails(
    "做完的一批，不能再改回去",
    web,
    1,
    f"update app.collect_batches set state='running' where id={b9}",
    want="已经结束",
)
fails(
    "网页建新商品时带标题，被拒",
    web,
    1,
    "insert into shared.products(asin,title) values ('B0NEW00009','x')",
    want="permission denied",
)
fails(
    "网页建报价时带价格，被拒",
    web,
    1,
    "insert into shared.product_offers(product_id,zip,price_cents) values (5,'10001',1)",
    want="permission denied",
)
fails(
    "采集改批次的总数，被拒",
    col,
    None,
    f"update app.collect_batches set n_total=1 where id={b9}",
    want="permission denied",
)
fails(
    "采集改要采的商品，被拒",
    col,
    None,
    "update app.collect_queue set offer_id=1",
    want="permission denied",
)
fails(
    "邮编写错，存不进去",
    web,
    1,
    "insert into shared.product_offers(product_id,zip) values (5,'9000')",
    want="zip_check",
)
print("—— 补的：登记簿、订单、操作")
one(web, 1, "update app.runs set state='done' where id=%s", (a2,))
fails(
    "做完的单，改不回去",
    worker,
    1,
    "update app.runs set state='running' where id=%s",
    (a2,),
    want="已经结束",
)
one(web, 1, "update app.run_items set state='stopped' where run_id=%s", (a2,))
fails(
    "停了的那一个，不能再往下做",
    worker,
    1,
    "update app.run_items set state='handed' where run_id=%s",
    (a2,),
    want="已经停了",
)
fails(
    "没成不写原因，被拒",
    web,
    1,
    "insert into app.run_items(month,run_id,seq,team_id,target_type,target_key,state) select month,id,2,1,'listing','2','failed' from app.runs where id=%s",
    (a2,),
    want="check",
)
fails(
    "系统发的码改成不是，被拒",
    web,
    1,
    "update app.listings set minted=false where id=%s",
    (l3,),
    want="不能改成不是",
)
fails(
    "登记的行换店，被拒",
    web,
    1,
    "update app.listings set shop_id=3 where id=%s",
    (l2,),
    want="不能换店",
)
fails(
    "建表账号也删不掉登记",
    owner,
    None,
    "delete from app.listings where id=%s",
    (l1,),
    want="登记永不删除",
)
fails(
    "作废不写原因，被拒",
    web,
    1,
    "update app.listings set dead_at=now() where id=%s",
    (l3,),
    want="check",
)
fails(
    "UPC 不是 12 位数字，存不进去",
    web,
    1,
    "insert into app.upcs(upc,team_id) values ('12345',1)",
    want="upcs_upc_check",
)
check(
    "两行一个待发一个已发，整单算待发",
    order("Q6", (1000, "pass", "acknowledged"), (500, "pass", "shipped"))
    == ("acknowledged", "pass", 1500),
)
check(
    "机器说拒绝、人还没定，进待审",
    order("Q7", (1000, "reject", "created")) == ("created", "reject", 1000),
)
check(
    "退款、送达的不用再审",
    order("Q8", (1000, None, "refund"))[1] is None
    and order("Q9", (1000, None, "delivered"))[1] is None,
)
q = one(web, 1, "insert into app.orders(team_id,shop_id,po) values (1,1,'QT') returning id")
one(
    web,
    1,
    "insert into app.order_lines(team_id,order_id,line_no,sku,qty,goods_cents,verdict,decision) values (1,%s,'1','s',3,700,'unsure','approved')",
    (q,),
)
check(
    "金额是整行的，买 3 件不再乘 3；人点过通过，就算通过",
    one(web, 1, "select app.recalc_orders(array[%s]::bigint[])", (q,)) == 1
    and one(
        web,
        1,
        "select (total_cents, review, version)::text from app.orders where id=%s",
        (q,),
    )
    == "(700,pass,1)",
)
check(
    "没变就不写，版本号不动",
    one(web, 1, "select app.recalc_orders(array[%s]::bigint[])", (q,)) == 0,
)
check(
    "没有下单时间，按首次见到的时间排",
    one(web, 1, "select sort_at=first_seen_at from app.orders where id=%s", (q,)),
)
print("—— 补的：第二组")
ALLOW = {
    ("prepared", "sending"),
    ("prepared", "unknown"),
    ("prepared", "not_sent"),
    ("prepared", "cancelled"),
    ("sending", "prepared"),
    ("sending", "sent"),
    ("sending", "closed"),
    ("sending", "refused"),
    ("sending", "unknown"),
    ("unknown", "sent"),
    ("unknown", "closed"),
    ("unknown", "sending"),
    ("unknown", "unconfirmed"),
    ("sent", "closed"),
}
S9 = [
    "prepared",
    "sending",
    "unknown",
    "sent",
    "closed",
    "refused",
    "unconfirmed",
    "not_sent",
    "cancelled",
]
END = {"closed", "refused", "unconfirmed", "not_sent", "cancelled"}


def put(i, s, posts=None, **k):  # 用管理员把一批摆成某个状态（代替一步步走过去）
    posts = posts if posts is not None else (0 if s in ("prepared", "not_sent", "cancelled") else 1)
    pretend(
        "update app.submissions set state=%s, posts=%s, feed_id=%s, http_status=400, token_hash=sha256('t1'), closed_at=case when %s then now() end, deadline_at=now()+interval '1 day', probe1_at=null, probe2_at=null where id=%s",
        (s, posts, "M1" if s in ("sent", "closed") else None, s in END, i),
    )


wrong = []
for f_ in S9:
    for g_ in S9:
        if f_ == g_ or (f_, g_) in ALLOW:
            continue
        put(b6, f_)
        try:
            to(b6, g_, fact=f"{f_}>{g_}")
            wrong.append((f_, g_))
        except psycopg.Error as e:
            if "不许从" not in str(e):
                wrong.append((f_, g_, str(e)[:40]))
check("状态只许走这 14 条路，其余 58 条都被拒", wrong == [], wrong)
for v in ("null", "500", "200", "401", "403", "408", "429"):
    put(b6, "sending")
    one(
        worker,
        1,
        f"update app.submission_items set receipt='refused' where submission_id={b6} and receipt is null",
    )
    free(b6)
    fails(
        f"回的是 {v}，不能记成“拒收”",
        worker,
        1,
        f"update app.submissions set state='refused', closed_at=now(), http_status={v}, fact='x' where id={b6}",
        want="check constraint",
    )
h6 = boss.execute(f"select content_hash from app.submissions where id={b6}").fetchone()[0]
for s_ in ("sending", "unknown", "sent"):
    put(b6, s_)
    fails(
        f"同样内容的一批还在 {s_}，再装一批，被拒",
        worker,
        1,
        "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',2,1,%s,'f','x')",
        (h6,),
        want="submissions_same",
    )
put(b6, "sending")
to(
    b6,
    "unknown",
    ", probe1_at=now()-interval '50 sec', probe2_at=now(), token_hash=sha256('hacked')",
    "读超时",
)
check(
    "变成不明时，随手填的查询时间和新口令都不算；凭什么那句用完就清空",
    boss.execute(
        f"select probe1_at is null and probe2_at is null and token_hash=sha256('t1') and fact is null from app.submissions where id={b6}"
    ).fetchone()[0],
)
pretend(
    "update app.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b6,),
)
fails(
    "补交时顺手换口令，被拒",
    worker,
    1,
    f"update app.submissions set state='sending', posts=2, token_hash=sha256('new'), fact='补交' where id={b6}",
    want="不许补交",
    token="t1",
)
fails(
    "没到期限的，不能算“确认不了”",
    worker,
    1,
    f"update app.submissions set state='unconfirmed', closed_at=now(), fact='x' where id={b6}",
    want="还没到期限",
)
with Tx(worker, 1) as k:
    s3 = k.execute(
        "insert into app.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,3,'price','feed','price',2,1,'\\x99','f','x') returning id"
    ).fetchone()[0]
    k.execute(
        f"insert into app.submission_items(month,submission_id,seq,team_id,listing_id,sku,want) select month,id,0,1,{l2},'s','{{}}' from app.submissions where id={s3}"
    )
fails(
    "别的店放行了，这家没放行，发不出去", worker, 1, SEND, (b"t", s3, "prepared"), want="没有放行"
)


def later(c, team, sql):
    def f():
        with Tx(c, team) as k:
            k.execute(sql)
            time.sleep(0.5)

    return f


def sendlate(i):
    def f():
        time.sleep(0.15)
        send(i, c=conn("worker"))

    return f


put(b6, "prepared")
e = together(
    later(conn("owner"), None, "update shared.submit_gate set is_open=false"), sendlate(b6)
)
check("正在关总闸时来发的，等它关完再判，发不出去", e[0] is None and "总闸" in (e[1] or ""), e)
owner.execute("update shared.submit_gate set is_open=true")
put(b6, "prepared")
e = together(
    later(
        conn("web"),
        1,
        "update app.submit_switches set is_on=false where shop_id=1 and action='price'",
    ),
    sendlate(b6),
)
check("正在关这家店的开关时来发的，也发不出去", e[0] is None and "没有放行" in (e[1] or ""), e)
one(web, 1, "update app.submit_switches set is_on=true where shop_id=1 and action='price'")
one(web, 1, "update app.submit_switches set daily_cap=10 where shop_id=1 and action='retire'")
pretend("update app.submissions set created_at=now()-interval '3 days' where id=%s", (r1,))
tz = "Pacific/Kiritimati" if time.gmtime().tm_hour >= 10 else "Pacific/Pago_Pago"
w2 = conn("worker")
w2.execute(f"set time zone '{tz}'")
send(r1, c=w2)
check(
    "删除、停用按发出去那天算，按标准时间",
    one(web, 1, "select string_agg(day||':'||used,',') from app.destroy_days where action='retire'")
    == time.strftime("%Y-%m-%d", time.gmtime()) + ":2",
    one(
        web, 1, "select string_agg(day||':'||used,',') from app.destroy_days where action='retire'"
    ),
)
check(
    "采集能领活、能还",
    one(
        col,
        None,
        f"update app.collect_queue set lease=lease+1, worker='m1', ready_at=now()+interval '10 minutes' where batch_id={b9}",
    )
    == 1
    and one(
        col, None, f"delete from app.collect_queue where batch_id={b9} and worker='m1' and lease=1"
    )
    == 1,
)
check(
    "把采到的时间清成空，改不动",
    one(
        col,
        None,
        "update shared.product_offers set seen_at=null where product_id=11 and zip='90001'",
    )
    == 0,
)
a3 = one(
    web,
    1,
    "insert into app.runs(team_id,kind,by_whom,click_id,state) values (1,'price','甲',gen_random_uuid(),'expired') returning id",
)
fails(
    "过期的草稿，改不回去",
    web,
    1,
    "update app.runs set state='queued' where id=%s",
    (a3,),
    want="已经结束",
)
one(web, 1, "update app.listings set replaced_at=now() where sku='BABCDEFGH234'")
check("跟卖的码换掉以后，能发新码", one(web, 1, own, ("BABCDEFGH236",)) == 1)
one(
    web,
    1,
    "update app.listings set dead_at=now(), dead_reason='sku_update_failed' where sku='DABCDEFGH235'",
)
check("接替的码作废以后，能再发一个接替", one(web, 1, H, ("DABCDEFGH237", o1)) == 1)
fails(
    "系统发的码不许有容易看错的字母",
    web,
    1,
    L,
    (1, 1, "ABCDEFGH234O", True, 18, "mint"),
    want="check",
)
w2 = conn("worker")
w2.execute("set time zone 'Asia/Shanghai'")
one(w2, 1, "select shared.add_month('app.collect_log','2028-01-01')")
with Tx(boss) as k:
    k.execute("set local time zone 'UTC'")
    bd = k.execute(
        "select pg_get_expr(relpartbound,oid) from pg_class where relname='collect_log_202801'"
    ).fetchone()[0]
check(
    "机器在别的时区，每月的边界仍是标准时间零点",
    "'2028-01-01 00:00:00+00'" in bd and "'2028-02-01 00:00:00+00'" in bd,
    bd,
)
owner.execute("alter table app.collect_log detach partition app.collect_log_202801")
fails(
    "摘下来的月份，不会自动挂回去",
    worker,
    1,
    "select shared.add_month('app.collect_log','2028-01-01')",
    want="已经摘下来",
)
owner.execute("drop table app.collect_log_202801")
one(
    web,
    1,
    "insert into app.listing_changes(team_id,listing_id,what,seen_by) values (1,%s,'state','pull')",
    (l1,),
)
print("—— 盘点旧系统以后补的：待删清单、报错明细、分仓库存、截图、搜到的商品")
RM = "insert into app.removals(team_id,shop_id,listing_id,action,sources,reason,made_by,state,state_why) values (%s,%s,%s,%s,%s,'断货 15 天','定时',%s,%s) returning id"
sub_ = boss.execute(
    "select id, month from app.submissions where team_id=1 and shop_id=1 order by id limit 1"
).fetchone()
rm1 = one(web, 1, RM, (1, 1, l1, "retire", ["out_of_stock"], "ready", None))
fails(
    "一个商品同时只有一条没了结的待删",
    web,
    1,
    RM,
    (1, 1, l1, "delete", ["person"], "ready", None),
    want="removals_one_open",
)
check(
    "来源累加、停用改成删除，都在同一条上改",
    one(
        web,
        1,
        "update app.removals set action='delete', sources=sources||'{review}' where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "来源写名单外的，被拒",
    web,
    1,
    "update app.removals set sources='{zzz}' where id=%s",
    (rm1,),
    want="check",
)
fails(
    "网页不能把它说成已经发出去",
    web,
    1,
    "update app.removals set state='sent', submission_id=%s, month=%s, sent_at=now() where id=%s",
    (*sub_, rm1),
    want="只有后台能写",
)
fails(
    "没有提交编号，后台也不能说发出去了",
    worker,
    1,
    "update app.removals set state='sent', sent_at=now() where id=%s",
    (rm1,),
    want="check",
)
check(
    "后台写上提交编号就行",
    one(
        worker,
        1,
        "update app.removals set state='sent', submission_id=%s, month=%s, sent_at=now() where id=%s",
        (*sub_, rm1),
    )
    == 1,
)
fails(
    "已经发出去的，网页撤不了",
    web,
    1,
    "update app.removals set state='dropped', state_why='不删了', settled_at=now() where id=%s",
    (rm1,),
    want="只有后台能写",
)
fails(
    "没生效要写原因",
    worker,
    1,
    "update app.removals set state='no_effect', settled_at=now() where id=%s",
    (rm1,),
    want="check",
)
check(
    "发出去没生效、转给人看，占着位子",
    one(
        worker,
        1,
        "update app.removals set state='look', state_why='店里还在' where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "等人看的时候，自动的不会再删它一遍",
    worker,
    1,
    RM,
    (1, 1, l1, "delete", ["gone"], "ready", None),
    want="removals_one_open",
)
fails(
    "记的是哪个商品，以后不能改",
    web,
    1,
    "update app.removals set listing_id=listing_id+1 where id=%s",
    (rm1,),
    want="不能改",
)
check(
    "人撤掉要写原因和时间",
    one(
        web,
        1,
        "update app.removals set state='dropped', state_why='留着', settled_at=now() where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "了结的不能改回来",
    web,
    1,
    "update app.removals set state='ready', settled_at=null where id=%s",
    (rm1,),
    want="已经了结",
)
fails(
    "新的一条不能直接写成已经没了",
    web,
    1,
    "insert into app.removals(team_id,shop_id,listing_id,action,sources,reason,made_by,state,settled_at) values (1,1,%s,'delete','{person}','x','甲','gone',now())",
    (l1,),
    want="只能从",
)
check(
    "了结以后可以另起一条", one(web, 1, RM, (1, 1, l1, "delete", ["person"], "ready", None)) > rm1
)
fails("没有来源的，存不进去", web, 1, RM, (1, 1, l1, "delete", [], "look", "x"), want="check")
fails("待删清单不能删行", web, 1, "delete from app.removals", want="permission denied")
ER = "insert into app.submission_errors(month,submission_id,team_id,seq,code,field,note) values (%s,%s,1,1,'ERR_1','brand','虚构的报错')"
fails("报错明细网页写不了", web, 1, ER, (sub_[1], sub_[0]), want="permission denied")
check("报错明细后台能写", one(worker, 1, ER, (sub_[1], sub_[0])) == 1)
ND = "insert into app.listing_nodes(team_id,listing_id,node,stock) values (1,%s,%s,%s)"
one(web, 1, ND, (l1, "N1", 5))
check("没读到的仓库存空，不存 0", one(web, 1, ND, (l1, "N2", None)) == 1)
fails("同一个仓只有一行", web, 1, ND, (l1, "N1", 6), want="listing_nodes_pkey")
UP = "insert into app.upcs(upc,team_id,state,why) values (%s,1,%s,%s)"
fails(
    "系统发的码里没有字母 U，和旧系统同一套字符",
    web,
    1,
    "insert into app.listings(team_id,shop_id,sku,minted,product_id,source_by) values (1,1,'A2345678923U',true,14,'mint')",
    want="check",
)
fails("首位是 3 的 UPC 不能当空号放进来", web, 1, UP, ("300000000011", "free", None), want="check")
check("首位是 3 的只能登记成作废", one(web, 1, UP, ("300000000011", "burned", "bad_prefix")) == 1)
fails("作废不写原因，被拒", web, 1, UP, ("000000000093", "burned", None), want="check")
fails("占住的号要说清给了哪个商品", web, 1, UP, ("000000000093", "held", None), want="check")
fails(
    "占住的号只写登记、不写店和商品，被拒：登记作废以后就找不回来了",
    web,
    1,
    "insert into app.upcs(upc,team_id,state,listing_id)"
    " select '000000000093',1,'held',id from app.listings where team_id=1 limit 1",
    want="check",
)
UO = "insert into app.upcs(upc,team_id,state,shop_id,product_id) values (%s,1,'held',%s,%s)"
fails("只写了店、没写商品，也算没说清", web, 1, UO, ("000000000093", 1, None), want="check")
fails("占给别的团队的店，被拒", web, 1, UO, ("000000000093", 2, 11), want="foreign key")
check("登记没了的旧号，写明哪家店哪个商品就能占着", one(web, 1, UO, ("000000000093", 1, 11)) == 1)
UK = "insert into app.upcs(upc,team_id,state,shop_id,product_id,own_key) values (%s,1,'held',%s,%s,'自建-1')"
fails("自建的货占号，也要写明是哪家店", web, 1, UK, ("000000000116", None, None), want="check")
fails(
    "作废的号也不能同时说是两样货",
    web,
    1,
    "insert into app.upcs(upc,team_id,state,why,shop_id,product_id,own_key)"
    " values ('000000000116',1,'burned','conflict',1,11,'自建-1')",
    want="check",
)
check("自建的货没有商品编号，写自己的货号就能占着", one(web, 1, UK, ("000000000116", 1, None)) == 1)
LK = "update app.listings set locked_at=now(), locked_by=%s where id=%s"
fails("锁住要写是谁锁的", web, 1, LK, (None, l1), want="check")
check(
    "锁住价和库存，不改“卖不卖”：锁住的照样在卖",
    one(web, 1, LK, ("甲", l1)) == 1
    and one(
        web,
        1,
        "update app.listings set locked_at=null, locked_by=null where id=%s returning want",
        (l1,),
    )
    == one(web, 1, "select want from app.listings where id=%s", (l1,)),
)
fails(
    "沃尔玛给的商品数上限不能填 0，不接新货用规则里的最大在线数",
    web,
    1,
    "update app.shops set setup_limit=0 where id=1",
    want="check",
)
check(
    "新登记的店，缺省不停售",
    one(web, 1, "select bool_or(sell_off) from app.shops") is False,
)
bt_ = one(
    web,
    1,
    "insert into app.collect_batches(team_id,kind,lane,no,needs_shot) values (1,'keyword',1,'C20270103-01',true) returning id",
)
fails(
    "同一个团队的批次号不重复",
    web,
    1,
    "insert into app.collect_batches(team_id,kind,lane,no) values (1,'keyword',1,'C20270103-01')",
    want="collect_batches_team_id_no_key",
)
of_, pr_ = boss.execute(
    "select id, product_id from shared.product_offers where for_team is null order by id limit 1"
).fetchone()
sq_ = one(
    web,
    1,
    "insert into app.collect_searches(team_id,batch_id,kind,query) values (1,%s,'keyword','{}') returning id",
    (bt_,),
)
qq_ = one(
    web,
    1,
    "insert into app.collect_queue(team_id,batch_id,offer_id,need_after) values (1,%s,%s,now()) returning id",
    (bt_, of_),
)
check(
    "两种活的编号不会撞",
    qq_ > sq_
    and boss.execute(
        "select count(*) from app.collect_queue q join app.collect_searches s using (id)"
    ).fetchone()[0]
    == 0,
)
check(
    "搜到的商品由采集接口写",
    one(
        col,
        None,
        "insert into app.collect_found(team_id,search_id,product_id,page_no,rank) values (1,%s,%s,1,1)",
        (sq_, pr_),
    )
    == 1,
)
fails(
    "搜到的商品网页写不了",
    web,
    1,
    "insert into app.collect_found(team_id,search_id,product_id,page_no,rank) values (1,%s,%s,1,1)",
    (sq_, pr_),
    want="permission denied",
)
one(
    web,
    1,
    "insert into app.collect_shots(team_id,batch_id,offer_id) values (1,%s,%s)",
    (bt_, of_),
)
fails(
    "说截图有了，就要有文件",
    col,
    None,
    "update app.collect_shots set state='ready' where batch_id=%s",
    (bt_,),
    want="check",
)
fails(
    "说不会有截图，要写原因",
    col,
    None,
    "update app.collect_shots set state='none' where batch_id=%s",
    (bt_,),
    want="check",
)
check(
    "采集接口交回截图",
    one(
        col,
        None,
        "update app.collect_shots set state='ready', file='shots/202701/1/1.png', seen_at=now(), made_at=now() where batch_id=%s",
        (bt_,),
    )
    == 1,
)
fails(
    "采集接口不能改截图是哪个团队的",
    col,
    None,
    "update app.collect_shots set team_id=2 where batch_id=%s",
    (bt_,),
    want="permission denied",
)
fails(
    "网页删不了截图",
    web,
    1,
    "delete from app.collect_shots where batch_id=%s",
    (bt_,),
    want="permission denied",
)
check(
    "到期的截图后台删得掉，只删得到自己团队的",
    one(worker, 2, "delete from app.collect_shots where batch_id=%s", (bt_,)) == 0
    and one(worker, 1, "delete from app.collect_shots where batch_id=%s", (bt_,)) == 1,
)
one(
    web,
    1,
    "insert into app.collect_shots(team_id,batch_id,offer_id) values (1,%s,%s)",
    (bt_, of_),
)
fails(
    "认不出的只存前 100 个，不把整份坏名单塞进来",
    web,
    1,
    "update app.collect_batches set bad_sample=array_fill('x'::text, array[101]) where id=%s",
    (bt_,),
    want="check",
)
fails(
    "同一个团队里店名重复，被拒",
    web,
    1,
    "insert into app.shops(team_id,name) values (1,'甲店')",
    want="shops_name",
)
nm_ = one(web, 2, "insert into app.shops(team_id,name) values (2,'甲店') returning id")
check(
    "别的团队可以有同名的店；不写平台就是沃尔玛",
    one(web, 2, "select platform from app.shops where id=%s", (nm_,)) == "walmart",
)
owner.execute(
    "create table app.try_audits (team_id bigint not null, line_id bigint not null, foreign key (team_id, line_id) references app.order_lines (team_id, id))"
)
ln_ = one(web, 1, "select min(id) from app.order_lines")
owner.execute("insert into app.try_audits values (1,%s)", (ln_,))
fails(
    "机审结论、采购单指得到订单行，团队写错就指不到",
    owner,
    None,
    "insert into app.try_audits values (2,%s)",
    (ln_,),
    want="foreign key",
)
owner.execute("drop table app.try_audits")
fails(
    "评分写 6 分，被拒",
    col,
    None,
    "insert into shared.product_signals(product_id,rating,seen_at) values (%s,6,now())",
    (pr_,),
    want="check",
)
check(
    "评分和排名采集接口能写，网页能看",
    one(
        col,
        None,
        "insert into shared.product_signals(product_id,rating,reviews,seen_at) values (%s,4.5,10,now())",
        (pr_,),
    )
    == 1
    and one(web, 2, "select reviews from shared.product_signals where product_id=%s", (pr_,)) == 10,
)
fails(
    "操作单写别的团队的店，被拒",
    web,
    2,
    "insert into app.runs(team_id,kind,by_whom,click_id,shop_id) values (2,'x','乙',gen_random_uuid(),1)",
    want="foreign key",
)
tabs = [
    r[0]
    for r in boss.execute(
        "select c.relname from pg_class c join pg_attribute t on t.attrelid=c.oid and attname='team_id' where c.relnamespace='app'::regnamespace and relkind in ('r','p') and not relispartition order by 1"
    ).fetchall()
]
empty = [
    t
    for t in tabs
    if boss.execute(f"select count(*) from app.{t} where team_id=1").fetchone()[0] == 0
]
leak = [t for t in tabs if one(web, 2, f"select count(*) from app.{t} where team_id=1") > 0]
blind = [t for t in tabs if one(web, 1, f"select count(*) from app.{t} where team_id=1") == 0]
with Tx(web, all_=True) as k:
    noall = [
        t
        for t in tabs
        if k.execute(f"select count(*) from app.{t} where team_id=1").fetchone()[0] == 0
    ]
check(
    f"{len(tabs)} 张团队表逐张试：甲有数据，甲看得到，看全部看得到，乙一行都看不到",
    (empty, leak, blind, noall) == ([], [], [], [])
    and one(web, 2, "select count(*) from app.teams") == 1,
    (empty, leak, blind, noall),
)
print("—— 补的：对着目录查（规则原文、授权）")
with Tx(boss) as k:
    w = "(team_id = ( SELECT app.current_team() AS current_team))"
    r1_ = k.execute(
        "select string_agg(tablename||'.'||policyname,', ') from pg_policies where schemaname='app' and tablename<>'teams' and ((policyname='one_team' and (qual<>%s or with_check is distinct from qual or roles<>'{eqe_g_team}')) or (policyname='all_teams' and (cmd<>'SELECT' or roles<>'{eqe_g_all}')) or policyname not in ('one_team','all_teams','collector'))",
        (w,),
    ).fetchone()[0]
    r2_ = k.execute(
        "select string_agg(relname,', ') from pg_class c where relnamespace='app'::regnamespace and relkind in ('r','p') and not relispartition and (select count(*) from pg_policies where schemaname='app' and tablename=relname and policyname in ('one_team','all_teams'))<>2"
    ).fetchone()[0]
    tq = k.execute(
        "select qual from pg_policies where schemaname='app' and tablename='teams' and policyname='one_team'"
    ).fetchone()[0]
    got_ = set(
        k.execute("""select c.relname||' '||g.rolname||' '||lower(a.privilege_type) from pg_class c, aclexplode(c.relacl) a join pg_roles g on g.oid=a.grantee where c.relnamespace in ('app'::regnamespace,'shared'::regnamespace) and relkind in ('r','p') and not relispartition and g.rolname like 'eqe\\_g\\_%%' and a.privilege_type<>'SELECT'
      union select c.relname||'('||t.attname||') '||g.rolname||' '||lower(a.privilege_type) from pg_class c join pg_attribute t on t.attrelid=c.oid, aclexplode(t.attacl) a join pg_roles g on g.oid=a.grantee where c.relnamespace in ('app'::regnamespace,'shared'::regnamespace) and not relispartition""").fetchall()
    )
    sel_ = k.execute(
        "select string_agg(c.relname||' '||g.rolname,', ' order by 1) from pg_class c, aclexplode(c.relacl) a join pg_roles g on g.oid=a.grantee where c.relnamespace in ('app'::regnamespace,'shared'::regnamespace) and relkind in ('r','p') and not relispartition and a.privilege_type='SELECT' and ((c.relname in ('product_search') ) or (c.relname in ('offer_touched','collect_rejects') and g.rolname='eqe_g_team') or (g.rolname='eqe_g_collect' and c.relname in ('teams','shops','team_products','list_counts','collect_log','listings','listing_changes','upcs','orders','order_lines','runs','run_items','submit_switches','submissions','submission_items','submission_events','pending_changes','destroy_days','submit_gate')))"
    ).fetchone()[0]
WANT_ = """shops eqe_g_team insert update|team_products eqe_g_team insert update delete|list_counts eqe_g_team insert update delete|collect_batches eqe_g_team insert update|collect_queue eqe_g_team insert update delete|collect_queue eqe_g_collect delete|collect_log eqe_g_collect insert|collect_log eqe_g_worker insert|collect_searches eqe_g_team insert update delete|collect_searches(state,found,pages_done,truncated,ready_at,lease,tries,worker,reason) eqe_g_collect update|variant_groups eqe_g_team insert|platform_holds eqe_g_worker insert update|listings eqe_g_team insert update|listing_changes eqe_g_team insert|upcs eqe_g_team insert update|orders eqe_g_team insert update|order_lines eqe_g_team insert update|runs eqe_g_team insert update|run_items eqe_g_team insert update|submit_switches eqe_g_team insert update|pending_changes eqe_g_team insert update delete|submissions eqe_g_worker insert|submission_items eqe_g_worker insert|products eqe_g_collect insert update|product_details eqe_g_collect insert update|product_offers eqe_g_collect insert update|offer_obs eqe_g_collect insert|collect_rejects eqe_g_collect insert|offer_touched eqe_g_worker delete|offer_touched(product_id) eqe_g_worker update|products(source,site,asin) eqe_g_team insert|product_offers(product_id,zip,for_team) eqe_g_team insert|collect_batches(state,n_reused,n_got,n_partial,n_missing,n_failed,finished_at) eqe_g_collect update|collect_queue(ready_at,lease,tries,worker,reason) eqe_g_collect update|submissions(state,fact,posts,token_hash,probe1_at,probe2_at,http_status,feed_id,deadline_at,not_before,closed_at) eqe_g_worker update|submission_items(receipt,receipt_note,receipt_at,error_code,raw_status,effect,effect_at) eqe_g_worker update|submission_errors eqe_g_worker insert|listing_nodes eqe_g_team insert update delete|removals eqe_g_team insert update|collect_found eqe_g_collect insert|collect_shots eqe_g_team insert update|collect_shots eqe_g_worker delete|collect_shots(state,reason,seen_at,file,bytes,made_at) eqe_g_collect update|product_signals eqe_g_collect insert update|rank_roots eqe_g_collect insert"""
want_ = set()
for x in WANT_.split("|"):
    tb, g, *ps = x.split()
    cols = tb[tb.index("(") + 1 : -1].split(",") if "(" in tb else [""]
    tb = tb.split("(")[0]
    want_ |= {f"{tb}{'(' + c_ + ')' if c_ else ''} {g} {p_}" for c_ in cols for p_ in ps}
got_ = {x[0] for x in got_}
check(
    "每张团队表的隔离规则，原文一字不差，两条都在",
    r1_ is None and r2_ is None and tq == "(id = ( SELECT app.current_team() AS current_team))",
    (r1_, r2_, tq),
)
check(
    "谁能写哪张表哪一列，和清单一字不差",
    got_ == want_,
    (sorted(got_ - want_)[:6], sorted(want_ - got_)[:6]),
)
check("不该看的表看不到", sel_ is None, sel_)
with Tx(boss) as k:
    pm = k.execute(
        "select count(*) filter (where not c.relrowsecurity), min(pg_get_expr(c.relpartbound,c.oid)) filter (where c.relname like 'collect\\_log%%'), (select min(n) from (select count(*) n from pg_inherits i join pg_class pc on pc.oid=i.inhparent where pc.relkind='p' and pc.relnamespace in ('app'::regnamespace,'shared'::regnamespace) group by inhparent) y) from pg_class c where c.relispartition and c.relkind='r' and c.relnamespace in ('app'::regnamespace,'shared'::regnamespace)"
    ).fetchone()
check("每个月的小表都开了隔离，前两个月后三个月都有", pm[0] == 0 and pm[2] == 6, pm)
print("—— 补的：取值不在名单里的，存不进去")
VAL = """app.teams.name=;app.shops.name=;app.shops.platform=zzz;app.shops.status=zzz;shared.products.source=zzz;shared.product_offers.stock_state=zzz;shared.product_offers.channel=zzz;shared.offer_obs.outcome=zzz;app.collect_batches.kind=zzz;app.collect_batches.lane=9;app.collect_batches.state=zzz;app.collect_log.outcome=zzz;app.collect_searches.kind=zzz;app.collect_searches.state=zzz;app.collect_batches.zip=12;app.collect_batches.expand_variants=5;app.collect_shots.state=zzz;app.removals.action=zzz;app.removals.state=zzz;app.team_products.state=zzz;app.upcs.why=zzz;app.listings.source_kind=zzz;app.listings.sku=;app.listings.want=zzz;app.listings.seen_state=zzz;app.listings.source_by=zzz;app.listings.dead_reason=zzz;app.upcs.state=zzz;app.order_lines.verdict=zzz;app.order_lines.decision=zzz;app.runs.state=zzz;app.run_items.state=zzz;app.submit_switches.action=zzz;app.submissions.action=zzz;app.submissions.channel=zzz;app.submissions.state=zzz;app.submissions.item_count=0;app.submissions.posts=3;app.submission_items.receipt=zzz;app.submission_items.effect=zzz;app.destroy_days.used=-1;shared.submit_gate.only_row=false"""
miss = []
for v in VAL.split(";"):
    left, val = v.split("=")
    tb, cn = left.rsplit(".", 1)
    try:
        with boss.transaction():
            boss.execute(
                "set local session_replication_role=replica"
            )  # 只试检查约束，不让触发器先拦
            n = boss.execute(
                f"update {tb} set {cn}=%s{', dead_at=now()' if cn == 'dead_reason' else ''} where ctid=(select min(ctid) from {tb}) and tableoid=(select min(tableoid::oid) from {tb})",
                (val,),
            ).rowcount
            miss.append((v, n))
            raise psycopg.Rollback()
    except psycopg.Error as e:
        if "check constraint" not in str(e):
            miss.append((v, str(e)[:60]))
check("每一列写进不在名单里的值，都被拒", miss == [], miss)
for n, s in (
    ("商品库", "insert into app.team_products(team_id,own_key) values (99,'X')"),
    (
        "标签数字",
        "insert into app.list_counts(team_id,list,tab,n,counted_at) values (99,'p','a',1,now())",
    ),
    ("采集批次", "insert into app.collect_batches(team_id,kind,lane) values (99,'upload',1)"),
    ("UPC", "insert into app.upcs(upc,team_id) values ('000000000031',99)"),
    (
        "操作单",
        "insert into app.runs(team_id,kind,by_whom,click_id) values (99,'x','x',gen_random_uuid())",
    ),
    ("店铺", "insert into app.shops(team_id,platform,name) values (99,'walmart','x')"),
):
    fails(f"团队编号写错成没有的团队（{n}），被拒", web, 99, s, want=F)
odd = []
for s_ in ("prepared", "not_sent", "cancelled"):
    try:
        with boss.transaction():
            boss.execute("set local session_replication_role=replica")
            boss.execute(
                f"update app.submissions set state='{s_}', posts=1, closed_at=case when '{s_}'<>'prepared' then now() end where id={b6}"
            )
            odd.append(s_)
            raise psycopg.Rollback()
    except psycopg.Error as e:
        if "check constraint" not in str(e):
            odd.append(str(e)[:50])
check("可能到过平台的，永远不能写成没发、撤销、准备提交（第二道保险）", odd == [], odd)
print(f"\n共 {ok + bad} 条，过 {ok}，没过 {bad}")
sys.exit(bad > 0)
