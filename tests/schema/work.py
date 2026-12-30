"""模块 work：点一次一张单，清单逐个记。"""
# ruff: noqa: E501

import time
import uuid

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
    pretend,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
click = uuid.uuid4()
R = "insert into work.runs(team_id,kind,by_whom,click_id) values (1,'price','甲',%s) on conflict do nothing returning id"
a = one(web, 1, R, (click,))
with Tx(web, 1) as k:
    check("断网重发同一次点击，只有一张单", k.execute(R, (click,)).fetchone() is None and a > 0)
one(worker, 1, "update work.runs set state='stopped' where id=%s", (a,))
fails(
    "停掉的单，卡住的旧线程改不回来",
    worker,
    1,
    "update work.runs set state='running' where id=%s",
    (a,),
    want="已经结束",
)
a3 = one(
    web,
    1,
    "insert into work.runs(team_id,kind,by_whom,click_id,state) values (1,'price','甲',gen_random_uuid(),'expired') returning id",
)
fails(
    "过期的草稿，改不回去",
    web,
    1,
    "update work.runs set state='queued' where id=%s",
    (a3,),
    want="已经结束",
)

# ===== 请管理员点头 =====
ASK = "insert into work.runs(team_id,kind,by_whom,click_id,state,good_until) values (1,'delete','成员',gen_random_uuid(),'asked',now()+%s*interval '1 hour') returning id"
GO = "update work.runs set state='queued' where id=%s"
n1 = one(web, 1, ASK, (24,))
fails("在等管理员点头的，没写谁点的，开始不了", web, 1, GO, (n1,), want="没写是谁点的")
for way in ("running", "waiting", "done"):
    fails(
        f"没人点头，直接跳到 {way}，也被拒",
        web,
        1,
        f"update work.runs set state='{way}' where id=%s",
        (n1,),
        want="没写是谁点的",
    )
one(web, 1, "update work.runs set state='draft' where id=%s", (n1,))
fails("先改回草稿，再从草稿开始，绕不过点头", web, 1, GO, (n1,), want="没写是谁点的")
one(web, 1, "update work.runs set state='failed' where id=%s", (n1,))
fails("先写成没做成，再重新排队，也绕不过点头", web, 1, GO, (n1,), want="没写是谁点的")
fails(
    "把“要点头”改回“不用”，被拒",
    web,
    1,
    "update work.runs set needs_nod=false where id=%s",
    (n1,),
    want="不许改回",
)
MEMBER = "insert into work.runs(team_id,kind,by_whom,click_id,state,needs_nod) values (1,'delete','成员',gen_random_uuid(),%s,true) returning id"
m1 = one(web, 1, MEMBER, ("draft",))
fails("成员做的删除单，没请过人点头，从草稿直接开始，被拒", web, 1, GO, (m1,), want="没写是谁点的")
fails("成员做的删除单，一建出来就在排队，被拒", web, 1, MEMBER, ("queued",), want="没写是谁点的")
check(
    "不用点头的单，从草稿直接开始",
    one(
        web,
        1,
        GO,
        (
            one(
                web,
                1,
                "insert into work.runs(team_id,kind,by_whom,click_id) values (1,'price','甲',gen_random_uuid()) returning id",
            ),
        ),
    )
    == 1,
)
fails(
    "只写谁点的、不写几点，被拒",
    web,
    1,
    "update work.runs set nod_by='管理员' where id=%s",
    (n1,),
    want="check",
)
check(
    "写明谁点的头，就能开始",
    one(
        web,
        1,
        "update work.runs set nod_by='管理员', nod_at=now(), state='queued' where id=%s",
        (n1,),
    )
    == 1,
)
one(web, 1, "update work.runs set state='draft' where id=%s", (n1,))
fails("点过头又退回草稿的，上一次点的不算，要重新点", web, 1, GO, (n1,), want="没写是谁点的")
n3 = one(web, 1, ASK, (24,))
one(web, 1, "update work.runs set nod_by='管理员', nod_at=now(), state='queued' where id=%s", (n3,))
for who, c in (("网页", web), ("后台", worker)):
    for what, sql in (("谁点的头", "nod_by='别人'"), ("几点点的头", "nod_at='2020-01-01'")):
        fails(
            f"点过头的单，{who}改{what}，被拒",
            c,
            1,
            f"update work.runs set {sql} where id=%s",
            (n3,),
            want="记下来以后不能改",
        )
