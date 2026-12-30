"""模块 submit：总闸、开关、提交账本、待交清单、待删清单。状态怎么走，一条一条试。"""
# ruff: noqa: E501

import re
import time
import uuid

import psycopg
from psycopg.types.json import Jsonb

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
    pretend,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
LS = "insert into listings.listings(team_id,shop_id,sku) values (%s,%s,%s) returning id"
l1, l2 = (one(worker, 1, LS, (1, 1, x)) for x in ("ONE", "TWO"))
#: 把一个在卖的写进一批：（第几行，哪个在卖的，哪一批）
ITEM = "insert into submit.submission_items(month,submission_id,seq,team_id,shop_id,about,listing_id,sku,want) select s.month,s.id,%s,s.team_id,s.shop_id,'listing:'||l.id,l.id,l.sku,'{}' from submit.submissions s, listings.listings l where l.id=%s and s.id=%s"
#: 把一个在卖的放进待交清单：（什么动作，哪一批，哪个在卖的）。哪一批是空，就是在等
HOLD = "insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by,submission_id) select team_id,shop_id,'listing:'||id,id,%s,'{}','甲',%s from listings.listings where id=%s"


# ===== 往平台提交 =====
def switch(shop, act, cap=None, epoch=1):  # 命令行：旧系统停了，这家店的这个动作交过来
    one(
        owner,
        None,
        "insert into submit.switches(team_id,shop_id,action,is_on,cleared_epoch,daily_cap,handed_over_at) values (1,%s,%s,true,%s,%s,now()) on conflict (shop_id,action) do update set cleared_epoch=excluded.cleared_epoch",
        (shop, act, epoch, cap),
    )


fails(
    "没确认旧系统已停，开关打不开",
    web,
    1,
    "insert into submit.switches(team_id,shop_id,action,is_on) values (1,1,'price',true)",
    want="没写明旧系统已经停了",
)
NO = "permission denied"
fails(
    "网页自己填“旧系统已经停了”，被拒",
    web,
    1,
    "insert into submit.switches(team_id,shop_id,action,is_on,handed_over_at) values (1,3,'price',true,now())",
    want=NO,
)
one(web, 1, "insert into submit.switches(team_id,shop_id,action) values (1,3,'price')")
for what, sql in (
    ("哪天从旧系统交接的", "handed_over_at=now()"),
    ("谁交接的", "handed_over_by='甲'"),
    ("放行到第几代", "cleared_epoch=9"),
):
    for who, c in (("网页", web), ("后台", worker)):
        fails(
            f"{who}改“{what}”，被拒，只有命令行能写",
            c,
            1,
            f"update submit.switches set {sql} where shop_id=3 and action='price'",
            want=NO,
        )
fails(
    "旧系统还在管的店，网页打不开它的开关",
    web,
    1,
    "update submit.switches set is_on=true where shop_id=3 and action='price'",
    want="没写明旧系统已经停了",
)
fails(
    "没填每天上限，删除开不了",
    owner,
    None,
    "insert into submit.switches(team_id,shop_id,action,is_on,handed_over_at) values (1,1,'delete',true,now())",
    want="needs_cap",
)
switch(1, "price")
switch(1, "list")
switch(1, "delete", cap=5)


def batch(act="price", n=2, epoch=1, h=None, good=None, hold=True, ch="feed"):
    with Tx(worker, 1) as k:
        s = k.execute(
            "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,good_until,fact) values (1,1,%s,%s,%s,%s,%s,%s,'f',%s,'装好了') returning id",
            (act, ch, act, epoch, n, h or uuid.uuid4().bytes, good),
        ).fetchone()[0]
        for i in range(n):
            x = k.execute(
                "insert into listings.listings(team_id,shop_id,sku) values (1,1,%s) returning id",
                (f"L-{s}-{i}",),
            ).fetchone()[0]
            k.execute(ITEM, (i, x, s))
            if hold:
                k.execute(HOLD, (act, s, x))
        return s


def free(s):
    one(worker, 1, "delete from submit.pending_changes where submission_id=%s", (s,))


SEND = "update submit.submissions set state='sending', posts=posts+1, token_hash=sha256(%s::bytea), deadline_at=now()+interval '1 day', fact='开始发' where id=%s and state=%s"


def send(s, frm="prepared", tok="t1", c=None):
    return one(c or worker, 1, SEND, (tok.encode(), s, frm), token=tok)


def to(s, state, extra="", fact="走一步", tok="t1"):
    if "closed_at=now()" in extra:
        free(s)
    return one(
        worker,
        1,
        f"update submit.submissions set state='{state}', fact='{fact}'{extra} where id={s}",
        token=tok,
    )


fails(
    "网页账号往提交账本里写，被拒",
    web,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,'\\x00','f','x')",
    want="permission denied",
)
b = batch()
fails("总闸关着，发不出去", worker, 1, SEND, (b"t", b, "prepared"), want="总闸")
fails(
    "程序账号自己开闸，被拒",
    worker,
    1,
    "update submit.gate set is_open=true",
    want="permission denied",
)
owner.execute("update submit.gate set is_open=true")

# ===== 没认过的库，什么都发不出去 =====
boss.execute("update core.site set timeline=timeline+1")
fails(
    "库没认过（比如刚从备份恢复），发不出去", worker, 1, SEND, (b"t", b, "prepared"), want="没认过"
)
with owner.transaction():  # erp confirm 做的事：认出换过地方，就在同一个事务里关总闸、代次加一
    moved = owner.execute("select core.confirm_site('dev','测试','从备份恢复')").fetchone()[0]
    if moved == "moved":
        owner.execute("update submit.gate set is_open=false, epoch=epoch+1, reason='从备份恢复'")
fails(
    "认了以后总闸是关的，备份里装好的发不出去", worker, 1, SEND, (b"t", b, "prepared"), want="总闸"
)
owner.execute("update submit.gate set is_open=true")
fails(
    "再把总闸打开，备份里装好的还是发不出去：可能早就交过了",
    worker,
    1,
    SEND,
    (b"t", b, "prepared"),
    want="恢复备份",
)
owner.execute("update submit.gate set epoch=1, reason=null")

r = []


def go(c):
    try:
        r.append(send(b, c=c))
    except psycopg.Error as e:
        r.append(str(e)[:30])


