"""模块 listings：SKU 登记簿、同款组号、UPC、分仓库存。

登记的行由后台加、由后台改；网页只改人定的那几列，放在最前面试。
"""
# ruff: noqa: E501

import psycopg

from tests.schema.harness import (
    Tx,
    bad_values,
    boss,
    check,
    conn,
    done,
    fails,
    isolated,
    one,
    owner,
    products,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
products(20)

# ===== 发码、作废、改码 =====
L = "insert into listings.listings(team_id,shop_id,sku,minted,product_id,source_by) values (%s,%s,%s,%s,%s,%s) returning id"
l1 = one(worker, 1, L, (1, 1, "ABCDEFGH2345", True, 1, "mint"))
fails(
    "同一家店同一货源，发第二个活码被拒",
    worker,
    1,
    L,
    (1, 1, "ABCDEFGH2346", True, 1, "mint"),
    want="listings_one_live",
)
fails(
    "同一个码用在另一家店，被拒",
    worker,
    1,
    L,
    (1, 3, "ABCDEFGH2345", True, 2, "mint"),
    want="listings_minted",
)
l2 = one(worker, 1, L, (1, 1, "B000000003", False, 3, "legacy"))
check(
    "拉商品先建的行，同步时能改成系统发的码",
    one(
        worker,
        1,
        "update listings.listings set source_by='legacy', minted=false where id=%s",
        (l2,),
    )
    == 1,
)
l3 = one(
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku) values (1,1,'ABCDEFGH2377') returning id",
)
check(
    "不知道货源的行，登记簿同步能补上货源和码",
    one(
        worker,
        1,
        "update listings.listings set minted=true, product_id=4, source_by='legacy' where id=%s",
        (l3,),
    )
    == 1,
)
one(
    worker,
    1,
    "update listings.listings set dead_at=now(), dead_reason='delete_verified' where id=%s",
    (l1,),
)
fails(
    "作废的码复活，被拒",
    worker,
    1,
    "update listings.listings set dead_at=null, dead_reason=null where id=%s",
    (l1,),
    want="不能复活",
)
check("旧码作废以后，能发新码", one(worker, 1, L, (1, 1, "ABCDEFGH2347", True, 1, "mint")) > 0)
fails(
    "登记的行，后台也删不掉",
    worker,
    1,
    "delete from listings.listings where id=%s",
    (l1,),
    want="permission denied",
)
fails(
    "改 SKU 名字，被拒",
    worker,
    1,
    "update listings.listings set sku='X' where id=%s",
    (l2,),
    want="不能改名",
)
own = "insert into listings.listings(team_id,shop_id,sku,minted,own_key,source_by) values (1,1,%s,true,'00012345678905','mint')"
one(worker, 1, own, ("BABCDEFGH234",))
fails(
    "跟卖和自建的货，同一家店也只有一个活码",
    worker,
    1,
    own,
    ("BABCDEFGH235",),
    want="listings_one_live_own",
)
fails(
    "自己发的码说不出货源，被拒",
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,minted,source_by) values (1,1,'CABCDEFGH234',true,'mint')",
    want="check",
)
fails(
    "12 位纯数字不算系统发的码",
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,minted,product_id,source_by) values (1,1,'234567892345',true,15,'mint')",
    want="check",
)
o1 = one(worker, 1, L, (1, 1, "DABCDEFGH234", True, 16, "mint"))
one(worker, 1, "update listings.listings set replaced_at=now() where id=%s", (o1,))
H = "insert into listings.listings(team_id,shop_id,sku,minted,product_id,source_by,replaces_id) values (1,1,%s,true,16,'mint',%s)"
check("先标旧码再发新码，改码走得通", one(worker, 1, H, ("DABCDEFGH235", o1)) == 1)
fails(
    "同一个旧码，不能有两个接替的",
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,minted,product_id,source_by,replaces_id) values (1,1,'DABCDEFGH236',true,17,'mint',%s)",
    (o1,),
    want="listings_one_heir",
)
one(worker, 1, "update listings.listings set replaced_at=now() where sku='BABCDEFGH234'")
check("跟卖的码换掉以后，能发新码", one(worker, 1, own, ("BABCDEFGH236",)) == 1)
HEIR = "insert into listings.listings(team_id,shop_id,sku,replaces_id) values (1,%s,%s,%s)"
a3 = one(worker, 1, "insert into listings.listings(team_id,shop_id,sku) values (1,3,'S3') returning id")  # fmt: skip
fails(
    "接替的是别家店的码，被拒：换码只在同一家店里换",
    worker,
    1,
    HEIR,
    (1, "S3-new", a3),
    want="violates foreign key",
)
check("那家店自己换这个码，走得通", one(worker, 1, HEIR, (3, "S3-new", a3)) == 1)
one(
    worker,
    1,
    "update listings.listings set dead_at=now(), dead_reason='sku_update_failed' where sku='DABCDEFGH235'",
)
check("接替的码作废以后，能再发一个接替", one(worker, 1, H, ("DABCDEFGH237", o1)) == 1)
fails(
    "系统发的码不许有容易看错的字母",
    worker,
    1,
    L,
    (1, 1, "ABCDEFGH234O", True, 18, "mint"),
    want="check",
)
fails(
    "系统发的码里没有字母 U，和旧系统同一套字符",
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,minted,product_id,source_by) values (1,1,'A2345678923U',true,14,'mint')",
    want="check",
)
fails(
    "系统发的码改成不是，被拒",
    worker,
    1,
    "update listings.listings set minted=false where id=%s",
    (l3,),
    want="不能改成不是",
)
fails(
    "登记的行换店，被拒",
    worker,
    1,
    "update listings.listings set shop_id=3 where id=%s",
    (l2,),
    want="不能换店",
)
fails(
    "建表账号也删不掉登记",
    owner,
    None,
    "delete from listings.listings where id=%s",
    (l1,),
    want="登记永不删除",
)
fails(
    "作废不写原因，被拒",
    worker,
    1,
    "update listings.listings set dead_at=now() where id=%s",
    (l3,),
    want="check",
)

