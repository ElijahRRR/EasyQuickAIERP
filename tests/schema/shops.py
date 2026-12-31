"""模块 shops：店铺登记，从哪出去，平台的次数。"""
# ruff: noqa: E501

from tests.schema.harness import (
    bad_values,
    boss,
    check,
    done,
    fails,
    isolated,
    one,
    owner,
    rights,
    rows,
    two_teams,
    web,
    worker,
)

two_teams()
NEW = "insert into shops.shops(team_id,platform,name,external_id,status) values (%s,'walmart',%s,%s,%s) returning id"

fails(
    "甲在用的平台店，乙不能也登记成在用",
    web,
    2,
    NEW,
    (2, "重登", "W1", "active"),
    want="shops_external",
)
one(web, 1, "update shops.shops set status='paused' where id=1")
fails(
    "甲暂停着的平台店，乙也不能登记",
    web,
    2,
    NEW,
    (2, "重登", "W1", "active"),
    want="shops_external",
)
one(web, 1, "update shops.shops set status='active' where id=1")

s4 = one(web, 1, NEW, (1, "甲三店", "W4", "closed"))
fails(
    "解绑过的店重新登记成新的一行，被拒（要接回原来那一行）",
    web,
    1,
    NEW,
    (1, "甲三店", "W4", "active"),
    want="shops_once_per_team",
)
check(
    "先存草稿，再把旧行改回来，走得通",
    one(web, 1, NEW, (1, "草稿", "W4", "draft")) > 0
    and one(web, 1, "update shops.shops set status='active' where id=%s", (s4,)) == 1,
)
fails("同一个团队里店名重复，被拒", web, 1, NEW, (1, "甲店", None, "draft"), want="shops_name")
nm = one(web, 2, "insert into shops.shops(team_id,name) values (2,'甲店') returning id")
check(
    "别的团队可以有同名的店；不写平台就是沃尔玛",
    one(web, 2, "select platform from shops.shops where id=%s", (nm,)) == "walmart",
)
fails(
    "沃尔玛给的商品数上限不能填 0，不接新货用规则里的最大在线数",
    web,
    1,
    "update shops.shops set setup_limit=0 where id=1",
    want="check",
)
check(
    "新登记的店，缺省不停售",
    one(web, 1, "select bool_or(sell_off) from shops.shops") is False,
)
fails(
    "登记以后不能把沃尔玛的店改成 eBay 的店",
    web,
    1,
    "update shops.shops set platform='ebay' where id=1",
    want="permission denied",
)
fails(
    "没登记的平台，登记不了店",
    web,
    1,
    "insert into shops.shops(team_id,platform,name) values (1,'temu','甲四店')",
    want="shops_platform_fkey",
)
owner.execute("insert into shops.platforms values ('temu','Temu',false,'shop')")
check(
    "多一家平台，只加一行，店就登记得进来",
    one(
        web,
        1,
        "insert into shops.shops(team_id,platform,name) values (1,'temu','甲四店') returning id",
    )
    > 0,
)
fails(
    "平台有哪几个，网页改不了",
    web,
    1,
    "insert into shops.platforms values ('x','x',false,'shop')",
    want="permission denied",
)
check(
    "别的模块看得到：沃尔玛要先选仓库、次数按店算，eBay 按开发者应用算",
    rows(
        web,
        1,
        "select code, needs_shipnode, counts_by from shops.pub_platforms where code in ('walmart','ebay') order by code",
    )
    == [("ebay", False, "app"), ("walmart", True, "shop")],
)
fails("店铺永不删", web, 1, "delete from shops.shops where id=1", want="permission denied")
fails(
    "往别的团队里登记店，被拒", web, 1, NEW, (2, "混进去", None, "draft"), want="row-level security"
)
fails(
    "团队编号写错成没有的团队（店铺），被拒",
    web,
    99,
    NEW,
    (99, "x", None, "draft"),
    want="violates foreign key",
)
check(
    "公开视图和表一样，只看得到本团队的店",
    rows(web, 2, "select distinct team_id from shops.pub_shops") == [(2,)],
)

# ===== 只有命令行能改的，只有后台能写的 =====
check(
    "新登记的店，缺省算旧系统在管、限速让路、按美元",
    one(
        web,
        1,
        "select old_runs_it and quota = 'share' and currency = 'USD' from shops.pub_shops where id=1",
    ),
)
NO = "permission denied"
for what, sql in (
    ("限速换成完整的", "quota='full'"),
    ("说成旧系统已经不管了", "old_runs_it=false"),
    ("换成另一种钱", "currency='CAD'"),
):
    for who, c in (("网页", web), ("后台", worker)):
        fails(
            f"{who}自己把一家店{what}，被拒",
            c,
            1,
            f"update shops.shops set {sql} where id=1",
            want=NO,
        )