together(*[lambda: go(conn("worker"))] * 8)
check("八个线程同时发同一批，只有一个发得出去", sorted(map(str, r)) == ["0"] * 7 + ["1"], r)
fails(
    "变化时不写凭什么，被拒",
    worker,
    1,
    "update submit.submissions set state='unknown' where id=%s",
    (b,),
    want="凭什么",
)
to(b, "unknown", fact="读超时")
fails(
    "没回音，直接说成“没发”，被拒",
    worker,
    1,
    "update submit.submissions set state='prepared', posts=0, fact='x' where id=%s",
    (b,),
    want="不许从",
)
fails("没回音，马上补交，被拒", worker, 1, SEND, (b"t1", b, "unknown"), want="不许补交", token="t1")
one(
    worker,
    1,
    "update submit.submissions set probe1_at='2020-01-01', probe2_at=now()+interval '30 seconds' where id=%s",
    (b,),
)
check(
    "查的时间由数据库盖，填将来的不算",
    one(
        worker,
        1,
        "select probe2_at - probe1_at < interval '1 second' and probe1_at > now()-interval '1 minute' from submit.submissions where id=%s",
        (b,),
    ),
)
fails("一秒内连查两次，不算数", worker, 1, SEND, (b"t1", b, "unknown"), want="不许补交", token="t1")
fails(
    "重启后的程序想换掉口令，被拒",
    worker,
    1,
    "update submit.submissions set token_hash=sha256('new'::bytea) where id=%s",
    (b,),
    want="口令",
)
pretend(
    "update submit.submissions set post_started_at=now()-interval '2 min', probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b,),
)
fails(
    "没回音，没编号，直接收口，被拒",
    worker,
    1,
    f"update submit.submission_items set receipt='unconfirmed' where submission_id={b}; delete from submit.pending_changes where submission_id={b}; update submit.submissions set state='closed', closed_at=now(), fact='算了' where id={b}",
    want="check constraint",
)
fails(
    "重启后的程序（没有口令）补交，被拒",
    worker,
    1,
    "update submit.submissions set state='sending', posts=2, fact='x' where id=%s",
    (b,),
    want="不许补交",
)
check("当场那个线程，隔 30 秒查过两遍，补交一次", send(b, "unknown") == 1)
for n in (0, 1):
    fails(
        f"补交时没连上，想退回“准备提交”（次数写 {n}），被拒，第一次可能已经到了",
        worker,
        1,
        f"update submit.submissions set state='prepared', posts={n}, fact='x' where id=%s",
        (b,),
        want="只能算不明",
    )
fails(
    "变成不明时，顺手把次数改小，被拒",
    worker,
    1,
    "update submit.submissions set state='unknown', posts=0, fact='x' where id=%s",
    (b,),
    want="只在开始发时",
)
try:
    with Tx(worker, 1) as k:
        k.execute(
            "update submit.submission_items set receipt='refused' where submission_id=%s", (b,)
        )
        k.execute("delete from submit.pending_changes where submission_id=%s", (b,))
        k.execute(
            "update submit.submissions set state='refused', http_status=400, closed_at=now(), fact='x' where id=%s",
            (b,),
        )
    check("补交后收到 4xx，想记成拒收，被拒", False)
except psycopg.Error as e:
    check(
        "补交后收到 4xx，想记成拒收，被拒（第一次那份仍要查）", "check constraint" in str(e), str(e)
    )
to(b, "unknown", fact="又没回音")
pretend(
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b,),
)
fails("查过两遍也不能发第三次", worker, 1, SEND, (b"t1", b, "unknown"), want="posts", token="t1")
to(b, "sent", ", feed_id='F1'", fact="查到了")
fails(
    "平台给的编号改成别的，被拒",
    worker,
    1,
    "update submit.submissions set feed_id='F9' where id=%s",
    (b,),
    want="编号不能改",
)
fails(
    "已经开始发的，不能再往里加商品",
    worker,
    1,
    ITEM,
    (9, l2, b),
    want="不能再往里加",
)
fails(
    "还有商品没结论，收不了口",
    worker,
    1,
    "update submit.submissions set state='closed', closed_at=now(), fact='x' where id=%s",
    (b,),
    want="没有结论",
)
one(worker, 1, "update submit.submission_items set receipt='not_sent' where submission_id=%s", (b,))
fails(
    "到过平台的，明细写成“没发”收不了口",
    worker,
    1,
    "update submit.submissions set state='closed', closed_at=now(), fact='x' where id=%s",
    (b,),
    want="对不上",
)
one(
    worker,
    1,
    "update submit.submission_items set receipt='accepted', receipt_at=now() where submission_id=%s",
    (b,),
)
to(b, "closed", ", closed_at=now()")
check("每个商品都有结论，收口", True)
fails(
    "平台说过“接受”的，改成“拒绝”，被拒",
    worker,
    1,
    "update submit.submission_items set receipt='refused' where submission_id=%s",
    (b,),
    want="不许改",
)
check(
    "流水从头到尾都在",
    one(web, 1, "select count(*) from submit.submission_events where submission_id=%s", (b,)) == 7,
    one(web, 1, "select count(*) from submit.submission_events where submission_id=%s", (b,)),
)
h = uuid.uuid4().bytes
b2 = batch(h=h)
fails(
    "同店同接口同内容，再装一批，被拒",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,%s,'f','x')",
    (h,),
    want="submissions_same",
)
send(b2)
fails(
    "重启后的程序说“没连上”，不算数",
    worker,
    1,
    "update submit.submissions set state='prepared', posts=0, fact='x' where id=%s",
    (b2,),
    want="只有当场",
)
check("确定没连上（第一次），能退回等着再发", to(b2, "prepared", ", posts=0", "没连上") == 1)
one(
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,1,%s,'f','x') on conflict do nothing",
    (h,),
)
check(
    "重复装的那一批没进去，流水里也没有它",
    boss.execute(
        "select count(*) from submit.submission_events e where not exists (select from submit.submissions s where s.id=e.submission_id)"
    ).fetchone()[0]
    == 0,
)
with Tx(worker, 1) as k:
    bx = k.execute(
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',1,3,'\\x77','f','x') returning id"
    ).fetchone()[0]
fails(
    "清单个数和总数对不上，发不出去", worker, 1, SEND, (b"t", bx, "prepared"), want="对不上不许发"
)
check("装错的一批，能直接撤掉", to(bx, "cancelled", ", closed_at=now()", "装错了") == 1)
bh = batch(hold=False)
fails("商品没在待交清单里占住，发不出去", worker, 1, SEND, (b"t", bh, "prepared"), want="占住")
one(
    worker,
    1,
    "update submit.submission_items set receipt='cancelled' where submission_id=%s",
    (bh,),
)
fails("撤到一半的，发不出去", worker, 1, SEND, (b"t", bh, "prepared"), want="正在撤")
to(bh, "cancelled", ", closed_at=now()", "撤完")
fails(
    "没恢复过备份，不能从“准备提交”直接说成“可能发过”",
    worker,
    1,
    "update submit.submissions set state='unknown', posts=1, fact='x' where id=%s",
    (batch(),),
    want="补记",
)
b3 = batch(good="2020-01-01")
fails("过期的价格，发不出去", worker, 1, SEND, (b"t", b3, "prepared"), want="过期")


def used():
    return one(
        web, 1, "select coalesce(sum(used),0) from submit.destroy_days where action='delete'"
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
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (d3,),
)
send(d3, "unknown")
check("补交同一批，不重复占额度", used() == 5, used())