# ===== 店换团队 =====
s4 = one(
    web,
    1,
    "insert into shops.shops(team_id,platform,name,external_id,status) values (1,'walmart','甲三店','W4','closed') returning id",
)
m1 = one(worker, 1, L, (1, s4, "MABCDEFGH234", True, 18, "legacy"))
MU = "insert into listings.upcs(upc,team_id,state,shop_id,listing_id,product_id) values (%s,1,%s,%s,%s,%s)"
one(worker, 1, MU, ("000000000109", "used", s4, m1, 18))
one(worker, 1, MU, ("000000000130", "held", s4, None, 19))  # 领了号还没上架的，没有登记
VG = "insert into listings.variant_groups(shop_id,family_key,team_id,group_code) values (%s,%s,%s,%s)"
one(worker, 1, VG, (s4, "B0PARENT18", 1, "GABCDEFGH255"))
s5 = one(
    web,
    2,
    "insert into shops.shops(team_id,platform,name,external_id) values (2,'walmart','换过来的店','W4') returning id",
)
fails(
    "店没换走，别的团队用不了它的码",
    worker,
    2,
    L,
    (2, s5, "MABCDEFGH234", True, 18, "legacy"),
    want="listings_minted",
)
# erp shop move-team 做的四样，建表账号，一个事务
with Tx(owner) as k:
    k.execute("update listings.listings set moved_at=now() where shop_id=%s", (s4,))
    m2 = k.execute(L, (2, s5, "MABCDEFGH234", True, 18, "legacy")).fetchone()[0]
    k.execute(
        "insert into listings.variant_groups(shop_id,family_key,team_id,group_code) select %s, family_key, 2, group_code from listings.variant_groups where shop_id=%s",
        (s5, s4),
    )
    k.execute(
        "update listings.upcs u set team_id=2, shop_id=%(new)s, listing_id=(select n.id from listings.listings o join listings.listings n on n.shop_id=%(new)s and n.sku=o.sku where o.id=u.listing_id) where u.shop_id=%(old)s",
        {"new": s5, "old": s4},
    )
