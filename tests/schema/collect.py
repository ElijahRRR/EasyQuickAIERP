"""模块 collect：登记表、批次、发活、收件箱、调快慢、文件。采集接口用的是 col 这个账号，写入者是 put。

按关键词搜、按卖家搜，这里只试登记和发活：种类和用途对不对得上，没有进程会做的不挡别人。
排队、写进库、没搜成怎么记、接着采详情，在 apply.py，两种都试。搜索页怎么打开、怎么翻页还没做，见 sim/pipeline/README.md 最后。
"""
# ruff: noqa: E501

import time

import psycopg

from tests.schema.build import SCHEMA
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
    new_uuid,
    one,
    owner,
    pretend,
    put,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
B = "insert into collect.batches(team_id,kind,purpose,lane,state,n_total,site,scope) values (%s,%s,%s,%s,'running',%s,'US','10001') returning id"
PK = "insert into collect.packages(team_id,batch_id,lane,kind,purpose,site,scope,keys,need_after) values (%s,%s,%s,%s,%s,'US','10001',%s,now()) returning id"


def batch(team=1, purpose="upload", lane=1, n=2, kind="product"):
    return one(web, team, B, (team, kind, purpose, lane, n))


def pack(b, *keys, team=1, purpose="upload", lane=1, kind="product"):
    return one(web, team, PK, (team, b, lane, kind, purpose, list(keys)))


def claim(who="w1", lanes=(0, 1, 2), c=None, sweep=True):
    """领一包，返回那一行；领不到是空。sweep 是要不要顺手把到点没有回音的收回来。"""
    with Tx(c or col) as k:
        r = k.execute(
            "select id, team_id, batch_id, keys, state, lease, worker, ready_at - now() = interval '2 minutes' from collect.claim(%s,%s::smallint[],p_sweep=>%s)",
            (who, list(lanes), sweep),
        ).fetchall()
        return r[0] if r else None


def state(p):
    return one(boss, None, "select state from collect.packages where id=%s", (p,))


# ===== 登记表：加一种只加一行 =====
owner.execute("insert into collect.kinds values ('review_page', '评论页', '{stars,texts}')")
owner.execute(
    "insert into collect.purposes values ('review_watch','盯评论','money','review_page',2,'{stars}','7 days',4,20,true)"
)
owner.execute("insert into collect.reasons values ('login_wall','要登录才能看',false,30,3,'pages')")
bn = batch(purpose="review_watch", kind="review_page", lane=2, n=1)
check(
    "多采一种、为另一个目的采、多一种没采到的原因，各加一行，批次和包就能用",
    pack(bn, "K1", purpose="review_watch", kind="review_page", lane=2) > 0
    and one(
        put,
        None,
        "insert into collect.batch_log(month,batch_id,scope,key,team_id,outcome,reason) select month,id,'10001','K1',1,'failed','login_wall' from collect.batches where id=%s",
        (bn,),
    )
    == 1,
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (bn,))
fails(
    "没登记的用途，建不了批次",
    web,
    1,
    B,
    (1, "product", "zzz", 1, 1),
    want="violates foreign key",
)
fails(
    "没登记的种类，建不了批次", web, 1, B, (1, "zzz", "upload", 1, 1), want="violates foreign key"
)
fails(
    "用途和种类对不上（上传名单却去采卖家），被拒",
    web,
    1,
    B,
    (1, "seller", "upload", 1, 1),
    want="violates foreign key",
)
fails(
    "“必须有的”里写了这一种采不到的，或者写错一个字，当场被拒",
    owner,
    None,
    "update collect.purposes set needs='{title,prcie}' where purpose='upload'",
    want="采不到的",
)
fails(
    "一次就定的原因，不许又说要减速、要再试",
    owner,
    None,
    "insert into collect.reasons values ('x','x',true,5,3,'pages')",
    want="check",
)
check(
    "被拦的和页面缺东西的分开数：前一种减每秒几页，过半全停；后一种减半试一次",
    rows(
        web,
        1,
        "select slows, array_agg(code order by code) from collect.reasons where code in ('blocked','captcha','challenge','thin_page') group by 1 order by 1",
    )
    == [("half", ["thin_page"]), ("pages", ["blocked", "captcha", "challenge"])],
)
fails(
    "登记表程序自己改不了",
    worker,
    1,
    "update collect.purposes set max_requests=200",
    want="permission denied",
)
check(
    "审单的单独一条道，排在人点的和每天例行的前面",
    rows(
        web,
        1,
        "select purpose, lane from collect.purposes where purpose in ('order_check','upload','daily') order by lane",
    )
    == [("order_check", 0), ("upload", 1), ("daily", 2)],
)

# ===== 批次 =====
fails(
    "采集批次挂到别人的店，被拒",
    web,
    2,
    "insert into collect.batches(team_id,shop_id,kind,purpose,lane,site) values (2,1,'product','daily',2,'US')",
    want="violates foreign key",
)
fails(
    "团队编号写错成没有的团队（采集批次），被拒",
    web,
    99,
    B,
    (99, "product", "upload", 1, 1),
    want="violates foreign key",
)
NO = "insert into collect.batches(team_id,kind,purpose,lane,no,site,options) values (%s,'keyword','keyword',1,'C20270103-01','US','{\"shot\":true}') returning id"
one(web, 1, NO, (1,))
fails("同一个团队的批次号不重复", web, 1, NO, (1,), want="batches_team_id_no_key")
check("别的团队可以用同一个批次号", one(web, 2, NO, (2,)) > 0)
fails(
    "不写去哪个站点采，建不了批次",
    web,
    1,
    "insert into collect.batches(team_id,kind,purpose,lane) values (1,'product','upload',1)",
    want="not-null",
)
b1 = batch(n=5)
fails(
    "认不出的只存前 100 个，不把整份坏名单塞进来",
    web,
    1,
    "update collect.batches set bad_sample=array_fill('x'::text, array[101]) where id=%s",
    (b1,),
    want="check",
)
FIN = "update collect.batches set state='done', n_ok=%s, n_partial=%s, n_gone=%s, n_failed=%s, finished_at=now() where id=%s"
fails(
    "数对不上，不许说做完了：要 5 个，只有 4 个有结果",
    put,
    None,
    FIN,
    (1, 1, 1, 1, b1),
    want="check",
)
fails("有结果的比要采的还多，也不许说做完", put, None, FIN, (3, 1, 1, 1, b1), want="check")
check(
    "刚采过直接用的也算一个：五个数加起来等于总数，才算做完",
    one(web, 1, "update collect.batches set n_reused=1 where id=%s", (b1,)) == 1
    and one(web, 1, "update collect.batches set filled_at=now() where id=%s", (b1,)) == 1
    and one(put, None, FIN, (1, 1, 1, 1, b1)) == 1,
)
bw = batch(n=1)
ROWS = "update collect.batches set list_rows=%s, filled_rows=%s, filled_at=now() where id=%s"
fails(
    "名单一共 10 行，才排到第 9 行，不许说排完了",
    web,
    1,
    ROWS,
    (10, 9, bw),
    want="list_not_finished",
)
fails(
    "排到的行数比名单还多，还没说排完也不行",
    web,
    1,
    "update collect.batches set list_rows=%s, filled_rows=%s where id=%s",
    (10, 11, bw),
    want="check",
)
check("排到最后一行才能说排完了", one(web, 1, ROWS, (10, 10, bw)) == 1)
b0 = batch(n=1)
fails(
    "名单还没排完，数凑齐了也不许说做完",
    put,
    None,
    FIN,
    (1, 0, 0, 0, b0),
    want="check",
)
fails(
    "做完的一批，不能再改回去",
    web,
    1,
    "update collect.batches set state='running' where id=%s",
    (b1,),
    want="已经结束",
)
b2 = batch()
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b2,))
fails(
    "已经取消的一批，写入者不能改成做完",
    put,
    None,
    FIN,
    (2, 0, 0, 0, b2),
    want="已经结束",
)
for what, sql in (
    ("批次的状态", "update collect.batches set state='done'"),
    ("批次的总数", "update collect.batches set n_total=1"),
    ("批次是哪个团队的", "update collect.batches set team_id=2"),
    ("要采的商品", "update collect.packages set keys='{X}'"),
    ("包是哪个团队的", "update collect.packages set team_id=2"),
):
    fails(f"采集接口改{what}，被拒", col, None, sql, want="permission denied")