# ===== 流水和计数程序写不了；恢复备份以后 =====
fails(
    "程序自己把删除计数改小，被拒",
    worker,
    1,
    "update submit.destroy_days set used=0",
    want="permission denied",
)
fails(
    "程序自己写流水，被拒",
    worker,
    1,
    "insert into submit.submission_events(team_id,submission_id,to_state,fact,posts) values (1,1,'closed','x',1)",
    want="permission denied",
)
lost = batch("list", 2)
lostd = batch("delete", 6)
owner.execute("update submit.gate set epoch=2, reason='恢复过备份'")
one(
    worker,
    1,
    "update submit.submissions set state='unknown', posts=1, deadline_at=now()+interval '1 day', fact='平台查到，备份以后交过' where id=%s",
    (lost,),
)
to(lost, "sent", ", feed_id='LOST'", "编号")
one(
    worker,
    1,
    "update submit.submission_items set receipt='accepted' where submission_id=%s",
    (lost,),
)
check(
    "恢复备份以后，丢掉的那一批能补记、能收口",
    to(lost, "closed", ", closed_at=now()", "查到结果") == 1,
)
fails(
    "补记不写期限，被拒：不然永远收不了口，商品一直占着",
    worker,
    1,
    "update submit.submissions set state='unknown', posts=1, fact='平台查到' where id=%s",
    (lostd,),
    want="check",
)
u0 = used()
check(
    "补记的删除也算进当天，超过上限也要如实记",
    one(
        worker,
        1,
        "update submit.submissions set state='unknown', posts=1, deadline_at=now()+interval '3 days', fact='平台查到' where id=%s",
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
    "update submit.submissions set state='unknown', posts=1, fact='x' where id=%s",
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
    "update submit.submissions set state='unknown', posts=1, fact='x' where id=%s",
    (b2,),
    want="补记",
)

# ===== 待交清单 =====
P = "insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by) select team_id,shop_id,'listing:'||id,id,'price',%s,%s from listings.listings where id=%s on conflict (about,action) where submission_id is null do update set want=excluded.want, set_by=excluded.set_by returning old.set_by"
one(web, 1, P, (Jsonb({"c": 1200}), "甲", l1))
check(
    "后来的人改同一个商品，能知道盖掉了谁", one(web, 1, P, (Jsonb({"c": 1100}), "乙", l1)) == "甲"
)
check(
    "等着交的只有一条",
    one(web, 1, "select count(*) from submit.pending_changes where listing_id=%s", (l1,)) == 1,
)
fails("网页把商品放上路，被拒", web, 1, HOLD, ("price", b2, l2), want="只有后台")
one(worker, 1, HOLD, ("price", b2, l2))
fails(
    "在路上的，网页放不掉",
    web,
    1,
    "delete from submit.pending_changes where submission_id=%s and listing_id=%s",
    (b2, l2),
    want="只有后台",
)
fails(
    "同一个商品同一个动作，两条在路上，被拒",
    worker,
    1,
    HOLD,
    ("price", b4, l2),
    want="pending_on_way",
)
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
    f"update submit.submissions set state='sent', feed_id='F4', fact='编号' where id={b5}",
    want="submissions_feed",
)
fails(
    "提交明细同一行写两遍，被拒",
    worker,
    1,
    ITEM,
    (0, l2, b2),
    want="_pkey",
)
fails("总闸只能有一行", owner, None, "insert into submit.gate default values", want="duplicate key")

# ===== 账本：写法不对的，一条都进不去 =====
fails(
    "没写平台编号，不能算“已提交”",
    worker,
    1,
    f"update submit.submissions set state='sent', fact='x' where id={b5}",
    want="check constraint",
)
fails(
    "新的一批直接写成“正在发”，被拒",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,state) values (1,1,'price','feed','price',2,1,'\\x56','f','x','sending')",
    want="只能从",
)
fails(
    "新的一批把发送次数写成 1，被拒",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,posts) values (1,1,'price','feed','price',2,1,'\\x56','f','x',1)",
    want="只能从",
)
fails(
    "新的一批不写凭什么，被拒",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path) values (1,1,'price','feed','price',2,1,'\\x56','f')",
    want="凭什么",
)
fails(
    "新的一批先把编号填好，被拒",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact,feed_id) values (1,1,'price','feed','price',2,1,'\\x56','f','x','F0')",
    want="只能从",
)
fails(
    "状态不变，偷改发送次数，被拒",
    worker,
    1,
    f"update submit.submissions set posts=0 where id={b5}",
    want="不许改发送次数",
)
fails(
    "还没回音就写查过的时间，被拒",
    worker,
    1,
    f"update submit.submissions set probe1_at=now() where id={b5}",
    want="谈不上查",
)
to(b5, "unknown", fact="读超时")
for x in ("now()-interval '1 hour'", "null"):
    fails(
        f"把期限改成 {x}，被拒",
        worker,
        1,
        f"update submit.submissions set deadline_at={x} where id={b5}",
        want="期限",
    )
one(worker, 1, f"update submit.submission_items set receipt='unconfirmed' where submission_id={b5}")
fails(
    "没到期限，不能算“确认不了”",
    worker,
    1,
    f"update submit.submissions set state='unconfirmed', closed_at=now(), fact='x' where id={b5}",
    want="还没到期限",
)
for s_ in ("prepared", "cancelled", "not_sent", "refused"):
    fails(
        f"没回音的一批改成 {s_}，被拒",
        worker,
        1,
        f"update submit.submissions set state='{s_}', closed_at={'null' if s_ == 'prepared' else 'now()'}, http_status=400, fact='x{s_}' where id={b5}",
        want="不许从",
    )