for what, sql in (
    ("谁建的", "by_whom='别人'"),
    ("几点建的", "created_at='2020-01-01'"),
    ("是不是系统排的", "by_system=true"),
    ("做成了几个", "done=9"),
    ("没做成几个", "failed=0"),
    ("几点做完的", "finished_at=now()"),
    ("做什么", "kind='price'"),
    ("哪家店", "shop_id=3"),
):
    fails(
        f"网页改单子上的{what}，被拒",
        web,
        1,
        f"update work.runs set {sql} where id=%s",
        (n3,),
        want="permission denied",
    )
fails(
    "网页建单时说成是系统排的，被拒：不然人点的单会照系统的，早早清掉",
    web,
    1,
    "insert into work.runs(team_id,kind,by_whom,click_id,by_system) values (1,'price','甲',gen_random_uuid(),true)",
    want="permission denied",
)
n2 = one(web, 1, ASK, (-1,))
fails(
    "过了时间的预览，点了头也开始不了，要重新算",
    web,
    1,
    "update work.runs set nod_by='管理员', nod_at=now(), state='queued' where id=%s",
    (n2,),
    want="过了时间",
)
LATE = "insert into work.runs(team_id,kind,by_whom,click_id,good_until) values (1,'price','甲',gen_random_uuid(),now()-interval '1 hour') returning id"
late = one(web, 1, LATE)
for way in ("asked", "queued", "running", "waiting", "done", "failed"):
    fails(
        f"过了时间的草稿改成 {way}，被拒：只能停掉或作废",
        web,
        1,
        f"update work.runs set state='{way}' where id=%s",
        (late,),
        want="过了时间",
    )
fails(
    "过了时间的草稿，把时间往后推，被拒",
    web,
    1,
    "update work.runs set good_until=now()+interval '1 day' where id=%s",
    (late,),
    want="过了时间",
)
SOON = "insert into work.runs(team_id,kind,by_whom,click_id,good_until,state) values (1,'price','甲',gen_random_uuid(),now()+interval '1 second',%s) returning id"
SET = "update work.runs set state=%s where id=%s"
PAST = "update work.runs set good_until=now()-interval '1 second' where id=%s"  # 代替真等
detour = one(web, 1, SOON, ("draft",))
one(web, 1, SET, ("failed", detour))
pretend(PAST, (detour,))
for way in ("queued", "running", "waiting", "done"):
    fails(
        f"没过期时先写成没做成，过了时间再改成 {way}，也被拒",
        web,
        1,
        SET,
        (way, detour),
        want="过了时间",
    )
fails(
    "写成没做成以后再把时间往后推，也被拒",
    web,
    1,
    "update work.runs set good_until=now()+interval '1 day' where id=%s",
    (detour,),
    want="过了时间",
)
one(worker, 1, "update work.runs set started_at=now() where id=%s", (detour,))
fails(
    "没开始过，却自己填上开始的时间，不算数",
    web,
    1,
    SET,
    ("queued", detour),
    want="过了时间",
)
BORN = "insert into work.runs(team_id,kind,by_whom,click_id,good_until,state,started_at) values (1,'price','甲',gen_random_uuid(),now()+interval '1 second',%s,now()) returning id, started_at"
with Tx(worker, 1) as k:
    born = [k.execute(BORN, (x,)).fetchone() for x in ("draft", "queued", "failed")]
    ran = k.execute(BORN.replace("now()) returning", "'2020-01-01') returning"), ("running",)).fetchone()  # fmt: skip
check(
    "建单时自己填的开始时间不算：没开始的是空，在做的是现在",
    [x[1] for x in born] == [None] * 3 and ran[1].year > 2020,
    (born, ran),
)
pretend(PAST, (born[2][0],))
for way in ("queued", "running"):
    fails(
        f"建单时写成没做成、自己填上开始的时间，过了点再改成 {way}，被拒",
        worker,
        1,
        SET,
        (way, born[2][0]),
        want="过了时间",
    )