fails(
    "登记的时候就写上“旧系统不管”，也被拒",
    web,
    1,
    "insert into shops.shops(team_id,name,old_runs_it) values (1,'甲五店',false)",
    want=NO,
)
owner.execute("update shops.shops set quota='full', old_runs_it=false where id=1")
check(
    "命令行交接一家店，只有这一家变",
    rows(web, 1, "select id from shops.pub_shops where not old_runs_it and quota='full'") == [(1,)],
)
SAID = "update shops.shops set platform_state='ACTIVE', platform_state_at=now(), payment_state='ACTIVE', payment_state_at=now(), items_checked_from=now(), items_checked_to=now(), stock_checked_from=now(), stock_checked_to=now() where id=1"
fails("平台说的、几点核对过，网页写不了", web, 1, SAID, want=NO)
check("平台说的、几点核对过，后台写", one(worker, 1, SAID) == 1)

# ===== 从哪出去 =====
EX = "insert into shops.exits(label,kind,address_sealed,created_by) values (%s,%s,'\\x01','甲') returning id"
fails("网页自己登记出口，被拒：出口是大家共用的", web, 1, EX, ("本机", "self"), want=NO)
e1 = one(worker, 1, EX, ("本机", "self"))
check(
    "新登记的店，缺省是走自己的代理，不会悄悄直连",
    one(web, 1, "select bool_and(goes_by='proxy') from shops.shops"),
)
fails(
    "写明不用代理，却没说从哪个出口出去，被拒",
    worker,
    1,
    "update shops.shops set goes_by='exit' where id=1",
    want="check",
)
for what, sql in (
    ("换到一个从没核对过的出口", f"goes_by='exit', exit_id={e1}"),
    ("换成另一家的平台编号", "external_id='W1-别家'"),
):
    fails(
        f"在用的店，网页直接{what}，被拒",
        web,
        1,
        f"update shops.shops set {sql} where id=1",
        want="后台测通了才换",
    )
fails(
    "先改回草稿、换掉、再启用，绕不过去",
    web,
    1,
    "update shops.shops set status='draft' where id=1",
    want="不能再改回草稿",
)
check(
    "别的照样改得了；原样写回去，不算换",
    one(web, 1, "update shops.shops set name='甲店新名', external_id='W1' where id=1") == 1
    and one(web, 1, "update shops.shops set name='甲店' where id=1") == 1,
)
df = one(web, 1, NEW, (1, "还在填的", "W9", "draft"))
check(
    "草稿上网页照样能填，填错了能改；解绑了的也算不是草稿",
    one(
        web,
        1,
        f"update shops.shops set goes_by='exit', exit_id={e1}, external_id='W8' where id=%s",
        (df,),
    )
    == 1
    and one(web, 1, "update shops.shops set status='closed' where id=%s", (df,)) == 1,
)
fails(
    "解绑了的店，网页也换不了平台编号",
    web,
    1,
    "update shops.shops set external_id='W7' where id=%s",
    (df,),
    want="后台测通了才换",
)
check(
    "后台测通了就能换上",
    one(worker, 1, "update shops.shops set goes_by='exit', exit_id=%s where id=1", (e1,)) == 1,
)
e2 = one(worker, 1, EX, ("中转", "relay"))
fails(
    "已经走着 1 号出口的店，网页换到 2 号出口，被拒",
    web,
    1,
    "update shops.shops set exit_id=%s where id=1",
    (e2,),
    want="后台测通了才换",
)
fails(
    "用着出口的店，只改回代理不清出口，被拒：到底走哪个只能有一种说法",
    worker,
    1,
    "update shops.shops set goes_by='proxy' where id=1",
    want="check",
)
fails(
    "登记的地址，网页读不回来",
    web,
    1,
    "select address_sealed from shops.exits",
    want="permission denied",
)
check(
    "没核对过的出口，是空，不当成对的",
    one(web, 1, "select is_right is null from shops.exits where id=%s", (e1,)),
)
one(worker, 1, "update shops.exits set checked_at=now(), is_right=true where id=%s", (e1,))
fails(
    "核对的结果，网页自己写不了",
    web,
    1,
    "update shops.exits set is_right=true where id=%s",
    (e1,),
    want="permission denied",
)
for what, sql in (
    ("改别的团队在用的出口的地址", "address_sealed='\\x02'"),
    ("关掉别的团队在用的出口", "is_on=false"),
    ("给出口改名", "label='我的'"),
):
    fails(
        f"乙团队的网页{what}，被拒", web, 2, f"update shops.exits set {sql} where id={e1}", want=NO
    )