P3 = "update submit.submissions set state='sending', posts=posts+1, fact='补交' where id=%s"
pretend(
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails("有口令字段但口令原文不对，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="别人")
pretend(
    "update submit.submissions set probe1_at=now()-interval '10 min', probe2_at=now()-interval '5 min' where id=%s",
    (b5,),
)
fails("查过两遍但已经是 5 分钟前，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update submit.submissions set probe1_at=now()-interval '10 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails("两遍只隔 5 秒，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=null where id=%s",
    (b5,),
)
fails("只查过一遍，补交被拒", worker, 1, P3, (b5,), want="不许补交", token="t1")
pretend(
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b5,),
)
fails(
    "补交时次数不加一，被拒",
    worker,
    1,
    f"update submit.submissions set state='sending', fact='补交' where id={b5}",
    want="加一",
    token="t1",
)
pretend("update submit.submissions set deadline_at=now()-interval '1 minute' where id=%s", (b5,))
fails(
    "还占着商品没放，收不了口",
    worker,
    1,
    f"update submit.submissions set state='unconfirmed', closed_at=now(), fact='到期' where id={b5}",
    want="还占着",
)
free(b5)
fails(
    "收口不写时间，被拒",
    worker,
    1,
    f"update submit.submissions set state='unconfirmed', fact='到期' where id={b5}",
    want="check constraint",
)
check("到了期限，能算“确认不了”", to(b5, "unconfirmed", ", closed_at=now()", "到期") == 1)
# “交给沃尔玛没下文”这种待办，靠有人点“看过了”才消失
SEEN = "update submit.submissions set seen_by='甲', seen_at=now() where id=%s"
UNSEEN = "select count(*) from submit.submissions where state in ('refused','unconfirmed') and seen_at is null and id=%s"
check(
    "确认不了的，有人点了看过，就不再算没下文",
    (one(web, 1, UNSEEN, (b5,)), one(web, 1, SEEN, (b5,)), one(web, 1, UNSEEN, (b5,))) == (1, 1, 0),
)
check("别的团队点不着", one(web, 2, SEEN, (b2,)) == 0)
fails(
    "只写谁看的、不写几点，被拒",
    web,
    1,
    "update submit.submissions set seen_by='甲' where id=%s",
    (b2,),
    want="check",
)
fails(
    "网页借着点“看过了”改状态，被拒",
    web,
    1,
    "update submit.submissions set seen_by='甲', seen_at=now(), state='closed' where id=%s",
    (b2,),
    want=NO,
)
fails("已经收口的，不能再发", worker, 1, P3, (b5,), want="不许从", token="t1")
fails(
    "平台说过“拒绝”的也不能改",
    worker,
    1,
    f"with x as (update submit.submission_items set receipt='refused' where submission_id={b2} and seq=0 returning 1) select 1/0 from x",
    want="division",
)
one(
    worker,
    1,
    f"update submit.submission_items set receipt='refused' where submission_id={b2} and seq=0",
)
fails(
    "平台说过“拒绝”的，改成“接受”，被拒",
    worker,
    1,
    f"update submit.submission_items set receipt='accepted' where submission_id={b2} and seq=0",
    want="不许改",
)
fails(
    "发出去的内容（目标值）改不了",
    worker,
    1,
    f"update submit.submission_items set want='{{}}' where submission_id={b2}",
    want="permission denied",
)
fails(
    "提交账的商品个数改不了",
    worker,
    1,
    f"update submit.submissions set item_count=1 where id={b2}",
    want="permission denied",
)
fails(
    "提交账删不掉",
    worker,
    1,
    f"delete from submit.submissions where id={b2}",
    want="permission denied",
)
switch(1, "retire", cap=1, epoch=2)
r1 = batch("retire", 2, epoch=2)
fails("停用也算进每天上限", worker, 1, SEND, (b"t", r1, "prepared"), want="上限")
one(web, 1, "update submit.switches set is_on=false where shop_id=1 and action='price'")
b6 = batch(epoch=2)
fails("这个动作的开关关着，发不出去", worker, 1, SEND, (b"t", b6, "prepared"), want="没有放行")
one(web, 1, "update submit.switches set is_on=true where shop_id=1 and action='price'")
fails(
    "不写口令，发不出去",
    worker,
    1,
    f"update submit.submissions set state='sending', posts=1, fact='开始发' where id={b6}",
    want="要写口令",
)
fails(
    "每天上限填 0，存不进去",
    web,
    1,
    "update submit.switches set daily_cap=0 where shop_id=1 and action='retire'",
    want="daily_cap_check",
)
fails(
    "停用没填上限，开不了",
    owner,
    None,
    "insert into submit.switches(team_id,shop_id,action,is_on,handed_over_at) values (1,3,'retire',true,now())",
    want="needs_cap",
)
bd = batch(epoch=2, ch="direct")
r0 = boss.execute(
    "select state from submit.submissions where shop_id=1 and endpoint='price' and state='sending'"
).fetchall()
if not r0:
    send(bd)
fails(
    "平台编号是空字符串，不能算“已提交”",
    worker,
    1,
    f"update submit.submissions set state='sent', feed_id='', fact='x' where id={bd}",
    want="check",
)
to(bd, "unknown", fact="超时")
one(
    worker,
    1,
    "update submit.submission_items set receipt='unconfirmed' where submission_id=%s",
    (bd,),
)
free(bd)
fails(
    "eBay 当场回结果的，没有明确结果收不了口",
    worker,
    1,
    f"update submit.submissions set state='closed', closed_at=now(), fact='算了' where id={bd}",
    want="当场回结果",
)
one(
    worker, 1, "update submit.submission_items set receipt='accepted' where submission_id=%s", (bd,)
)
check("eBay 查到已经改好了，不用编号也能收口", to(bd, "closed", ", closed_at=now()", "查到了") == 1)
bz = batch(epoch=2)
xz = one(
    worker,
    1,
    "insert into listings.listings(team_id,shop_id,sku) values (1,1,'LATE') returning id",
)


def addlate():
    with Tx(conn("worker"), 1) as k:
        k.execute(ITEM, (8, xz, bz))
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

# ===== 状态只许走写明的那几条路 =====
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
        "update submit.submissions set state=%s, posts=%s, feed_id=%s, http_status=400, token_hash=sha256('t1'), closed_at=case when %s then now() end, deadline_at=now()+interval '1 day', probe1_at=null, probe2_at=null where id=%s",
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
        f"update submit.submission_items set receipt='refused' where submission_id={b6} and receipt is null",
    )
    free(b6)
    fails(
        f"回的是 {v}，不能记成“拒收”",
        worker,
        1,
        f"update submit.submissions set state='refused', closed_at=now(), http_status={v}, fact='x' where id={b6}",
        want="check constraint",
    )
h6 = boss.execute(f"select content_hash from submit.submissions where id={b6}").fetchone()[0]
for s_ in ("sending", "unknown", "sent"):
    put(b6, s_)
    fails(
        f"同样内容的一批还在 {s_}，再装一批，被拒",
        worker,
        1,
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',2,1,%s,'f','x')",
        (h6,),
        want="submissions_same",
    )
put(b6, "sending")
one(web, 1, SEEN, (b6,))
to(
    b6,
    "unknown",
    ", probe1_at=now()-interval '50 sec', probe2_at=now(), token_hash=sha256('hacked')",
    "读超时",
)
check(
    "状态又变了，上一次点的“看过了”不算数，要重新看",
    one(
        web,
        1,
        "select seen_at is null and seen_by is null from submit.submissions where id=%s",
        (b6,),
    ),
)
check(
    "变成不明时，随手填的查询时间和新口令都不算；凭什么那句用完就清空",
    boss.execute(
        f"select probe1_at is null and probe2_at is null and token_hash=sha256('t1') and fact is null from submit.submissions where id={b6}"
    ).fetchone()[0],
)
pretend(
    "update submit.submissions set probe1_at=now()-interval '50 sec', probe2_at=now()-interval '5 sec' where id=%s",
    (b6,),
)
fails(
    "补交时顺手换口令，被拒",
    worker,
    1,
    f"update submit.submissions set state='sending', posts=2, token_hash=sha256('new'), fact='补交' where id={b6}",
    want="不许补交",
    token="t1",
)
fails(
    "没到期限的，不能算“确认不了”",
    worker,
    1,
    f"update submit.submissions set state='unconfirmed', closed_at=now(), fact='x' where id={b6}",
    want="还没到期限",
)
with Tx(worker, 1) as k:
    s3 = k.execute(
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,3,'price','feed','price',2,1,'\\x99','f','x') returning id"
    ).fetchone()[0]
    k.execute(ITEM, (0, k.execute(LS, (1, 3, "THREE")).fetchone()[0], s3))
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
e = together(later(conn("owner"), None, "update submit.gate set is_open=false"), sendlate(b6))
check("正在关总闸时来发的，等它关完再判，发不出去", e[0] is None and "总闸" in (e[1] or ""), e)
owner.execute("update submit.gate set is_open=true")
put(b6, "prepared")
e = together(
    later(
        conn("web"),
        1,
        "update submit.switches set is_on=false where shop_id=1 and action='price'",
    ),
    sendlate(b6),
)
check("正在关这家店的开关时来发的，也发不出去", e[0] is None and "没有放行" in (e[1] or ""), e)
one(web, 1, "update submit.switches set is_on=true where shop_id=1 and action='price'")
one(web, 1, "update submit.switches set daily_cap=10 where shop_id=1 and action='retire'")
pretend("update submit.submissions set created_at=now()-interval '3 days' where id=%s", (r1,))
tz = "Pacific/Kiritimati" if time.gmtime().tm_hour >= 10 else "Pacific/Pago_Pago"
w2 = conn("worker")
w2.execute(f"set time zone '{tz}'")
send(r1, c=w2)
check(
    "删除、停用按发出去那天算，按标准时间",
    one(
        web,
        1,
        "select string_agg(day||':'||used,',') from submit.destroy_days where action='retire'",
    )
    == time.strftime("%Y-%m-%d", time.gmtime()) + ":2",
    one(
        web,
        1,
        "select string_agg(day||':'||used,',') from submit.destroy_days where action='retire'",
    ),
)
odd = []
for s_ in ("prepared", "not_sent", "cancelled"):
    try:
        with boss.transaction():
            boss.execute("set local session_replication_role=replica")
            boss.execute(
                f"update submit.submissions set state='{s_}', posts=1, closed_at=case when '{s_}'<>'prepared' then now() end where id={b6}"
            )
            odd.append(s_)
            raise psycopg.Rollback()
    except psycopg.Error as e:
        if "check constraint" not in str(e):
            odd.append(str(e)[:50])