ask1 = one(web, 1, ASK, (24,))
one(web, 1, SET, ("failed", ask1))
pretend(PAST, (ask1,))
fails(
    "请人点头的删除单，过了时间再点头、再排队，也被拒：不会按几天前的预览去删",
    web,
    1,
    "update work.runs set nod_by='管理员', nod_at=now(), state='queued' where id=%s",
    (ask1,),
    want="过了时间",
)
intime = one(web, 1, SOON, ("draft",))
one(web, 1, SET, ("queued", intime))
check(
    "按时确认了的，给它 24 小时轮到：快到点才确认、后台忙一阵，不会就此开始不了",
    one(
        web,
        1,
        "select good_until between now()+interval '23 hours' and now()+interval '25 hours' from work.runs where id=%s",
        (intime,),
    ),
)
pretend(PAST, (intime,))
fails("排了一天还没开始的，不许再开始", worker, 1, SET, ("running", intime), want="过了时间")
check(
    "排着队过了点的，能写成没做成，也能写成作废",
    one(worker, 1, SET, ("failed", intime)) == 1 and one(worker, 1, SET, ("expired", intime)) == 1,
)
again = one(web, 1, SOON, ("queued",))
one(worker, 1, SET, ("running", again))
pretend(PAST, (again,))
check(
    "真做过、没做成的，过了时间照样能重试",
    one(worker, 1, SET, ("failed", again)) == 1
    and one(worker, 1, SET, ("queued", again)) == 1
    and one(worker, 1, SET, ("running", again)) == 1,
)
redo = one(web, 1, SOON, ("queued",))
one(worker, 1, SET, ("running", redo))
one(web, 1, SET, ("draft", redo))
pretend(PAST, (redo,))
fails(
    "做过又退回草稿的，算一份新的预览，过了时间一样不行",
    web,
    1,
    SET,
    ("queued", redo),
    want="过了时间",
)
check(
    "过了时间的草稿，能停掉",
    one(web, 1, "update work.runs set state='stopped' where id=%s", (late,)) == 1,
)
check(
    "过了时间的能写成作废，不用谁点头",
    one(worker, 1, "update work.runs set state='expired' where id=%s", (n2,)) == 1,
)

BUSY = "insert into work.runs(team_id,kind,by_whom,click_id,state,busy_key) values (1,'pull',%s,gen_random_uuid(),'queued','listings:1') returning id"
a2 = one(web, 1, BUSY, ("甲",))
fails("同一件事已经在排队，再排一张单，被拒", web, 1, BUSY, ("乙",), want="runs_busy")
one(worker, 1, "update work.runs set state='running' where id=%s", (a2,))
fails("同一件事正在做，再排一张单，被拒", web, 1, BUSY, ("乙",), want="runs_busy")

# ===== 点头的人看到哪几个，做的就是哪几个 =====
LIST = "insert into work.run_items(month,run_id,seq,team_id,target_type,target_key,want,state,why) select month,id,%s,1,'listing',%s,'{\"end\":true}',%s,%s from work.runs where id=%s"
d1 = one(web, 1, MEMBER, ("draft",))
one(web, 1, LIST, (1, "101", "waiting", None, d1))
one(web, 1, LIST, (2, "102", "skipped", "在等上一次结果", d1))
check(
    "还是草稿的时候，预览能接着算：清单能加，要改成的值能写回去，几个也能写",
    one(web, 1, "update work.run_items set want='{\"end\":1}' where run_id=%s and seq=1", (d1,))
    == 1
    and one(web, 1, "update work.runs set total=1, state='asked' where id=%s", (d1,)) == 1,
)
FIXED = (
    ("往清单里再加一个", LIST, (3, "103", "waiting", None, d1), "不能再加"),
    (
        "把要改成的值换掉",
        "update work.run_items set want='{}' where run_id=%s and seq=1",
        (d1,),
        "不能换",
    ),
    (
        "把预览时的值换掉",
        "update work.run_items set base='{}' where run_id=%s and seq=1",
        (d1,),
        "不能换",
    ),
    (
        "把跳过的那个拿回来做",
        "update work.run_items set state='waiting', why=null where run_id=%s and seq=2",
        (d1,),
        "不能换",
    ),
    ("改掉一共几个", "update work.runs set total=1000 where id=%s", (d1,), "都不能换"),
    ("改掉做什么", "update work.runs set kind='price' where id=%s", (d1,), "都不能换"),
    ("换成另一家店", "update work.runs set shop_id=3 where id=%s", (d1,), "都不能换"),
)
# 做什么、哪家店，网页本来就改不了；后台改得了，所以拿后台的账号试
for n, sql, args, w in FIXED:
    fails(f"在等人点头的时候，{n}，被拒", worker, 1, sql, args, want=w)
one(
    web,
    1,
    "update work.runs set state='queued', nod_by='管理员', nod_at=now() where id=%s",
    (d1,),
)
for n, sql, args, w in FIXED:
    fails(f"点了头以后，{n}，被拒", worker, 1, sql, args, want=w)