check(
    "店换到别的团队，码、同款组号、用掉和占着的 UPC 都跟着店走：新团队按“这家店的这个商品”找得到原号",
    rows(web, 2, "select upc, state, product_id, listing_id from listings.upcs where shop_id=%s order by 1", (s5,))
    == [("000000000109", "used", 18, m2), ("000000000130", "held", 19, None)]
    and one(web, 2, "select group_code from listings.variant_groups where shop_id=%s", (s5,)) == "GABCDEFGH255"
    and rows(web, 1, "select upc from listings.upcs where shop_id=%s", (s4,)) == [],
)  # fmt: skip
fails(
    "换走的登记，不能在这边接着用",
    worker,
    1,
    "update listings.listings set moved_at=null where id=%s",
    (m1,),
    want="换走的店",
)

# ===== 同款组号 =====
one(worker, 1, VG, (1, "B0PARENT01", 1, "GABCDEFGH234"))
fails(
    "同一族商品，不能有第二个组号",
    worker,
    1,
    VG,
    (1, "B0PARENT01", 1, "GABCDEFGH235"),
    want="variant_groups_pkey",
)
fails(
    "同款组号发出去就不能变，网页放不进来",
    web,
    1,
    VG,
    (1, "B0PARENT02", 1, "GABCDEFGH236"),
    want="permission denied",
)
r = []


def mint(c, i):
    try:
        r.append(one(c, 1, L, (1, 1, f"ABCDEFGH24{i}5", True, 7, "mint")))
    except psycopg.Error as e:
        r.append(str(e)[:40])


together(*[lambda i=i: mint(conn("worker"), i) for i in range(2, 8)])
check("同一件货六个后台同时发码，只发出一个", sum(isinstance(x, int) for x in r) == 1, r)


def receipts(ids, col_):
    def f():
        for _ in range(8):
            with Tx(conn("worker"), 1) as k:
                k.execute("select listings.lock_listings(%s)", (ids,))
                [k.execute(f"update listings.listings set {col_}=1 where id=%s", (i,)) for i in ids]

    return f


ls = [
    x[0]
    for x in boss.execute(
        "select id from listings.listings where team_id=1 order by id limit 12"
    ).fetchall()
]
e = together(receipts(ls, "set_price_cents"), receipts(ls[::-1], "set_stock"))
check("改价和改库存同时收回执，不会互相等死", e == [None, None], e)

# ===== 团队之间不能串，不许重复 =====
F = "violates foreign key"
for n, c, sql in (
    (
        "在线商品挂到别人的店",
        2,
        "insert into listings.listings(team_id,shop_id,sku) values (2,1,'X1')",
    ),
    (
        "新码指着别人的旧码",
        2,
        f"insert into listings.listings(team_id,shop_id,sku,replaces_id) values (2,2,'X2',{l1})",
    ),
    (
        "变化记录挂到别人的商品",
        2,
        f"insert into listings.listing_changes(team_id,listing_id,what,seen_by) values (2,{l1},'state','pull')",
    ),
    (
        "UPC 挂到别人的商品",
        2,
        f"insert into listings.upcs(upc,team_id,state,shop_id,listing_id) values ('000000000017',2,'used',2,{l1})",
    ),
    (
        "UPC 写的店，和那条登记不是同一家",
        1,
        f"insert into listings.upcs(upc,team_id,state,shop_id,listing_id) values ('000000000017',1,'used',3,{l1})",
    ),
    (
        "分仓库存挂到别人的商品",
        2,
        f"insert into listings.listing_nodes(team_id,listing_id,node) values (2,{l1},'N')",
    ),
    (
        "同款组挂到别人的店",
        2,
        "insert into listings.variant_groups(shop_id,family_key,team_id,group_code) values (1,'x',2,'x')",
    ),
    (
        "指着没有的商品（在线商品）",
        2,
        "insert into listings.listings(team_id,shop_id,sku,product_id) values (2,2,'X3',99999999)",
    ),
    (
        "团队编号写错成没有的团队（UPC）",
        99,
        "insert into listings.upcs(upc,team_id) values ('000000000031',99)",
    ),
):
    fails(n + "，被拒", worker, c, sql, want=F)