fails(
    "写入者把批次改到别的团队，被拒",
    put,
    None,
    "update collect.batches set team_id=2",
    want="permission denied",
)

# ===== 包 =====
b3 = batch(n=3)
p3 = pack(b3, "B0A", "B0B", "B0C")
fails(
    "往别人的采集批次里排，被拒",
    web,
    2,
    PK,
    (2, b3, 1, "product", "upload", ["B0D"]),
    want="violates foreign key",
)
for what, keys in (
    ("同一个编号写两遍", ["B0A", "B0A"]),
    ("编号是空的", ["B0A", None]),
    ("一个编号都没有", []),
    ("超过 100 个", [f"K{i}" for i in range(101)]),
):
    fails(f"一包里{what}，被拒", web, 1, PK, (1, b3, 1, "product", "upload", keys), want="check")
fails(
    "还有编号没结果，不许把包说成做完",
    put,
    None,
    "update collect.packages set state='done' where id=%s",
    (p3,),
    want="check",
)
fails(
    "没写是谁领走的，不许算领走",
    col,
    None,
    "update collect.packages set state='leased' where id=%s",
    (p3,),
    want="check",
)
fails(
    "网页改不了包，要停要撤只能改批次",
    web,
    1,
    "update collect.packages set state='held'",
    want="permission denied",
)

# ===== 谁在采 =====
LN = "insert into collect.lines(line,label,proxy_sealed,max_pages_per_s,max_opens_per_s,max_in_flight) values (%s,'一号线路','\\x01',5,5,50)"
WK = "insert into collect.workers(worker,token_hash,kinds,line,created_by) values (%s,sha256(%s::bytea),%s,'a','甲')"
one(worker, 1, LN, ("a",))
one(worker, 1, WK, ("w1", b"t1", ["product", "keyword"]))
one(worker, 1, WK, ("w2", b"t2", ["seller"]))
for what, sql in (
    ("加一条线路", LN.replace("%s", "'b'")),
    ("关掉一条线路", "update collect.lines set is_on=false"),
    ("换掉代理", "update collect.lines set proxy_sealed='\\x09'"),
    ("放开上限", "update collect.lines set max_pages_per_s=99"),
    ("临时放开", "update collect.lines set open_until=now()"),
    ("点“看过了”", "update collect.lines set accepted_at=now()"),
    ("改跑稳的快慢", "update collect.lines set steady_per_s=1"),
    (
        "加一个采集进程",
        WK.replace("%s", "'w9'", 1).replace("%s", "'t9'", 1).replace("%s", "'{product}'"),
    ),
    ("关掉一个采集进程", "update collect.workers set is_on=false"),
):
    fails(
        f"线路和采集进程大家共用，哪个团队的网页都不能{what}", web, 2, sql, want="permission denied"
    )
fails(
    "网页读不回代理的地址",
    web,
    1,
    "select proxy_sealed from collect.lines",
    want="permission denied",
)
fails("网页整行读线路，也读不出来", web, 1, "select * from collect.lines", want="permission denied")
fails(
    "网页读不到采集口令的哈希",
    web,
    1,
    "select token_hash from collect.workers",
    want="permission denied",
)
check(
    "后台能换代理；网页能看还有哪些线路",
    one(worker, 1, "update collect.lines set proxy_sealed='\\x02' where line='a'") == 1
    and rows(web, 1, "select line, max_in_flight, is_on from collect.lines") == [("a", 50, True)],
)
check(
    "放开到几点、看过了、跑稳的快慢，后台写；网页看得见，采集接口也看得见",
    one(worker, 1, "update collect.lines set open_until=now()+interval '11 hours', accepted_at=now(), steady_per_s=12.5 where line='a'") == 1
    and [rows(c, 1, "select open_until > now(), accepted_at is not null, steady_per_s::float8 from collect.lines") for c in (web, col)] == [[(True, True, 12.5)]] * 2,
)  # fmt: skip
fails(
    "放开到几点不许写无穷大，程序读不出来",
    worker,
    1,
    "update collect.lines set open_until='infinity'",
    want="check",
)
fails(
    "采集接口只看，不改放开到几点",
    col,
    None,
    "update collect.lines set open_until=null",
    want="permission denied",
)
check(
    "采集接口读得到代理和口令",
    one(col, None, "select proxy_sealed from collect.lines") == b"\x02"
    and one(col, None, "select worker from collect.workers where token_hash=sha256('t1')") == "w1",
)
fails(
    "两个进程用同一个口令，被拒", worker, 1, WK, ("w3", b"t1", ["product"]), want="token_hash_key"
)
fails(
    "采集接口不能给自己换口令、换种类",
    col,
    None,
    "update collect.workers set kinds='{seller}'",
    want="permission denied",
)