check("可能到过平台的，永远不能写成没发、撤销、准备提交（第二道保险）", odd == [], odd)

# ===== 加一种动作：只加一行 =====
SW = "insert into submit.switches(team_id,shop_id,action,is_on,daily_cap) values (1,%s,%s,true,%s)"


def clear(shop):  # 命令行：核对完这家店，放行到现在的代次
    owner.execute(
        "update submit.switches set cleared_epoch=(select epoch from submit.gate) where shop_id=%s",
        (shop,),
    )


fails(
    "加一种动作，不回答毁不毁东西，登记不进去",
    owner,
    None,
    "insert into submit.actions(action,label,old_on,put_by) values ('coupon','发优惠券','{}','upkeep')",
    want="not-null",
)
for what, cols, vals in (
    ("不写归哪一块放", "old_on", "'{}'"),
    ("不写旧系统在哪些平台上做", "put_by", "'upkeep'"),
):
    fails(
        f"加一种动作，{what}，登记不进去",
        owner,
        None,
        f"insert into submit.actions(action,label,destroys,{cols}) values ('coupon','发优惠券',false,{vals})",
        want="not-null",
    )
check(
    "现在九种动作，各归哪一块放：价、库存、资料、停用、删除归 upkeep，上架、跟卖、换 SKU 归 publish",
    rows(web, 1, "select put_by, array_agg(action order by action) from submit.actions group by 1 order by 1")
    == [("publish", ["list", "match", "resku"]), ("upkeep", ["delete", "edit", "price", "price_stock", "retire", "stock"])],
)  # fmt: skip
fails(
    "旧系统在哪些平台上做，平台名写错，登记不进去",
    owner,
    None,
    "insert into submit.actions values ('coupon','发优惠券',false,'{walmrat}','upkeep')",
    want="没登记的平台",
)
fails(
    "已经登记的动作，把平台名改错，也被拒",
    owner,
    None,
    "update submit.actions set old_on='{walmart,zzz}' where action='price'",
    want="没登记的平台",
)
owner.execute(
    "insert into submit.actions values ('coupon','发优惠券',false,'{}','upkeep'), ('wipe','清空店铺',true,'{}','upkeep')"
)
one(web, 1, SW, (1, "coupon", None))
bn = batch("coupon", 1, epoch=2)
fails(
    "恢复备份以后新开的开关，没核对过这家店，也发不出去",
    worker,
    1,
    SEND,
    (b"t", bn, "prepared"),
    want="没有放行",
)
clear(1)
send(bn)
to(bn, "sent", ", feed_id='C1'", "编号")
one(
    worker, 1, "update submit.submission_items set receipt='accepted' where submission_id=%s", (bn,)
)
check(
    "加一种动作只加一行：开关、待交清单、账本都能用；旧系统没有的动作不用写交接时间",
    to(bn, "closed", ", closed_at=now()", "有结果") == 1,
)
fails(
    "新加的毁东西的动作，没填每天上限也开不了",
    web,
    1,
    SW,
    (1, "wipe", None),
    want="needs_cap",
)
one(web, 1, SW, (1, "wipe", 1))
clear(1)
bw = batch("wipe", 2, epoch=2)
fails("新加的毁东西的动作，也受每天上限管", worker, 1, SEND, (b"t", bw, "prepared"), want="上限")
fails(
    "开着的开关没有上限时，不能悄悄把这个动作改成毁东西的",
    owner,
    None,
    "update submit.actions set destroys=true where action='price'",
    want="violates foreign key",
)
F = "violates foreign key"
# 搬旧数据、补记旧系统交出去还没结论的，用建表账号
one(worker, 1, "delete from submit.pending_changes where action='coupon'")
OLD = "insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by,submission_id) values (1,1,%s,%s,'coupon','{}','旧系统',%s)"
REM = "insert into submit.removals(team_id,shop_id,listing_id,action,sources,reason,made_by,state,settled_at) values (1,1,%s,'delete','{person}','旧系统删的','旧系统','gone',now()) returning id"
check(
    "补记旧系统交过的：建表账号能占住商品、收口以后放开，也能把删完的直接记成了结的；网页一样都不行",
    one(owner, None, OLD, (f"listing:{l1}", l1, bn)) == 1
    and one(owner, None, "delete from submit.pending_changes where action='coupon'") == 1
    and one(owner, None, REM, (l1,)) > 0,
)
# 用它的那一块拆了，动作停用
STOP = "update submit.actions set stopped=true where action='coupon'"
WAIT = "insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by,submission_id) values (1,1,%s,%s,'coupon','{}','甲',%s)"
one(worker, 1, "delete from submit.pending_changes where action='coupon'")
one(web, 1, WAIT, (f"listing:{l1}", l1, None))
fails("待交清单里还有在等的，这个动作停用不了，先清完", owner, None, STOP, want=F)
one(worker, 1, "delete from submit.pending_changes where action='coupon'")
one(worker, 1, WAIT, (f"listing:{l1}", l1, bn))
fails("还有占着位的，也停用不了", owner, None, STOP, want=F)
one(worker, 1, "delete from submit.pending_changes where action='coupon'")
owner.execute(STOP)
fails("停用了的动作，网页放不进待交清单", web, 1, WAIT, (f"listing:{l1}", l1, None), want=F)
fails(
    "停用了的动作，后台也占不了位，所以发不出去", worker, 1, WAIT, (f"listing:{l1}", l1, bn), want=F
)
check(
    "停用以后，账本里交过的一条不少，照样查得到是什么动作；别的动作照常",
    rows(web, 1, "select a.label, s.state, (select count(*) from submit.submission_items i where i.submission_id=s.id) from submit.submissions s join submit.actions a using (action) where s.id=%s", (bn,)) == [("发优惠券", "closed", 1)]
    and one(owner, None, "select count(*) from submit.actions where stopped") == 1,
)  # fmt: skip
owner.execute("update submit.actions set stopped=false where action='coupon'")
fails("没登记的动作，开不了开关", web, 1, SW, (3, "zzz", None), want=F)
fails(
    "没登记的动作，装不了批",
    worker,
    1,
    "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'zzz','feed','zzz',2,1,'\\x01','f','x')",
    want="没登记的动作",
)
fails(
    "没登记的动作，放不进待交清单",
    web,
    1,
    HOLD,
    ("zzz", None, l1),
    want=F,
)