fails(
    "UPC 写了是哪条登记、没写哪家店，被拒：少写一格就查不了对不对得上",
    worker,
    1,
    f"insert into listings.upcs(upc,team_id,state,listing_id) values ('000000000017',1,'used',{l1})",
    want="check",
)
one(
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,first_seen_at) values (1,1,'DUP-1',now())",
)
fails(
    "同一家店同一个 SKU 登记两行，被拒",
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku) values (1,1,'DUP-1')",
    want="listings_shop_id_sku_key",
)

# ===== 分仓库存、锁住 =====
ND = "insert into listings.listing_nodes(team_id,listing_id,node,stock) values (1,%s,%s,%s)"
one(worker, 1, ND, (l1, "N1", 5))
check("没读到的仓库存空，不存 0", one(worker, 1, ND, (l1, "N2", None)) == 1)
fails("分仓库存是平台说的，网页写不了", web, 1, ND, (l1, "N3", 5), want="permission denied")
fails("同一个仓只有一行", worker, 1, ND, (l1, "N1", 6), want="listing_nodes_pkey")
LK = "update listings.listings set locked_at=now(), locked_by=%s where id=%s"
fails("锁住要写是谁锁的", web, 1, LK, (None, l1), want="check")
check(
    "锁住价和库存，不改“卖不卖”：锁住的照样在卖",
    one(web, 1, LK, ("甲", l1)) == 1
    and one(
        web,
        1,
        "update listings.listings set locked_at=null, locked_by=null where id=%s returning want",
        (l1,),
    )
    == one(web, 1, "select want from listings.listings where id=%s", (l1,)),
)
LOCKED = "select locked from listings.pub_listings where id=%s"
UNTIL = "update listings.listings set locked_at=now()-interval '8 days', locked_by='甲', locked_until=now()+%s*interval '1 day' where id=%s"
one(web, 1, UNTIL, (1, l1))
still = one(web, 1, LOCKED, (l1,))
one(web, 1, UNTIL, (-1, l1))
check(
    "锁 7 天，到点了自己就算放开，不用谁来清",
    still is True and one(web, 1, LOCKED, (l1,)) is False,
)
one(web, 1, "update listings.listings set locked_until=null where id=%s", (l1,))
check("不写到哪天的，一直锁到人放开", one(web, 1, LOCKED, (l1,)) is True)
fails(
    "没锁却写锁到哪天，被拒",
    web,
    1,
    "update listings.listings set locked_at=null, locked_by=null, locked_until=now() where id=%s",
    (l1,),
    want="check",
)
one(web, 1, "update listings.listings set locked_at=null, locked_by=null where id=%s", (l1,))
one(
    worker,
    1,
    "insert into listings.listing_changes(team_id,listing_id,what,seen_by) values (1,%s,'state','pull')",
    (l1,),
)

# ===== UPC =====
one(web, 1, "insert into listings.upcs(upc,team_id) values ('000000000024',1)")
fails(
    "一个 UPC 归两个团队，被拒",
    web,
    2,
    "insert into listings.upcs(upc,team_id) values ('000000000024',2)",
    want="upcs_pkey",
)
for c in (web, worker):
    fails(
        "UPC 谁都不删，网页和后台一样", c, 1, "delete from listings.upcs", want="permission denied"
    )