for what, sql in (
    ("清单里那一个是谁", "target_key='999'"),
    ("那一行归哪张单", "run_id=run_id+1"),
):
    fails(
        f"{what}，记下来以后谁都改不了",
        worker,
        1,
        f"update work.run_items set {sql} where run_id=%s and seq=1",
        (d1,),
        want="permission denied",
    )
check(
    "做到哪一步、为什么，照样能写；没做成的也能再做一次",
    [
        one(worker, 1, f"update work.run_items set {sql} where run_id=%s and seq=1", (d1,))
        for sql in ("state='handed'", "state='failed', why='超时'", "state='waiting', why=null")
    ]
    == [1, 1, 1],
)
one(web, 1, "update work.runs set state='draft' where id=%s", (d1,))
check("退回草稿就能改清单，但要重新点头", one(web, 1, LIST, (3, "103", "waiting", None, d1)) == 1)
fails("退回草稿改过清单，上次的点头不算", web, 1, GO, (d1,), want="没写是谁点的")
d2 = one(web, 1, MEMBER, ("asked",))


def late_add():
    with Tx(conn("web"), 1) as k:
        k.execute(LIST, (1, "201", "waiting", None, d3))
        time.sleep(0.5)


def nod_now():
    time.sleep(0.15)
    with Tx(conn("web"), 1) as k:
        k.execute("update work.runs set state='asked' where id=%s", (d3,))
        seen.append(
            k.execute("select count(*) from work.run_items where run_id=%s", (d3,)).fetchone()[0]
        )


d3, seen = one(web, 1, MEMBER, ("draft",)), []
e = together(late_add, nod_now)
check(
    "正在往清单里加的时候来请人点头，等它加完：点头的人看到的是全的",
    e == [None, None] and seen == [1],
    (e, seen),
)


def late_change():
    with Tx(conn("web"), 1) as k:
        k.execute("update work.run_items set want='{\"stock\":7}' where run_id=%s", (d3,))
        time.sleep(0.5)


def nod_reads():
    time.sleep(0.15)
    with Tx(conn("web"), 1) as k:
        k.execute("update work.runs set state='asked' where id=%s", (d3,))
        seen.append(
            k.execute(
                "select want->>'stock' from work.run_items where run_id=%s", (d3,)
            ).fetchone()[0]
        )


one(web, 1, "update work.runs set state='draft' where id=%s", (d3,))
seen.clear()
e = together(late_change, nod_reads)
check(
    "正在换清单的时候来请人点头，也等它换完：不会看着旧的点了头，做的是新的",
    e == [None, None] and seen == ["7"],
    (e, seen),
)
fails(
    "一建出来就在等人点头的，清单也不许再加",
    web,
    1,
    LIST,
    (1, "1", "waiting", None, d2),
    want="不能再加",
)
free_ = one(
    web,
    1,
    "insert into work.runs(team_id,kind,by_whom,click_id,state) values (1,'pull','系统',gen_random_uuid(),'running') returning id",
)
check(
    "不用点头的单，做着的时候还能往清单里加",
    one(worker, 1, LIST, (1, "1", "waiting", None, free_)) == 1,
)

RI = "insert into work.run_items(month,run_id,seq,team_id,target_type,target_key,state) select month,id,%s,%s,'listing','1',%s from work.runs where id=%s"
one(web, 1, RI, (1, 1, "waiting", a2))
fails("清单同一行写两遍，被拒", web, 1, RI, (1, 1, "waiting", a2), want="_pkey")
fails(
    "清单挂到别人的操作单，被拒",
    web,
    2,
    "insert into work.run_items(month,run_id,seq,team_id,target_type,target_key) values (date_trunc('month',now() at time zone 'utc')::date,%s,1,2,'x','1')",
    (a,),
    want="violates foreign key",
)
one(web, 1, "update work.runs set state='done' where id=%s", (a2,))
fails(
    "做完的单，改不回去",
    worker,
    1,
    "update work.runs set state='running' where id=%s",
    (a2,),
    want="已经结束",
)
one(web, 1, "update work.run_items set state='stopped' where run_id=%s", (a2,))
fails(
    "停了的那一个，不能再往下做",
    worker,
    1,
    "update work.run_items set state='handed' where run_id=%s",
    (a2,),
    want="已经停了",
)
fails("没成不写原因，被拒", web, 1, RI, (2, 1, "failed", a2), want="check")
fails(
    "操作单写别的团队的店，被拒",
    web,
    2,
    "insert into work.runs(team_id,kind,by_whom,click_id,shop_id) values (2,'x','乙',gen_random_uuid(),1)",
    want="foreign key",
)
fails(
    "团队编号写错成没有的团队（操作单），被拒",
    web,
    99,
    "insert into work.runs(team_id,kind,by_whom,click_id) values (99,'x','x',gen_random_uuid())",
    want="violates foreign key",
)
check(
    "单的种类不写死：别的模块起个新名字就能用，不用改表",
    one(
        web,
        1,
        "insert into work.runs(team_id,kind,by_whom,click_id) values (1,'something_new','甲',gen_random_uuid()) returning id",
    )
    > 0,
)