# ===== 领活 =====
IN = "insert into collect.inbox(day,submit_id,package_id,lease,worker,lane,kind,format,n,parser_ver,body) values ((now() at time zone 'utc')::date,%s,%s,1,'w1',%s,'product','zstd-json-1',2,7,%s)"
got = claim()
check(
    "领到一包：编号、第几次发出去、谁领的都写好，不另写多久就是租 2 分钟",
    got == (p3, 1, b3, ["B0A", "B0B", "B0C"], "leased", 1, "w1", True),
    got,
)
check("领走的，别人领不到", claim() is None)
check(
    "没登记的进程、做不了这一种的进程，领不到",
    (pack(batch(), "B0E") > 0, claim("没这个人"), claim("w2")) == (True, None, None),
)
one(worker, 1, "update collect.workers set is_on=false where worker='w1'")
off1 = claim()
one(worker, 1, "update collect.workers set is_on=true where worker='w1'")
one(worker, 1, "update collect.lines set is_on=false where line='a'")
off2 = claim()
one(worker, 1, "update collect.lines set is_on=true where line='a'")
check("关掉一个进程、关掉一条线路，马上领不到活", (off1, off2) == (None, None))
owner.execute("update core.site set timeline=timeline+1")
moved = claim()
owner.execute("update core.site set timeline=timeline-1")
check("这份库没认过（恢复出来的、拷走的），一包都不发", moved is None, moved)
OFF = "insert into core.switches(module,team_id,why,by_whom) values ('collect',%s,'试','甲')"
owner.execute(OFF, (None,))
off_all = claim()
check(
    "关了采集，只是不发活；交上来的照收",
    off_all is None and one(col, None, IN, (new_uuid(), 999998, 1, b"abc")) == 1,
    off_all,
)
owner.execute("delete from core.switches")
boss.execute("truncate collect.inbox")
today = one(boss, None, "select (now() at time zone 'utc')::date")
BOX = f"collect.inbox_{today:%Y%m%d}"
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p3,))
owner.execute(f"alter table collect.inbox detach partition {BOX}")
shut = (claim(), state(p3))
owner.execute(
    f"alter table collect.inbox attach partition {BOX} for values from ('{today}') to (date '{today}'+1)"
)
pretend("update collect.packages set ready_at=now()+interval '2 minutes' where id=%s", (p3,))
check(
    "收件箱今天的小表不在，采了也收不进来：一包都不发，到点的也不收回来重发",
    shut == (None, "leased"),
    shut,
)
for t in (1, 2):
    pack(batch(team=t, n=1), f"B0F{t}", team=t)
owner.execute(OFF, (1,))
off_one = [claim(), claim()]
owner.execute("delete from core.switches")
check(
    "只对一个团队关，跳过它，别的团队照发",
    off_one[0][1] == 2 and off_one[1] is None,
    off_one,
)
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p3,))
one(
    put,
    None,
    "update collect.packages set keys='{B0C}', n_done=2 where id=%s",
    (p3,),
)
seen = [claim(), claim()]
late = next((x for x in seen if x and x[0] == p3), None)
check(
    "到点没交齐的再发出去，只发剩下的，次数加一",
    late is not None and (late[3], late[5]) == (["B0C"], 2),
    seen,
)
one(
    col,
    None,
    IN,
    (new_uuid(), p3, 1, b"abc"),
)
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p3,))
kept = [claim(), claim()]
one(put, None, "update collect.inbox set state='done'")
free = claim()
check(
    "交上来了、写入者还没写的，到点也不再发出去；写完了还剩的才再发",
    not any(x and x[0] == p3 for x in kept) and (free[0], free[5]) == (p3, 3),
    (kept, free),
)
boss.execute("truncate collect.inbox")
check(
    "采集接口能把领走的还回来",
    one(
        col,
        None,
        "update collect.packages set state='ready', ready_at=now() where id=%s and worker='w1' and lease=3",
        (p3,),
    )
    == 1,
)
boss.execute("truncate collect.packages, collect.turns")

# 续租：进程报数的时候往后推
RENEW = "select collect.renew(%s,%s::bigint[],%s::integer[])"
LEFT = (
    "select round(extract(epoch from ready_at-now())/10)::int*10 from collect.packages where id=%s"
)
pl = pack(batch(n=1), "B0L")
claim()
got = []
for age, left, who, lease in (
    ("5 minutes", 40, "w1", 1),
    ("5 minutes", 90, "w1", 1),
    ("5 minutes", -10, "w1", 1),
    ("5 minutes", 40, "w2", 1),
    ("5 minutes", 40, "w1", 9),
    ("59 minutes", 30, "w1", 1),
    ("61 minutes", -60, "w1", 1),
):
    pretend(
        "update collect.packages set leased_at=now()-%s::interval, ready_at=now()+%s*interval '1 second' where id=%s",
        (age, left, pl),
    )
    one(col, None, RENEW, (who, [pl], [lease]))
    got.append(one(boss, None, LEFT, (pl,)))
check(
    "报数时续到 2 分钟，剩一半以上不用写，刚过点还没被收走的也续得上；别人的、对不上第几次发的不续；同一次领走最多续到 1 小时",
    got == [120, 90, 120, 40, 40, 60, -60],
    got,
)
fails("网页不能替采集进程续租", web, 1, RENEW, ("w1", [pl], [1]), want="permission denied")
boss.execute("truncate collect.packages, collect.turns")

# 放手：进程重启以后，上一回领走的不用等到点
LET = "select collect.let_go(%s)"
hb = batch(n=6)
h1, h2 = pack(hb, "L1", "L2"), pack(hb, "L3", "L4")
claim()
claim("w1")
h3 = pack(hb, "L5")
one(worker, 1, "update collect.workers set kinds='{product,seller}' where worker='w2'")
claim("w2")
n = one(col, None, LET, ("w1",))
got = [claim(), claim(), claim()]
check(
    "进程重启先放手：自己的两包马上又能领，算第二次；别人手上的不动",
    n == 2
    and [x and (x[0], x[5]) for x in got] == [(h1, 2), (h2, 2), None]
    and one(boss, None, "select worker from collect.packages where id=%s", (h3,)) == "w2",
    (n, got),
)
one(worker, 1, "update collect.workers set kinds='{seller}' where worker='w2'")
for who, c in (("网页", web), ("写入者", put), ("后台", worker)):
    fails(f"放手只给采集接口的账号，{who}调不了", c, 1, LET, ("w1",), want="permission denied")
# 接口刚起来的头 30 秒：只续租，不收回
one(col, None, LET, ("w1",))
off = claim(sweep=False)
one(col, None, RENEW, ("w1", [h1], [2]))
on = claim()
check(
    "接口刚起来时不收：到点的谁都领不走，还活着的趁这一会儿续上；过后再收，只收没续上的",
    off is None and state(h1) == "leased" and state(h2) == "silent" and on is None,
    (off, state(h1), state(h2), on),
)
boss.execute("truncate collect.packages, collect.turns, collect.batches cascade")