# ===== eBay 的店：同一张登记表、同一本账、同一套开关 =====
eb = one(
    web,
    1,
    "insert into shops.shops(team_id,platform,name,external_id,status) values (1,'ebay','甲的易贝店','E1','active') returning id",
)
check(
    "旧系统没碰过 eBay，开关不用写交接时间就能开",
    one(web, 1, SW, (eb, "price", None)) == 1,
)
clear(eb)
fails(
    "沃尔玛的店同一个动作，还是要写",
    web,
    1,
    SW,
    (3, "edit", None),
    want="没写明旧系统已经停了",
)
fails("eBay 的店要删商品，一样要填每天上限", web, 1, SW, (eb, "delete", None), want="needs_cap")
e1 = one(worker, 1, LS, (1, eb, "EB-1"))
one(web, 1, HOLD, ("price", None, e1))
with Tx(worker, 1) as k:
    be = k.execute(
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,%s,'price','direct','ebay.revise',2,1,'\\x02','f','装好了') returning id",
        (eb,),
    ).fetchone()[0]
    k.execute(ITEM, (0, e1, be))
    k.execute(
        "update submit.pending_changes set submission_id=%s where listing_id=%s and action='price'",
        (be, e1),
    )
send(be)
one(
    worker, 1, "update submit.submission_items set receipt='accepted' where submission_id=%s", (be,)
)
check(
    "eBay 的店从待交清单走到收口，表一个字不改，流水也在",
    to(be, "closed", ", closed_at=now()", "当场回的") == 1
    and rows(
        web,
        1,
        "select to_state from submit.submission_events where submission_id=%s order by id",
        (be,),
    )
    == [("prepared",), ("sending",), ("closed",)],
)

# ===== 店、商品、写着对着谁，三样要对得上 =====
o3 = one(worker, 1, LS, (1, 3, "ONE"))  # 甲二店也有一个同名的
PC = "insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by) values (1,%s,%s,%s,%s,'{}','甲')"
F3 = "violates foreign key"
fails(
    "甲二店的商品写成甲店的，网页放不进待交清单：不然会从甲店的开关发出去",
    web,
    1,
    PC,
    (1, f"listing:{o3}", o3, "delete"),
    want=F3,
)
fails(
    "待删清单也一样，店写错放不进去",
    web,
    1,
    "insert into submit.removals(team_id,shop_id,listing_id,action,sources,reason,made_by) values (1,1,%s,'delete','{person}','x','甲')",
    (o3,),
    want=F3,
)
for n, about, lid in (
    ("写着对着这一个，编号填的是另一个", f"listing:{l1}", l2),
    ("写着对着在卖的，编号空着", f"listing:{l1}", None),
    ("填了在卖编号，却写着对着一条消息", "message:5", l1),
):
    fails(f"{n}，被拒", web, 1, PC, (1, about, lid, "edit"), want="check")
fails(
    "改价只能对着在卖的商品，对着一条消息放不进来",
    web,
    1,
    PC,
    (1, "message:5", None, "price"),
    want=F3,
)
SI = "insert into submit.submission_items(month,submission_id,seq,team_id,shop_id,about,listing_id,sku,want) select month,id,9,1,%s,%s,%s,'s','{}' from submit.submissions where id=%s"
bq = batch(epoch=2)
fails(
    "别的店的商品，写成这家店的，进不了账本",
    worker,
    1,
    SI,
    (1, f"listing:{o3}", o3, bq),
    want=F3,
)
fails(
    "别的店的商品，照实写，也进不了这家店的这一批",
    worker,
    1,
    SI,
    (3, f"listing:{o3}", o3, bq),
    want="店不一样",
)
fails(
    "账本里填的编号和写着对着谁的不一样，被拒",
    worker,
    1,
    SI,
    (1, f"listing:{l1}", l2, bq),
    want="check",
)


def prepared(act, shop, epoch, *abouts, run=None, ch="feed"):
    """装一批没有在卖编号的，只写进账本，不占位。"""
    with Tx(worker, 1) as k:
        s = k.execute(
            "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,%s,%s,%s,%s,%s,%s,%s,'f','装好了') returning id",
            (shop, act, ch, act, epoch, len(abouts), uuid.uuid4().bytes),
        ).fetchone()[0]
        for i, about in enumerate(abouts):
            k.execute(
                "insert into submit.submission_items(month,submission_id,seq,team_id,shop_id,about,want,run_id) select month,id,%s,1,shop_id,%s,'{}',%s from submit.submissions where id=%s",
                (i, about, run, s),
            )
        return s


# ===== 占位：是不是这一家店、这一个动作、一个只算一次 =====
bo = batch(epoch=2, hold=False, n=1)
other = one(
    worker, 1, "select listing_id from submit.submission_items where submission_id=%s", (bo,)
)
one(worker, 1, HOLD, ("edit", bo, other))
fails(
    "占住的是另一种动作，发不出去",
    worker,
    1,
    SEND,
    (b"t", bo, "prepared"),
    want="占住",
)
with Tx(worker, 1) as k:
    bt = k.execute(
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,1,'price','feed','price',2,2,'\\x31','f','装好了') returning id"
    ).fetchone()[0]
    twice = k.execute(LS, (1, 1, "TWICE")).fetchone()[0]
    k.execute(ITEM, (0, twice, bt))
    k.execute(ITEM, (1, twice, bt))
    k.execute(HOLD, ("price", bt, twice))
fails(
    "同一个商品在一批里写了两遍，发不出去",
    worker,
    1,
    SEND,
    (b"t", bt, "prepared"),
    want="写了两遍",
)

# ===== 没有在卖编号的动作：同一本账、同一套保护 =====
owner.execute(
    "insert into submit.actions values ('ad_plan','改广告计划',false,'{}','ads','ad_plan'), ('ad_stop','停广告计划',true,'{}','ads','ad_plan')"
)
for act, cap in (("ad_plan", None), ("ad_stop", 1)):
    one(web, 1, SW, (1, act, cap))