bad_values("work.runs.state=zzz;work.run_items.state=zzz")

# ===== 清旧单 =====
OLD = "insert into work.runs(team_id,kind,by_whom,by_system,click_id,state,failed,finished_at,month) select 1,'old',%s,%s,gen_random_uuid(),%s,%s,now()-%s*interval '1 month',(now()-%s*interval '1 month')::date returning id"


def old(who, months, state="done", failed=0):
    return one(worker, 1, OLD, (who, who == "系统", state, failed, months, months))


gone = [old("系统", 8), old("系统", 8), old("甲", 25), old("系统", 25, "failed", 3)]
stay = [old("系统", 6), old("系统", 8, "done", 1), old("系统", 8, "failed"), old("甲", 8)]
live = one(
    web,
    1,
    "insert into work.runs(team_id,kind,by_whom,click_id,state) values (1,'old','甲',gen_random_uuid(),'waiting') returning id",
)
pretend("update work.runs set created_at=now()-interval '3 years' where id=%s", (live,))
held = old("系统", 9)
boss.execute("select core.add_part('work.run_items', (now()-interval '9 months')::date)")
pretend(
    "insert into work.run_items(month,run_id,seq,team_id,target_type,target_key) select month,id,1,1,'x','1' from work.runs where id=%s",
    (held,),
)
fails("清旧单，网页调不了", web, 1, "select work.clear_runs(10)", want="permission denied")
check(
    "清旧单一次只删这么多张，接着调到 0 为止",
    [one(worker, None, "select work.clear_runs(3)") for _ in range(3)] == [3, 1, 0],
)
left = {r[0] for r in boss.execute("select id from work.runs where kind='old'").fetchall()}
check(
    "系统自己排的、全做成的留 7 个月；人点的和没做成的留 2 年；还没做完的、清单还在的不动",
    left == {*stay, live, held},
    (left, gone, stay, live, held),
)

# ===== 反复问的几句，各走自己的小索引 =====
pretend(
    """insert into work.runs(team_id,kind,by_whom,click_id,state,failed,started_at)
       select 1,'bulk','甲',gen_random_uuid(), case when g%%400=1 then 'running' when g%%400=2 then 'failed' when g%%400=3 then 'asked' else 'done' end, (g%%400=4)::int, now()
         from generate_series(1,20000) g"""
)
boss.execute("analyze work.runs")
wrong = {}
for index, sql in (
    ("runs_live", "state in ('queued','running','waiting') order by id desc"),
    ("runs_bad", "(state = 'failed' or failed > 0) order by id desc"),
    ("runs_asked", "state = 'asked' order by created_at"),
    (
        "runs_unsure",
        "state in ('draft','asked','queued') and started_at is null and good_until < now()",
    ),
):
    plan = "\n".join(
        x[0]
        for x in rows(
            web, 1, f"explain select id from work.runs where team_id=1 and {sql} limit 50"
        )
    )
    if index not in plan or "Seq Scan" in plan:
        wrong[index] = plan
check(
    "“在做”“没做成”“请你点头”“过了点还没开始的”，各走自己那个小索引，不翻整张表", wrong == {}, wrong
)

isolated("work")
rights(
    "work",
    """runs(team_id,kind,by_whom,click_id,state,good_until,needs_nod,busy_key,shop_id,total,why) team insert
       runs(state,needs_nod,nod_by,nod_at,stop_at,good_until,total,why) team update
       runs worker insert update
       run_items(month,run_id,seq,team_id,target_type,target_key,base,want,state,why) team insert
       run_items(base,want,state,why) team update""",
)
done()