# 没有回音：头一次整包再发，又没有就等着拆
hb = batch(n=9)
h1, h2, h3 = pack(hb, "S1", "S2"), pack(hb, "S3"), pack(hb, "S4", "S5")
seen = []
for _ in range(3):
    seen.append([x and (x[0], x[5]) for x in (claim(), claim(), claim(), claim())])
    one(col, None, LET, ("w1",))
claim(lanes=())
check(
    "没有回音的，头一次整包再发；第二次就停在那里等着拆；只有一个的没法拆，单独再发一次才停",
    seen == [[(h1, 1), (h2, 1), (h3, 1), None], [(h1, 2), (h2, 2), (h3, 2), None], [(h2, 3), None, None, None]]
    and [state(x) for x in (h1, h2, h3)] == ["silent"] * 3,
    (seen, [state(x) for x in (h1, h2, h3)]),
)  # fmt: skip
pretend("update collect.packages set state='ready' where batch_id=%s", (hb,))
h4 = pack(hb, "S6")
got = [claim(), claim(), claim()]
check(
    "可疑的，一个进程手上只拿一包，别的照领：不然弄死进程的只是一个，好的也跟着一路拆到底",
    [x and x[0] for x in got] == [h1, h4, None],
    got,
)
one(col, None, IN, (new_uuid(), h1, 1, b"abc"))
check("手上那包可疑的交上来了，就能再拿一包", (claim() or [0])[0] == h3)
boss.execute("truncate collect.inbox")
one(web, 1, "update collect.batches set state='stopped' where id=%s", (hb,))
one(col, None, LET, ("w1",))
claim(lanes=())
mid = [state(x) for x in (h1, h2, h3, h4)]
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (hb,))
claim(lanes=())
check(
    "停着的一批，又没有回音的照样等着拆，头一次的先不收；一撤，全都撤掉",
    mid == ["silent", "held", "silent", "leased"]
    and {state(x) for x in (h1, h2, h3, h4)} == {"cancelled"},
    (mid, [state(x) for x in (h1, h2, h3, h4)]),
)
boss.execute("truncate collect.packages, collect.turns, collect.batches cascade")

# 手上最多拿多少
hold = batch(n=1000)
for i, n in enumerate((100, 99, 99)):
    pack(hold, *(f"H{i}{k:03d}" for k in range(n)))
got = [claim(), claim(), claim()]
check(
    "手上不超过 200 个：拿了 100 个和 99 个，再来一包 99 个的就不给",
    [bool(x) for x in got] == [True, True, False],
)
pretend("update collect.packages set ready_at=now()-interval '1 s' where state='leased'")
check(
    "接口刚起来时到了点的还算在手上：人多半还在做，不再多给",
    claim(sweep=False) is None,
)
pretend("update collect.packages set ready_at=now()+interval '1 minute' where state='leased'")
pu = pack(batch(n=1, purpose="order_check", lane=0), "H9", "H8", purpose="order_check", lane=0)
check("例行的占满了，审单的照样领得到", (claim() or [0])[0] == pu)
one(col, None, IN.replace(",2,7,", ",100,7,"), (new_uuid(), got[0][0], 1, b"abc"))
check("已经交上来等着写的不算在手上，写入者停了采集照跑", claim() is not None)
boss.execute("truncate collect.packages, collect.turns, collect.inbox")
for n in range(2):
    pack(hold, *(f"H{n}{k:03d}" for k in range(100)))
    one(col, None, IN.replace(",2,7,", ",1,7,"), (new_uuid(), claim()[0], 1, b"abc"))
pack(hold, *(f"H3{k:03d}" for k in range(100)))
full = claim()
one(col, None, LET, ("w1",))
check(
    "交了一部分还没写、已经放了手的，也不算在手上，重启以后领得到新的",
    full is None and claim() is not None,
    full,
)
boss.execute("truncate collect.packages, collect.turns, collect.inbox")
for i in range(25):
    pack(hold, f"H{i}")
check("手上不超过 20 包", len([x for _ in range(25) if (x := claim())]) == 20)
boss.execute("truncate collect.packages, collect.turns")

# 停、接着采、撤、插队：只改批次那一行
b4, b5 = batch(n=2), batch(n=2)
p4, p5 = pack(b4, "B1A"), pack(b5, "B1B")
one(web, 1, "update collect.batches set bumped_at=now() where id=%s", (b5,))
check("点过“优先采”的一批，先发", claim()[0] == p5)
one(web, 1, "update collect.batches set state='stopped' where id=%s", (b5,))
one(web, 1, "update collect.batches set state='stopped' where id=%s", (b4,))
check(
    "停一批，没发的马上停住，领不到；已经发出去的让它采完",
    (state(p4), state(p5), claim()) == ("held", "leased", None),
    (state(p4), state(p5)),
)
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p5,))
check("停着的一批，到点没回音的也不再发", claim() is None and state(p5) == "leased", state(p5))
one(web, 1, "update collect.batches set state='running' where id=%s", (b4,))
check("点接着采，又能领到", claim()[0] == p4)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b5,))
p5b = pack(batch(n=1), "B1B2")
one(web, 1, "update collect.batches set state='cancelled' where id=(select batch_id from collect.packages where id=%s)", (p5b,))  # fmt: skip
check(
    "撤掉一批，没发的跟着撤；停着的时候就过了点的，也撤",
    claim() is None and (state(p5), state(p5b)) == ("cancelled", "cancelled"),
    (state(p5), state(p5b)),
)
one(web, 1, "update collect.batches set state='cancelled' where id=%s", (b4,))
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p4,))
check("撤掉的一批，到点没回音的也撤", claim() is None and state(p4) == "cancelled", state(p4))
b6 = batch(n=2)
p6 = pack(b6, "B1C")
pretend("update collect.packages set ready_at=now()+interval '5 minutes' where id=%s", (p6,))
one(web, 1, "update collect.batches set bumped_at=now() where id=%s", (b6,))
check("没到点的领不到；等着再试的，插队也不提前", claim() is None)
boss.execute("truncate collect.packages, collect.turns")

# 点“接着采”的同时，有一包正好到点：两边都还没提交，互相看不见
b7 = batch(n=1)
p7 = pack(b7, "B1D")
claim()
one(web, 1, "update collect.batches set state='stopped' where id=%s", (b7,))
pretend("update collect.packages set ready_at=now()-interval '1 second' where id=%s", (p7,))
with Tx(conn("web"), 1) as k:
    k.execute("update collect.batches set state='running' where id=%s", (b7,))
    during = claim()