fails(
    "UPC 不是 12 位数字，存不进去",
    web,
    1,
    "insert into listings.upcs(upc,team_id) values ('12345',1)",
    want="upcs_upc_check",
)
UP = "insert into listings.upcs(upc,team_id,state,why) values (%s,1,%s,%s)"
fails(
    "首位是 3 的 UPC 不能当空号放进来", worker, 1, UP, ("300000000011", "free", None), want="check"
)
check(
    "首位是 3 的只能登记成作废", one(worker, 1, UP, ("300000000011", "burned", "bad_prefix")) == 1
)
fails("作废不写原因，被拒", worker, 1, UP, ("000000000093", "burned", None), want="check")
fails("占住的号要说清给了哪个商品", worker, 1, UP, ("000000000093", "held", None), want="check")
fails(
    "占住的号只写登记、不写店和商品，被拒：登记作废以后就找不回来了",
    worker,
    1,
    "insert into listings.upcs(upc,team_id,state,listing_id)"
    " select '000000000093',1,'held',id from listings.listings where team_id=1 limit 1",
    want="check",
)
UO = "insert into listings.upcs(upc,team_id,state,shop_id,product_id) values (%s,1,'held',%s,%s)"
fails("只写了店、没写商品，也算没说清", worker, 1, UO, ("000000000093", 1, None), want="check")
fails("占给别的团队的店，被拒", worker, 1, UO, ("000000000093", 2, 11), want="foreign key")
check(
    "登记没了的旧号，写明哪家店哪个商品就能占着", one(worker, 1, UO, ("000000000093", 1, 11)) == 1
)
UK = "insert into listings.upcs(upc,team_id,state,shop_id,product_id,own_key) values (%s,1,'held',%s,%s,'自建-1')"
fails("自建的货占号，也要写明是哪家店", worker, 1, UK, ("000000000116", None, None), want="check")
fails(
    "作废的号也不能同时说是两样货",
    worker,
    1,
    "insert into listings.upcs(upc,team_id,state,why,shop_id,product_id,own_key)"
    " values ('000000000116',1,'burned','conflict',1,11,'自建-1')",
    want="check",
)
check(
    "自建的货没有商品编号，写自己的货号就能占着", one(worker, 1, UK, ("000000000116", 1, None)) == 1
)
# 网页只做两件事：放新号进来，把空号标成不要
U = "update listings.upcs set {} where upc=%s"
OFF = U.format("state='burned', why='unwanted'")
NEW = "insert into listings.upcs(upc,team_id) values (%s,1)"
FREE, HELD, USED = "000000000048", "000000000093", "000000000055"
one(web, 1, NEW, (FREE,))
fails(
    "网页放新号，不能一放进来就说占着",
    web,
    1,
    UO,
    ("000000000062", 1, 11),
    want="permission denied",
)
fails(
    "也不能一放进来就是作废的",
    web,
    1,
    UP,
    ("000000000062", "burned", "conflict"),
    want="permission denied",
)
for what, sql in (
    ("自己说占住了", "state='held'"),
    ("说成撞库作废", "state='burned', why='conflict'"),
    ("只动一动别的，不标不要", "at=now()"),
):
    fails(f"空号，网页不能{what}", web, 1, U.format(sql), (FREE,), want="只能把没用过的号标成不要")
fails("网页不能把号领给哪家店", web, 1, U.format("shop_id=1"), (FREE,), want="permission denied")
fails("占住的号，网页标不了不要", web, 1, OFF, (HELD,), want="只能把没用过的号标成不要")
check(
    "没用过的号，网页能标成不要",
    one(web, 1, OFF, (FREE,)) == 1
    and rows(web, 1, "select state, why, shop_id from listings.upcs where upc=%s", (FREE,)) == [("burned", "unwanted", None)],
)  # fmt: skip
# 用过的回不去，建表账号也一样；换主只拦网页和后台
one(
    worker,
    1,
    "insert into listings.upcs(upc,team_id,state,shop_id,listing_id) values (%s,1,'used',1,%s)",
    (USED, l1),
)
KEPT = "给过别的店或者别的商品"
for who, c, team in (("网页", web, 1), ("后台", worker, 1), ("建表账号", owner, None)):
    for what, upc, sql in (
        ("用掉的号改回没用过", USED, "state='free'"),
        ("用掉的号先改成占着，再还回去", USED, "state='held', product_id=1"),
        ("作废的号改回没用过", FREE, "state='free', why=null"),
        ("作废的号又拿去用", FREE, "state='used', why=null"),
    ):
        want = "permission denied" if c is web and "product_id" in sql else "不能改回没用过"
        fails(f"{who}不能把{what}", c, team, U.format(sql), (upc,), want=want)
    fails(f"{who}不能改号本身", c, team, U.format("upc='000000000079'"), (USED,), want="permission denied" if c is web else "号本身也不能改")  # fmt: skip