fails(
    "停广告计划也是毁东西的，没填每天上限开不了", web, 1, SW, (3, "ad_stop", None), want="needs_cap"
)
fails(
    "改广告计划，对着在卖的商品，放不进来", web, 1, PC, (1, f"listing:{l1}", l1, "ad_plan"), want=F3
)
fails("没写清对着哪一类的，放不进来", web, 1, PC, (1, "9", None, "ad_plan"), want="violates")
one(web, 1, PC, (1, "ad_plan:9", None, "ad_plan"))
fails(
    "同一个广告计划，两条在等，被拒",
    web,
    1,
    PC,
    (1, "ad_plan:9", None, "ad_plan"),
    want="pending_waiting",
)
TWICE = "同一个广告计划写成两家店，{}，第二条被拒：不然两家店各交一遍"
fails(TWICE.format("都在等"), web, 1, PC, (3, "ad_plan:9", None, "ad_plan"), want="pending_waiting")
TAKE = "update submit.pending_changes set submission_id=%s where about=%s and action=%s and submission_id is null"
a1 = prepared("ad_plan", 1, 2, "ad_plan:9")
fails(
    "恢复备份以后，没核对过的店，没有在卖编号的也发不出去",
    worker,
    1,
    SEND,
    (b"t", a1, "prepared"),
    want="没有放行",
)
clear(1)
fails("广告计划没占住的，发不出去", worker, 1, SEND, (b"t", a1, "prepared"), want="占住")
fails("广告计划，网页也放不上路", web, 1, TAKE, (a1, "ad_plan:9", "ad_plan"), want="只有后台")
one(worker, 1, TAKE, (a1, "ad_plan:9", "ad_plan"))
fails(
    TWICE.format("都在路上"),
    worker,
    1,
    "insert into submit.pending_changes(team_id,shop_id,about,action,want,set_by,submission_id) values (1,3,'ad_plan:9','ad_plan','{}','甲',%s)",
    (a1,),
    want="pending_on_way",
)
check("占住了，就能发", send(a1) == 1)
to(a1, "sent", ", feed_id='AD1'", "编号")
one(
    worker,
    1,
    "update submit.submission_items set receipt='accepted', effect='effective' where submission_id=%s",
    (a1,),
)
check(
    "没有在卖编号的动作，从准备、发、到收口走得完，流水也在",
    to(a1, "closed", ", closed_at=now()", "有结果") == 1
    and [
        x[0]
        for x in rows(
            web,
            1,
            "select to_state from submit.submission_events where submission_id=%s order by id",
            (a1,),
        )
    ]
    == ["prepared", "sending", "sent", "closed"],
)
a2 = prepared("ad_plan", 1, 2, "ad_plan:10")
one(
    worker,
    1,
    "insert into submit.pending_changes(team_id,shop_id,about,action,want,set_by,submission_id) values (1,3,'ad_plan:10','ad_plan','{}','甲',%s)",
    (a2,),
)
fails("占住的是另一家店的，发不出去", worker, 1, SEND, (b"t", a2, "prepared"), want="占住")
for x in (11, 12):
    one(web, 1, PC, (1, f"ad_plan:{x}", None, "ad_stop"))
a3 = prepared("ad_stop", 1, 2, "ad_plan:11", "ad_plan:12")
for x in (11, 12):
    one(worker, 1, TAKE, (a3, f"ad_plan:{x}", "ad_stop"))
fails(
    "每天上限 1 个，一次停两个广告计划，发不出去",
    worker,
    1,
    SEND,
    (b"t", a3, "prepared"),
    want="上限",
)
owner.execute("update submit.gate set epoch=3")
fails("再恢复一次备份，装好的发不出去", worker, 1, SEND, (b"t", a3, "prepared"), want="恢复备份")
check(
    "平台那边查到其实交过：能补记，也算进当天",
    one(
        worker,
        1,
        "update submit.submissions set state='unknown', posts=1, deadline_at=now()+interval '1 day', fact='平台查到' where id=%s",
        (a3,),
    )
    == 1
    and one(web, 1, "select sum(used) from submit.destroy_days where action='ad_stop'") == 2,
)
owner.execute("update submit.gate set epoch=2")
nod = one(
    web,
    1,
    "insert into work.runs(team_id,kind,by_whom,click_id,needs_nod,total) values (1,'ad_stop','成员',gen_random_uuid(),true,1) returning id",
)
one(
    web,
    1,
    "insert into work.run_items(month,run_id,seq,team_id,target_type,target_key,want) select month,id,1,1,'ad_plan','13','{}' from work.runs where id=%s",
    (nod,),
)
START = "update work.runs set state='queued' where id=%s"
fails("成员要停广告计划，管理员没点头，开始不了", web, 1, START, (nod,), want="没写是谁点的")
check(
    "点了头就能开始",
    one(
        web,
        1,
        "update work.runs set state='queued', nod_by='管理员', nod_at=now() where id=%s",
        (nod,),
    )
    == 1,
)

# ===== 换过去满 14 天，旧系统确定不用了 =====
owner.execute("update submit.gate set epoch=1")
owner.execute("update submit.actions set old_on='{}'")
s5 = one(web, 1, "insert into shops.shops(team_id,name) values (1,'甲新店') returning id")
one(web, 1, SW, (s5, "price", None))
l5 = one(worker, 1, LS, (1, s5, "NEW-1"))
with Tx(worker, 1) as k:
    bs = k.execute(
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (1,%s,'price','feed','price',1,1,'\\x03','f','装好了') returning id",
        (s5,),
    ).fetchone()[0]
    k.execute(ITEM, (0, l5, bs))
    k.execute(HOLD, ("price", bs, l5))
check("以后新登记的店，没恢复过备份的话，网页自己打开开关就能发，不用敲命令", send(bs) == 1)
owner.execute("update submit.gate set epoch=2")

# ===== 团队之间不能串 =====
MON = "date_trunc('month',now() at time zone 'utc')::date"
for n, c, sql in (
    (
        "提交开关挂到别人的店",
        web,
        "insert into submit.switches(team_id,shop_id,action) values (2,1,'edit')",
    ),
    (
        "待交清单挂到别人的商品",
        web,
        f"insert into submit.pending_changes(team_id,shop_id,about,listing_id,action,want,set_by) values (2,2,'listing:{l1}',{l1},'edit','{{}}','x')",
    ),
    (
        "没有在卖编号的，挂到别人的店",
        web,
        "insert into submit.pending_changes(team_id,shop_id,about,action,want,set_by) values (2,1,'ad_plan:9','ad_plan','{}','x')",
    ),
    (
        "提交账挂到别人的店",
        worker,
        "insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,fact) values (2,1,'price','feed','price',2,1,'\\x55','f','x')",
    ),
    (
        "提交明细挂到别人的批次",
        worker,
        f"insert into submit.submission_items(month,submission_id,seq,team_id,shop_id,about,want) values ({MON},{b4},7,2,2,'note:1','{{}}')",
    ),
    (
        "待删清单挂到别人的商品",
        web,
        f"insert into submit.removals(team_id,shop_id,listing_id,action,sources,reason,made_by) values (2,2,{l1},'delete','{{person}}','x','乙')",
    ),
):
    fails(n + "，被拒", c, 2, sql, want=F)