after = claim()
check(
    "正在点接着采、还没提交，另一边来领活：那一包不会从此停在那里，下一次就领得到",
    during is None and (after or [0])[0] == p7,
    (during, after, state(p7)),
)
boss.execute("truncate collect.packages, collect.turns")


# 线路关着、全停着
def gate(how):
    """总闸现在什么样。"""
    boss.execute("delete from collect.pace")
    one(col, None, "insert into collect.pace(line,state,pages_per_s,opens_per_s,in_flight,why,closed_until) values ('a',%s,1,1,10,'试',now()+interval '10 minutes')", (how,))  # fmt: skip


one(worker, 1, LN, ("b",))
one(worker, 1, WK.replace("'a','甲'", "'b','甲'"), ("w4", b"t4", ["product"]))
one(worker, 1, WK.replace("'a','甲'", "null,'甲'"), ("w5", b"t5", ["product"]))
pu = pack(batch(n=1, purpose="order_check", lane=0), "G1", purpose="order_check", lane=0)
gate("closed")
got = [claim(), claim("w5"), claim("w4")]
check(
    "一条线路全停着，走它的进程领不到，没填线路的也领不到；旁边那条好线路马上接过去",
    got[:2] == [None, None] and (got[2] or [0])[0] == pu,
    got,
)
boss.execute("truncate collect.packages, collect.turns")
pack(batch(n=9), "G2")
pack(batch(n=9), "G3")
got = [claim("w5")]
for how in ("probe", "up"):
    gate(how)
    got.append(claim() is not None)
check(
    "没填线路的进程，有活也什么都领不到；走着线路的，放几个去看看的时候照发，好了更照发",
    got == [None, True, True],
    got,
)
boss.execute("delete from collect.pace")
boss.execute("truncate collect.packages, collect.turns")

# 交还：线路被人关掉，没开始采的还回来，不算没有回音
BACK = "select collect.hand_back(%s,%s::bigint[],%s::integer[])"
hb = batch(n=9)
h1, h2 = pack(hb, "R1", "R2"), pack(hb, "R3")
pretend("update collect.packages set lease=2 where id=%s", (h1,))
seen = []
for _ in range(4):
    got = [claim()[:6:5], claim()[:6:5]]
    seen.append((sorted(got), one(col, None, BACK, ("w1", [x[0] for x in got], [x[1] for x in got]))))  # fmt: skip
check(
    "关几次线路，还回来几次，次数都不涨：不会被拆，也不会被当成没有回音",
    seen == [([(h1, 3), (h2, 1)], 2)] * 4,
    seen,
)
got = [claim("w4"), claim("w4")]
check("还回来的，别的线路马上接得过去", [x and x[0] for x in got] == [h1, h2], got)
wrong = [one(col, None, BACK, x) for x in (("w1", [h1], [3]), ("w4", [h1], [2]))]
check("别人手上的、对不上第几次发的，还不了", wrong == [0, 0] and state(h1) == "leased", wrong)
one(col, None, IN.replace(",2,7,", ",1,7,"), (new_uuid(), h1, 1, b"abc"))
one(col, None, BACK, ("w4", [h1], [3]))
held = claim()
one(put, None, "update collect.inbox set state='done'")
check(
    "采了一半才还的：交上来的那几个写完以前先不发，不会采两遍",
    held is None and (claim() or [0])[0] == h1,
    held,
)
fails("网页不能替采集进程交还", web, 1, BACK, ("w1", [h1], [3]), want="permission denied")
boss.execute("delete from collect.workers where worker in ('w4','w5')")
boss.execute("delete from collect.lines where line='b'")
boss.execute("truncate collect.packages, collect.turns, collect.inbox")


# 轮着来
def turn():
    """发一包，当场做完。返回轮到了哪个团队。"""
    got = claim()
    if got:
        boss.execute("update collect.packages set keys='{}', state='done' where id=%s", (got[0],))
    return got and got[1]


big = batch(n=100)
for i in range(30):
    pack(big, f"B2{i:03d}")
small = batch(team=2, n=2)
pack(small, "B3A", team=2)
pack(small, "B3B", team=2)
order = [turn() for _ in range(6)]
check("甲先排了 30 包，乙后来排 2 包，轮着发，乙不用等甲发完", order[:4].count(2) == 2, order)
for _ in range(16):
    turn()
again = batch(team=2, n=8)
for i in range(8):
    pack(again, f"B4{i}", team=2)
order = [turn() for _ in range(8)]
check("歇了一阵再来的团队，不会一次补回以前没用的份", 3 <= order.count(2) <= 5, order)
owner.execute("update collect.turns set weight=3 where team_id=1 and lane=1")
order = [turn() for _ in range(4)]
check("份量是一个数，改大了就多发", order.count(1) >= 3, order)
urgent = batch(n=1, purpose="order_check", lane=0)
pu = pack(urgent, "B5A", purpose="order_check", lane=0)
check("审单的一来，下一包就是它", claim()[0] == pu)
check("只看哪几条道，由接口说：只看 0 道就领不到别的", claim(lanes=(0,)) is None)


def fair(used1, used2):
    """从头来：甲、乙以前各发过多少，手上都没有活。"""
    boss.execute("truncate collect.packages, collect.turns")
    boss.execute("insert into collect.turns(team_id,lane,used) values (1,1,%s)", (used1,))
    if used2 is not None:
        boss.execute("insert into collect.turns(team_id,lane,used) values (2,1,%s)", (used2,))


def fill(team, n, b=None):
    b = b or batch(team=team, n=n)
    for i in range(n):
        pack(b, f"F{i:03d}", team=team)
    return b


fair(10000, None)
fill(2, 20)
fill(1, 1)
order = [turn() for _ in range(3)]
check(
    "没有人在等的时候新来的团队，不从 0 记起：以前用得多的后来再来，不用等它追上", 1 in order, order
)
fair(0, 0)
stop = fill(1, 20)
one(web, 1, "update collect.batches set state='stopped' where id=%s", (stop,))
fill(2, 40)
for _ in range(15):
    turn()
one(web, 1, "update collect.batches set state='running' where id=%s", (stop,))
order = [turn() for _ in range(8)]
check("停了一批再接着采，停着时落下的份不会一次补回来", 3 <= order.count(2) <= 5, order)
fair(0, 0)
wait = fill(1, 1)
pretend("update collect.packages set ready_at=now()+interval '5 minutes'")
fill(2, 40)
for _ in range(15):
    turn()