for what, sql in (
    ("换店", "shop_id=3"),
    ("换商品", "product_id=12"),
    ("改成自建的货", "product_id=null, own_key='自建-2'"),
    ("标成用掉的同时换商品", "state='used', product_id=12"),
):
    fails(f"占住的号，后台不能{what}", worker, 1, U.format(sql), (HELD,), want=KEPT)
fails("占给自建货的号，后台不能换成另一个货号", worker, 1, U.format("own_key='自建-2'"), ("000000000116",), want=KEPT)  # fmt: skip
check(
    "原来没写是哪个商品的能补上；补了就不能再换、不能抹掉",
    one(worker, 1, U.format("product_id=1"), (USED,)) == 1,
)
for what, sql in (("换", "product_id=2"), ("抹掉", "product_id=null")):
    fails(f"用掉的号，补上的商品不能{what}", worker, 1, U.format(sql), (USED,), want=KEPT)
check(
    "换 SKU 不换号：还是这家店的，能指到新的那条登记",
    one(worker, 1, U.format("listing_id=%s"), (l2, USED)) == 1,
)
check(
    "搬旧数据用建表账号：空号改成占着、占着改成用掉，每小时重跑一遍都写得进",
    one(owner, None, "insert into listings.upcs(upc,team_id) values ('000000000086',1)") == 1
    and [
        one(owner, None, U.format(x), ("000000000086",))
        for x in ("state='held', shop_id=1, product_id=5", "state='used'", "state='used'")
    ]
    == [1, 1, 1],
)
SYNC = "insert into listings.upcs(upc,team_id,state,shop_id,product_id) values ('000000000123',1,%s,%s,%s) on conflict (upc) do update set state=excluded.state, shop_id=excluded.shop_id, product_id=excluded.product_id"
check(
    "两次同步之间，旧系统把占住的号还回去、又领给别的店别的商品：建表账号照旧库直接改主，不卡在这一个号上",
    [one(owner, None, SYNC, x) for x in (("held", 1, 1), ("used", 3, 2), ("used", 3, 2))]
    == [1, 1, 1]
    and rows(
        web, 1, "select state, shop_id, product_id from listings.upcs where upc='000000000123'"
    )
    == [("used", 3, 2)],
)
check("用掉的能作废，店和商品留着", one(worker, 1, U.format("state='burned', why='deleted'"), (USED,)) == 1)  # fmt: skip
fails("作废以后也不能换商品", worker, 1, U.format("product_id=2"), (USED,), want=KEPT)
check(
    "占住的确认没用上，后台能还回去，再领给别的店别的商品",
    one(worker, 1, U.format("state='free', shop_id=null, product_id=null"), (HELD,)) == 1
    and one(worker, 1, U.format("state='held', shop_id=3, product_id=12"), (HELD,)) == 1,
)