# ===== 待删清单 =====
RM = "insert into submit.removals(team_id,shop_id,listing_id,action,sources,reason,made_by,state,state_why) values (%s,%s,%s,%s,%s,'断货 15 天','定时',%s,%s) returning id"
sub_ = boss.execute(
    "select id, month from submit.submissions where team_id=1 and shop_id=1 order by id limit 1"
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
        "update submit.removals set action='delete', sources=sources||'{review}' where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "来源写名单外的，被拒",
    web,
    1,
    "update submit.removals set sources='{zzz}' where id=%s",
    (rm1,),
    want="没登记的来源",
)
owner.execute("insert into submit.removal_sources values ('price_war','对手太便宜','money')")
check(
    "多一个提议删除的来源，只加一行",
    one(
        web,
        1,
        "update submit.removals set sources=sources||'{price_war}' where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "待删清单只收毁东西的动作，改价放不进来",
    web,
    1,
    "update submit.removals set action='price' where id=%s",
    (rm1,),
    want=F,
)
fails(
    "网页不能把它说成已经发出去",
    web,
    1,
    "update submit.removals set state='sent' where id=%s",
    (rm1,),
    want="只有后台能写",
)
for way in ("gone", "no_effect"):
    fails(
        f"没发过的，网页也不能直接写成 {way}：店里实际怎样，只有后台能写",
        web,
        1,
        f"update submit.removals set state='{way}', state_why='x', settled_at=now() where id=%s",
        (rm1,),
        want="只有后台能写",
    )
for what, sql in (
    ("提交编号", "submission_id=1"),
    ("几点发的", "sent_at=now()"),
    ("等到几点", "wait_until=now()"),
    ("谁提的", "made_by='别人'"),
):
    fails(
        f"待删清单上的{what}，网页写不了",
        web,
        1,
        f"update submit.removals set {sql} where id=%s",
        (rm1,),
        want=NO,
    )
fails(
    "没有提交编号，后台也不能说发出去了",
    worker,
    1,
    "update submit.removals set state='sent', sent_at=now() where id=%s",
    (rm1,),
    want="check",
)
check(
    "后台写上提交编号就行",
    one(
        worker,
        1,
        "update submit.removals set state='sent', submission_id=%s, month=%s, sent_at=now() where id=%s",
        (*sub_, rm1),
    )
    == 1,
)
fails(
    "已经发出去的，网页撤不了",
    web,
    1,
    "update submit.removals set state='dropped', state_why='不删了', settled_at=now() where id=%s",
    (rm1,),
    want="只有后台能写",
)
fails(
    "没生效要写原因",
    worker,
    1,
    "update submit.removals set state='no_effect', settled_at=now() where id=%s",
    (rm1,),
    want="check",
)
check(
    "发出去没生效、转给人看，占着位子",
    one(
        worker,
        1,
        "update submit.removals set state='look', state_why='店里还在' where id=%s",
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
    "记的是哪个商品，以后不能改，后台也一样",
    worker,
    1,
    "update submit.removals set listing_id=listing_id+1 where id=%s",
    (rm1,),
    want="不能改",
)
check(
    "人撤掉要写原因和时间",
    one(
        web,
        1,
        "update submit.removals set state='dropped', state_why='留着', settled_at=now() where id=%s",
        (rm1,),
    )
    == 1,
)
fails(
    "了结的不能改回来",
    web,
    1,
    "update submit.removals set state='ready', settled_at=null where id=%s",
    (rm1,),
    want="已经了结",
)
fails(
    "新的一条不能直接写成已经没了",
    web,
    1,
    "insert into submit.removals(team_id,shop_id,listing_id,action,sources,reason,made_by,state) values (1,1,%s,'delete','{person}','x','甲','gone')",
    (l1,),
    want="只能从",
)
check(
    "了结以后可以另起一条", one(web, 1, RM, (1, 1, l1, "delete", ["person"], "ready", None)) > rm1
)
fails("没有来源的，存不进去", web, 1, RM, (1, 1, l1, "delete", [], "look", "x"), want="check")
fails("待删清单不能删行", web, 1, "delete from submit.removals", want="permission denied")
ER = "insert into submit.submission_errors(month,submission_id,team_id,seq,code,field,note) values (%s,%s,1,1,'ERR_1','brand','虚构的报错')"
fails("报错明细网页写不了", web, 1, ER, (sub_[1], sub_[0]), want="permission denied")
check("报错明细后台能写", one(worker, 1, ER, (sub_[1], sub_[0])) == 1)

# ===== 反复问的几句，各走自己的小索引 =====
pretend(
    """insert into submit.submissions(team_id,shop_id,action,channel,endpoint,epoch,item_count,content_hash,body_path,state,posts,http_status,feed_id,deadline_at,closed_at)
       select 1,1,'price','feed','price',1,1,'\\x00','f', case when g%%400=0 then 'refused' else 'closed' end, 1, 400, 'BULK'||g, now(), now() from generate_series(1,20000) g"""
)
pretend(
    """insert into submit.submission_items(month,submission_id,seq,team_id,shop_id,about,want,run_id,effect)
       select date_trunc('month',now() at time zone 'utc')::date, 0, g, 1, 1, 'ad_plan:'||g%%5000, '{}', 1000+g/100, 'effective' from generate_series(1,30000) g"""
)
boss.execute("analyze submit.submissions, submit.submission_items")
NOW = time.strftime("%Y%m", time.gmtime())
wrong = {}
for what, index, sql in (
    (
        "待办：交给沃尔玛没下文",
        "submissions_unseen",
        "select id from submit.submissions where team_id=1 and state in ('refused','unconfirmed') and seen_at is null order by id desc limit 50",
    ),
    (
        "记录页：一张单交了几个、变了几个",
        "run_id_idx",
        f"select count(*), count(*) filter (where effect='effective') from submit.submission_items where team_id=1 and run_id=1200 and month={MON}",
    ),
    (
        "在卖详情：这一个交过几次",
        "about_month_idx",
        "select * from submit.submission_items where team_id=1 and about='ad_plan:77' order by month desc limit 50",
    ),
):
    plan = "\n".join(x[0] for x in rows(web, 1, "explain " + sql))
    if index not in plan or re.search(rf"Seq Scan on (submissions|submission_items_{NOW})", plan):
        wrong[what] = plan
check("没下文的、一张单的结果、一个东西交过几次，都不翻整张表", wrong == {}, wrong)

bad_values(
    """submit.actions.action=大写;submit.actions.put_by=A B;submit.actions.about_kind=A B;submit.pending_changes.about=没有冒号;submit.submission_items.about=没有冒号;submit.switches.daily_cap=0;
    submit.submissions.channel=zzz;submit.submissions.state=zzz;submit.submissions.item_count=0;submit.submissions.posts=3;submit.submission_items.receipt=zzz;
    submit.submission_items.effect=zzz;submit.removals.state=zzz;submit.removals.reason=;submit.destroy_days.used=-1;submit.gate.only_row=false"""
)
isolated("submit")
rights(
    "submit",
    """switches(team_id,shop_id,action,is_on,daily_cap) team insert
       switches(is_on,daily_cap) team update
       pending_changes team insert update delete
       removals(team_id,shop_id,listing_id,action,sources,reason,detail,state,state_why,week,made_by) team insert
       removals(action,sources,reason,detail,state,state_why,week,settled_at) team update
       removals worker insert update
       submissions worker insert
       submissions(state,fact,posts,token_hash,probe1_at,probe2_at,http_status,feed_id,deadline_at,not_before,closed_at) worker update
       submissions(seen_by,seen_at) team update
       submission_items worker insert
       submission_items(receipt,receipt_note,receipt_at,error_code,raw_status,effect,effect_at) worker update
       submission_errors worker insert""",
)
done()