fill(1, 20)
order = [turn() for _ in range(8)]
check("手上只剩等着再试的，不算本来就有活，也不会一次补回来", 3 <= order.count(2) <= 5, order)
owner.execute("insert into core.teams(name) values ('丙')")


def seats(used, wait=(), odd=()):
    """各队以前用过多少。都有一包；wait 里的手上那包五分钟以后才再试，odd 里的那包是没有进程会做的（按卖家搜）。"""
    boss.execute("truncate collect.packages, collect.turns")
    for team in used:
        if team in odd:
            b = batch(team=team, kind="seller", purpose="seller")
            pack(b, "1", team=team, kind="seller", purpose="seller")
        else:
            fill(team, 1)
    for team in wait:
        pretend("update collect.packages set ready_at=now()+interval '5 minutes' where team_id=%s", (team,))  # fmt: skip
    for team, n in used.items():
        boss.execute("update collect.turns set used=%s, weight=1 where team_id=%s", (n, team))


def seat(team):
    return one(boss, None, "select used from collect.turns where team_id=%s and lane=1", (team,))


owner.execute("insert into core.teams(name) values ('丁')")
seats({1: 10, 2: 5000}, wait=[1])
fill(3, 1)
check(
    "别的团队手上只剩等着再试的，不算在排队：新来的从正在排的那个位置起，不从它那个很低的位置起",
    seat(3) == 5000,
    seat(3),
)
one(worker, 1, "update collect.workers set is_on=false where worker='w2'")
seats({1: 5000, 2: 6000, 3: 0}, odd=[3])
fill(4, 1)
new = seat(4)
fill(3, 1)
check(
    "有个团队排着没有进程会做的活：后来的不会排到它那个位置上，一直独占；它自己再传一批，也从现在轮到的位置起",
    (new, seat(3)) == (5000, 5000),
    (new, seat(3)),
)
one(worker, 1, "update collect.workers set is_on=true where worker='w2'")
seats({1: 5000, 2: 6000, 3: 0}, odd=[3])
fill(4, 1)
check("有进程会做了，就算它在等", seat(4) == 0, seat(4))
# 按卖家搜的那个进程，换到另一条线路 b 上
one(worker, 1, LN, ("b",))
one(worker, 1, "update collect.workers set line='b' where worker='w2'")


def newcomer():
    """丙排着按卖家搜的，丁新来，从哪个位置起。"""
    seats({1: 5000, 2: 6000, 3: 0}, odd=[3])
    fill(4, 1)
    return seat(4)


GATE = "insert into collect.pace(line,state,pages_per_s,opens_per_s,in_flight,why,closed_until) values (%s,'closed',1,1,10,'试',now()+interval '10 minutes')"
got = [newcomer()]
one(worker, 1, "update collect.lines set is_on=false where line='b'")
got.append(newcomer())
one(worker, 1, "update collect.lines set is_on=true where line='b'")
one(col, None, GATE, ("b",))
got.append(newcomer())
check(
    "有一种活全靠一条线路做，那条线路被人关了、全停着，排着这种活的不算在等",
    got == [0, 5000, 5000],
    got,
)
one(col, None, GATE, ("a",))
seats({1: 5000, 2: 6000})
fill(4, 1)
check("线路全都停着的时候，照样看谁有活在排，新来的不会被放到最后面", seat(4) == 5000, seat(4))
boss.execute("delete from collect.pace")
one(worker, 1, "update collect.workers set line='a' where worker='w2'")
boss.execute("delete from collect.lines where line='b'")
boss.execute("update collect.turns set weight=1")
fair(0, 0)
fill(1, 5)
owner.execute(OFF, (1,))
fill(2, 40)
for _ in range(15):
    turn()
fill(3, 20)
order = [turn() for _ in range(8)]
owner.execute("delete from core.switches")
check("被关掉的团队不算在等，新来的不排到它那个老位置上", 3 <= order.count(2) <= 5, order)
fair(0, 0)
fill(1, 20)
owner.execute(OFF, (1,))
fill(2, 40)
for _ in range(15):
    turn()
owner.execute("delete from core.switches")
order = [turn() for _ in range(8)]
check("单独关了一个团队再打开，关着时落下的份不会一次补回来", 3 <= order.count(2) <= 5, order)
boss.execute("truncate collect.packages, collect.turns")

many = batch(n=40)
ids = {pack(many, f"B6{i:02d}") for i in range(12)}
seen = []


def grab():
    c = conn("collector")
    while x := claim(c=c):
        seen.append(x[0])


e = together(*[grab] * 6)
check(
    "六个采集接口同时发活，每一包只发一次，一包不漏",
    e == [None] * 6 and sorted(seen) == sorted(ids),
    (e, len(seen)),
)


def busy():
    """一个团队正在排十万个的时候，别人领活不用等它提交。"""
    with Tx(conn("web"), 1) as k:
        k.execute(PK, (1, many, 1, "product", "upload", ["B7X"]))
        time.sleep(0.6)


pack(batch(team=2, n=1), "B7Y", team=2)
took = []


def quick():
    time.sleep(0.2)
    t = time.monotonic()
    took.append((claim(c=conn("collector")), time.monotonic() - t))


e = together(busy, quick)
check(
    "别的团队正在排队没提交时，领活不用等",
    e == [None, None] and took[0][0] is not None and took[0][1] < 0.3,
    (e, took),
)

# ===== 收件箱 =====
u = new_uuid()
one(col, None, IN, (u, 999999, 1, b"abc"))
check(
    "认不得的包也照收，不拒绝，留给写入者判",
    one(col, None, "select count(*) from collect.inbox") == 1,
)
try:
    owner.execute(
        "alter table collect.inbox add foreign key (package_id) references collect.packages"
    )
    check("补外键时，坏数据报得出来", False)
except psycopg.Error as e:
    check("补外键时，坏数据报得出来", "is not present" in str(e), str(e))
check(
    "同一份交两次，第二次不加",
    one(col, None, IN + " on conflict do nothing", (u, 1, 1, b"abc")) == 0,
)
fails("同一份直接再写一遍，被拒", col, None, IN, (u, 1, 1, b"abc"), want="_pkey")
fails("采集接口读不回原件", col, None, "select body from collect.inbox", want="permission denied")
fails(
    "采集接口改不了、删不了交上来的东西",
    col,
    None,
    "update collect.inbox set state='done'",
    want="permission denied",
)
fails("坏数据的原文，团队看不到", web, 2, "select * from collect.inbox", want="permission denied")
fails(
    "一份里一个都没有的，不收",
    col,
    None,
    IN.replace(",2,7,", ",0,7,"),
    (new_uuid(), 1, 1, b"x"),
    want="check",
)
check(
    "原件存着就好，数据库不再压一遍，每天的小表也是",
    one(
        boss,
        None,
        "select count(*) from pg_attribute a join pg_class c on c.oid=a.attrelid where a.attname='body' and c.relname like 'inbox%%' and a.attstorage<>'e'",
    )
    == 0,
)
one(col, None, IN, (new_uuid(), 1, 0, b"urgent"))
TAKE = "select lane, submit_id from collect.inbox where state='new' order by lane, got_at limit 1 for update skip locked"
with Tx(put) as k, Tx(conn("apply")) as k2:
    first, second = k.execute(TAKE).fetchone(), k2.execute(TAKE).fetchone()