# ===== 别的平台 =====
eb = one(
    web,
    1,
    "insert into shops.shops(team_id,platform,name,external_id,status) values (1,'ebay','甲的易贝店','E1','active') returning id",
)
e1 = one(
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku,item_id,seen_state) values (1,%s,'EB-1','110000000001','live') returning id",
    (eb,),
)
owner.execute(
    "create table listings.ebay_details (team_id bigint not null, listing_id bigint primary key, format text, foreign key (team_id, listing_id) references listings.listings (team_id, id))"
)
owner.execute("insert into listings.ebay_details values (1,%s,'fixed')", (e1,))
fails(
    "eBay 的商品登记在同一张表；它自己才有的列另放一张，团队写错就指不到",
    owner,
    None,
    "insert into listings.ebay_details values (2,%s,'fixed')",
    (e1 - 1,),
    want=F,
)
owner.execute("drop table listings.ebay_details")
check(
    "公开视图里两个平台的都有，别的团队的没有",
    one(web, 1, "select count(*) from listings.pub_listings where id in (%s,%s)", (e1, l1)) == 2
    and rows(web, 2, "select distinct team_id from listings.pub_listings") == [(2,)],
)

# ===== 30 天卖了几件 =====
SOLD = "select listings.put_sold(%s::bigint[],%s::integer[])"
other = one(web, 2, "select min(id) from listings.listings where team_id=2")
check(
    "刚登记的，30 天卖几件是空，不是 0",
    rows(web, 1, "select distinct sold_30 from listings.pub_listings") == [(None,)],
)
check(
    "30 天卖几件从一个函数进来，没卖过的写 0；没变的不写；别的团队的不动",
    one(worker, 1, SOLD, ([e1, l1, other], [3, 0, 9])) == 2
    and one(worker, 1, SOLD, ([e1, l1], [3, 1])) == 1
    and rows(
        web, 1, "select sold_30 from listings.listings where id in (%s,%s) order by id", (l1, e1)
    )
    == [(1,), (3,)]
    and one(web, 2, "select sold_30 from listings.listings where id=%s", (other,)) is None,
)
fails("编号和件数个数对不上，被拒", worker, 1, SOLD, ([e1, l1], [3]), want="个数不一样")
fails("网页调不了这个函数", web, 1, SOLD, ([e1], [3]), want="permission denied")

# ===== 网页只能改人定的 =====
for what, sql in (
    ("30 天卖了几件", "sold_30=999"),
    ("平台说的状态", "seen_state='live'"),
    ("平台上的价", "price_cents=1"),
    ("平台给的不在架原因", "problem_codes='{x}'"),
    ("平台收下的价", "set_price_cents=1"),
    ("是不是系统发的码", "minted=true"),
    ("码作废了没有", "dead_at=now(), dead_reason='delete_verified'"),
):
    fails(
        f"网页改{what}，被拒",
        web,
        1,
        f"update listings.listings set {sql} where id={l1}",
        want="permission denied",
    )
fails(
    "网页自己加一行登记，被拒",
    web,
    1,
    "insert into listings.listings(team_id,shop_id,sku) values (1,1,'WEB-1')",
    want="permission denied",
)
check(
    "认领、卖不卖、锁不锁，网页改得了，也能先锁行再改",
    one(web, 1, "select listings.lock_listings(array[%s]::bigint[]) is null", (e1,)) is not None
    and one(
        web,
        1,
        "update listings.listings set source_kind='amazon', product_id=5, source_by='person', want='sell', locked_at=now(), locked_by='甲' where id=%s",
        (e1,),
    )
    == 1,
)

bad_values(
    """listings.listings.source_kind=zzz;listings.listings.sku=;listings.listings.want=zzz;listings.listings.seen_state=zzz;listings.listings.source_by=zzz;
    listings.listings.dead_reason=zzz;listings.upcs.state=zzz;listings.upcs.why=zzz;listings.listing_nodes.node="""
)
isolated("listings")
rights(
    "listings",
    """listings(source_kind,product_id,own_key,source_by,want,locked_at,locked_by,locked_until) team update
       listings worker insert update
       listing_nodes worker insert update delete
       listing_changes worker insert
       variant_groups worker insert
       upcs(upc,team_id) team insert
       upcs(state,at,why) team update
       upcs worker insert update""",
)
done()