one(worker, 1, "update shops.exits set address_sealed='\\x02' where id=%s", (e1,))
check(
    "换了地址，上一次的核对自动作废",
    one(
        web, 1, "select checked_at is null and is_right is null from shops.exits where id=%s", (e1,)
    ),
)
boss.execute("update shops.exits set checked_at=now(), is_right=true")

# ===== 平台的次数 =====
one(worker, 1, "insert into shops.holds values ('shop:3','price',now()+interval '10 min')")
TC = "select shops.take_call(%s,'price',2,interval '1 hour')"
got3 = [one(worker, 1, TC, ("shop:1",)) for _ in range(3)]
check(
    "一小时两个名额，第三次要等，几个进程合起来数",
    [x.total_seconds() > 0 for x in got3] == [False, False, True]
    and 3000 < got3[2].total_seconds() <= 3600,
    got3,
)
check(
    "平台说过几点再来，就等到几点",
    500 < one(worker, 1, TC, ("shop:3",)).total_seconds() <= 600,
)
check(
    "名额按开发者应用算的平台，写 app:名字，和按店算的分开数，不用改表",
    [one(worker, 1, TC, ("app:ebay-demo",)).total_seconds() > 0 for _ in range(3)]
    == [False, False, True],
)
fails("既不是店也不是应用，名额记不进去", worker, 1, TC, ("1",), want="check")
check(
    "留给人的名额，自动的批次用不到",
    [
        one(
            worker, 1, "select shops.take_call('shop:1','stock',2,interval '1 hour',1)"
        ).total_seconds()
        > 0
        for _ in range(2)
    ]
    == [False, True],
)
fails("网页不连平台，领不了名额", web, 1, TC, ("shop:1",), want=NO)
for eb_ in ("甲的易贝一店", "甲的易贝二店"):
    one(web, 1, "insert into shops.shops(team_id,platform,name) values (1,'ebay',%s)", (eb_,))
APP = "select shops.take_call('app:demo','ebay.account',5,interval '1 minute')"
check(
    "两家店用同一个开发者应用，合起来一分钟只放 5 次",
    [one(worker, 1, APP).total_seconds() > 0 for _ in range(10)] == [False] * 5 + [True] * 5,
)

# 没认过的库，连平台的名额都领不到
SITE = "select shops.take_call('shop:1','认库',9,interval '1 hour')"
one(worker, 1, SITE)
boss.execute("update core.site set timeline=timeline+1")
fails("库没认过（比如刚从备份恢复），平台的名额领不到", worker, 1, SITE, want="没认过")
owner.execute("select core.confirm_site('dev','测试','从备份恢复')")
check("库认过了，名额又领得到", not one(worker, 1, SITE))

bad_values(
    "shops.exits.kind=zzz;shops.exits.label=;shops.shops.goes_by=zzz;shops.shops.name=;shops.shops.currency=usd;shops.shops.quota=zzz;shops.platforms.code=A B;shops.platforms.counts_by=zzz;shops.shops.status=zzz;shops.shops.setup_limit=0;shops.calls.key=12;shops.holds.key=shop"
)
isolated("shops")
rights(
    "shops",
    """shops(team_id,platform,name,external_id,status,currency,goes_by,exit_id,in_plan,sell_off,setup_limit) team insert
       shops(name,external_id,status,goes_by,exit_id,in_plan,sell_off,setup_limit) team update
       shops(platform_state,platform_state_at,payment_state,payment_state_at,items_checked_from,items_checked_to,stock_checked_from,stock_checked_to) worker update
       exits(id,label,kind,is_on,checked_at,is_right,created_by,created_at) team select
       exits(id,label,kind,is_on,checked_at,is_right,created_by,created_at) all select
       exits(address_sealed) worker select
       exits(label,kind,address_sealed,is_on,created_by) worker insert
       exits(label,address_sealed,is_on,checked_at,is_right) worker update
       holds worker select insert update""",
    hidden="exits:team exits:all calls:team calls:all holds:team holds:all",
)
done()