check(
    "写入者先拿审单的；两个写入者同时拿，拿到的不是同一份",
    first[0] == 0 and second[0] == 1 and first[1] != second[1],
    (first, second),
)
fails(
    "标成坏的，要写哪里坏了",
    put,
    None,
    "update collect.inbox set state='bad'",
    want="check",
)
fails(
    "写入者改不了原件",
    put,
    None,
    "update collect.inbox set body='\\x00'",
    want="permission denied",
)

# ===== 每个编号最后怎么样 =====
LOG = "insert into collect.batch_log(month,batch_id,scope,key,team_id,outcome,reason,missing) select month,id,'10001',%s,%s,%s,%s,%s from collect.batches where id=%s"
bl = batch(n=9)
one(put, None, LOG, ("B8A", 1, "failed", "blocked", None, bl))
check(
    "刚采过、直接用的，后台排队时能记进名单",
    one(worker, 1, LOG, ("B8B", 1, "reused", None, None, bl)) == 1,
)
fails(
    "后台往别的团队的名单里记，被拒",
    worker,
    1,
    LOG,
    ("B8C", 2, "reused", None, None, bl),
    want="row-level security",
)
fails(
    "采集名单写到别人的批次，被拒",
    put,
    None,
    LOG,
    ("B8C", 2, "ok", None, None, bl),
    want="violates foreign key",
)
check(
    "点批次号，看得到每个没采到的原因；别的团队看不到",
    rows(
        web,
        1,
        "select r.label from collect.batch_log l join collect.reasons r on r.code=l.reason where batch_id=%s and outcome='failed'",
        (bl,),
    )
    == [("亚马逊在挡",)]
    and one(web, 2, "select count(*) from collect.batch_log where batch_id=%s", (bl,)) == 0,
)
fails(
    "同一批同一个编号，结果记两遍，被拒",
    put,
    None,
    LOG,
    ("B8A", 1, "ok", None, None, bl),
    want="_pkey",
)
fails("没采到不写原因，被拒", put, None, LOG, ("B8D", 1, "failed", None, None, bl), want="check")
fails(
    "原因写没登记的，被拒",
    put,
    None,
    LOG,
    ("B8D", 1, "failed", "zzz", None, bl),
    want="violates foreign key",
)
fails("缺资料不写缺什么，被拒", put, None, LOG, ("B8D", 1, "partial", None, None, bl), want="check")
fails(
    "缺资料写了个空名单，也被拒", put, None, LOG, ("B8D", 1, "partial", None, [], bl), want="check"
)
fails(
    "采集接口写不了名单，只能交收件箱",
    col,
    None,
    "insert into collect.batch_log(month,batch_id,scope,key,team_id,outcome) values ('2026-12-01',1,'x','x',1,'ok')",
    want="permission denied",
)

# ===== 调快慢 =====
PACE = "insert into collect.pace(line,state,pages_per_s,opens_per_s,in_flight,why,closed_until) values ('a',%s,1,1,10,'刚开始',%s)"
fails("说全停，要写停到几点", col, None, PACE, ("closed", None), want="check")
one(col, None, PACE, ("up", None))
one(
    col,
    None,
    "insert into collect.pace_log(line,state,round,pages_per_s,opens_per_s,in_flight,why) values ('a','up',1,1,1,10,'刚开始')",
)
check(
    "快慢和为什么，网页看得到",
    one(web, 1, "select why from collect.pace_log") == "刚开始"
    and one(web, 2, "select state from collect.pace") == "up",
)
check(
    "不写就是不用叫人；总闸叫人的那句话采集接口写，网页看得到",
    one(web, 1, "select alarm from collect.pace") == ""
    and one(col, None, "update collect.pace set alarm='一成被拦，和快慢无关'") == 1
    and one(web, 1, "select alarm from collect.pace") == "一成被拦，和快慢无关",
)
fails(
    "没有那句话就写空字符串，不写空",
    col,
    None,
    "update collect.pace set alarm=null",
    want="not-null",
)
fails("网页改不了那句话", web, 1, "update collect.pace set alarm=''", want="permission denied")
STEADY = "select steady_per_s::float8 from collect."
#: 后台每分钟抄一次的那一句，不另抄一份
COPY = (
    (SCHEMA / "apply.sql")
    .read_text(encoding="utf-8")
    .split("-- name: keep_steady\n")[1]
    .split("-- name: ")[0]
)


def copied(now):
    """总闸现在量出来是这么多，后台抄一次。返回线路上留着多少。"""
    one(col, None, "update collect.pace set steady_per_s=%s", (now,))
    one(worker, 1, COPY)
    return one(web, 1, STEADY + "lines")


one(worker, 1, "update collect.lines set steady_per_s=null")
got = [copied(x) for x in (None, 3.25, 4.5, 1.25, None)]
check(
    "跑稳的快慢，没量出来是空，不是 0；放开期间后台只往大里抄，活采完了往下掉、变成空，留下的数不动",
    got == [None, 3.25, 4.5, 4.5, 4.5]
    and one(col, None, "update collect.pace set steady_per_s=3.25") == 1
    and one(web, 2, STEADY + "pace") == 3.25,
    got,
)
one(worker, 1, "update collect.lines set open_until=now()-interval '1 minute'")
check("收回以后不再抄", copied(9) == 4.5)
for who, c, sql in (
    ("后台只抄，改不了量出来的数", worker, "update collect.pace set steady_per_s=9"),
    ("网页也改不了", web, "update collect.pace set steady_per_s=9"),
    ("采集接口只写量出来的，线路上那个由后台抄", col, "update collect.lines set steady_per_s=9"),
):
    fails(who, c, 1, sql, want="permission denied")
for what, sql in (
    ("每秒几页", "pages_per_s=5.01"),
    ("每秒几条新连接", "opens_per_s=6"),
    ("同时几个", "in_flight=51"),
):
    fails(
        f"{what}越过人定的上限，写不进去",
        col,
        None,
        f"update collect.pace set {sql}",
        want="越过了人定的上限",
    )
one(worker, 1, "update collect.lines set max_in_flight=2 where line='a'")
fails(
    "人把上限调到 2 个，程序自己的下限再高也压不过它",
    col,
    None,
    "update collect.pace set in_flight=4",
    want="越过了人定的上限",
)
check("正好等于上限的写得进去", one(col, None, "update collect.pace set in_flight=2") == 1)
fails(
    "网页改不了快慢，要停就关线路",
    web,
    1,
    "update collect.pace set state='closed'",
    want="permission denied",
)

# ===== 截图和原始页面 =====
FL = "insert into collect.files(team_id,batch_id,key,scope,what,file,bytes,seen_at,keep_until) values (%s,%s,'B8A','10001',%s,%s,10,now(),now()+interval '30 days')"
one(col, None, FL, (1, bl, "shot", "shots/202701/1.png"))
f1 = one(web, 1, "select id from collect.files")
check(
    "采集接口交回截图，本团队看得到，别的团队看不到",
    [one(web, t, "select count(*) from collect.files") for t in (1, 2)] == [1, 0],
)
fails("说截图有了，就要有文件", col, None, FL, (1, bl, "shot", ""), want="check")
fails(
    "两行指着同一个文件，被拒",
    col,
    None,
    FL,
    (1, bl, "shot", "shots/202701/1.png"),
    want="files_file_key",
)
fails(
    "截图记到别的团队头上，被拒",
    col,
    None,
    FL,
    (2, bl, "shot", "shots/202701/2.png"),
    want="violates foreign key",
)
fails(
    "采集接口不能改截图是哪个团队的",
    col,
    None,
    "update collect.files set team_id=2 where id=%s",
    (f1,),
    want="permission denied",
)
fails(
    "网页删不了截图",
    web,
    1,
    "delete from collect.files where id=%s",
    (f1,),
    want="permission denied",
)
check(
    "到期的截图后台删得掉，只删得到自己团队的",
    one(worker, 2, "delete from collect.files where id=%s", (f1,)) == 0
    and one(worker, 1, "delete from collect.files where id=%s", (f1,)) == 1,
)
one(col, None, FL, (1, bl, "page", "pages/202701/1.html.gz"))
check(
    "做完的包后台清得掉，只清得到自己团队的",
    one(worker, 2, "delete from collect.packages where batch_id=%s", (many,)) == 0
    and one(worker, 1, "delete from collect.packages where batch_id=%s", (many,)) == 13,
)
pack(bl, "B8Z")
check(
    "公开视图也只看得到本团队的",
    rows(web, 2, "select distinct team_id from collect.pub_batches") == [(2,)]
    and rows(web, 2, "select * from collect.pub_batch_log") == [],
)

check(
    "别的模块从公开视图里看用途和原因：要哪几样、最多看得到哪几样、多久算新",
    rows(
        web,
        1,
        "select kind, lane, needs, 'shot' = any(gives), extract(epoch from max_age)::int from collect.pub_purposes where purpose='selection'",
    )
    == [
        (
            "product",
            2,
            ["brand", "price", "channel", "stock_state", "rating", "reviews"],
            True,
            604800,
        )
    ]
    and one(put, None, "select label from collect.pub_reasons where code='blocked'")
    == "亚马逊在挡",
)

bad_values(
    """collect.kinds.kind=大写;collect.purposes.lane=9;collect.purposes.max_requests=0;collect.purposes.pack=101;
    collect.reasons.max_tries=0;collect.reasons.slows=zzz;collect.batches.lane=9;collect.batches.state=zzz;collect.batches.options=[];
    collect.batches.site=;collect.batches.scope=;collect.batches.no=;collect.batches.n_failed=-1;collect.packages.lane=9;collect.packages.state=zzz;
    collect.packages.site=;collect.packages.scope=;collect.turns.weight=0;collect.lines.max_pages_per_s=0;collect.lines.max_in_flight=0;collect.lines.steady_per_s=0;collect.batches.list_rows=-1;
    collect.workers.kinds={};collect.pace.state=zzz;collect.pace.pages_per_s=-1;collect.pace.steady_per_s=0;collect.inbox.state=zzz;collect.inbox.parser_ver=0;
    collect.batch_log.outcome=zzz;collect.files.what=zzz;collect.files.bytes=0"""
)
isolated("collect")
rights(
    "collect",
    """batches team insert
       batches(state,n_total,n_reused,filled_at,list_rows,filled_rows,bad_rows,bad_sample,options,source_file,bumped_at,hidden_at,finished_at) team update
       packages team insert
       packages worker delete
       batch_log worker insert
       files worker delete
       lines(line,label,max_pages_per_s,max_opens_per_s,max_in_flight,is_on,accepted_at,open_until,steady_per_s,created_at) team select
       lines(line,label,max_pages_per_s,max_opens_per_s,max_in_flight,is_on,accepted_at,open_until,steady_per_s,created_at) all select
       lines worker insert
       lines(label,proxy_sealed,max_pages_per_s,max_opens_per_s,max_in_flight,is_on,accepted_at,open_until,steady_per_s) worker update
       workers(worker,kinds,line,is_on,version,parser_ver,last_seen_at,fast_by,tally,created_by,created_at) team select
       workers(worker,kinds,line,is_on,version,parser_ver,last_seen_at,fast_by,tally,created_by,created_at) all select
       workers(worker,token_hash,kinds,line,is_on,created_by) worker insert
       workers(token_hash,kinds,line,is_on) worker update
       kinds collect select
       purposes collect select
       reasons collect select
       batches(id,team_id,state) collect select
       packages collect select
       packages(state,ready_at,lease,leased_at,worker) collect update
       turns collect select
       turns(used) collect update
       lines collect select
       workers collect select
       workers(version,parser_ver,last_seen_at,fast_by,tally) collect update
       pace collect select insert update
       pace_log collect insert
       inbox(day,submit_id,package_id,lease,worker,lane,kind,format,n,parser_ver,fast_by,body) collect insert
       inbox(day,submit_id,package_id,lane,state,got_at,n) collect select
       files collect insert
       kinds apply select
       purposes apply select
       reasons apply select
       pub_purposes apply select
       pub_reasons apply select
       batches apply select
       batches(state,n_total,n_ok,n_partial,n_gone,n_failed,finished_at) apply update
       packages apply select insert
       packages(state,keys,n_done) apply update
       inbox apply select
       inbox(state,tries,error,done_at) apply update
       batch_log apply select insert""",
    hidden="inbox:team lines:team lines:all workers:team workers:all",
)
done()
