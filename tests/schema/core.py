"""模块 core：团队、隔离的模板、按天按月分开存的表。"""
# ruff: noqa: E501

from datetime import UTC, datetime, timedelta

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
    one,
    owner,
    put,
    rights,
    rows,
    together,
    two_teams,
    watch,
    web,
    worker,
)

two_teams()
today = datetime.now(UTC).date()

# ===== 团队和隔离的模板 =====
fails(
    "两个团队同名，被拒",
    owner,
    None,
    "insert into core.teams(name) values ('甲')",
    want="teams_name_key",
)
check("一个团队只看得到自己这一行", rows(web, 2, "select name from core.teams") == [("乙",)])
fails(
    "建团队只能用建表账号，网页建不了",
    web,
    1,
    "insert into core.teams(name) values ('丙')",
    want="permission denied",
)
fails("采集接口看不到有哪些团队", col, None, "select * from core.teams", want="permission denied")
fails("写入者也看不到", put, None, "select * from core.teams", want="permission denied")

# 随便建一张团队表，套上模板，该有的都要有
owner.execute(
    "create table core.try_notes (id bigint generated always as identity, team_id bigint not null references core.teams, note text)"
)
owner.execute("call core.team_table('core.try_notes', 'insert, update (note)')")
N = "insert into core.try_notes(team_id,note) values (%s,'x')"
one(web, 1, N, (1,))
one(web, 2, N, (2,))
check(
    "一句话就装上隔离：本团队看得到，别的团队看不到，不写团队一行都没有",
    [one(web, t, "select count(*) from core.try_notes") for t in (1, 2, None)] == [1, 1, 0],
)
fails("往别的团队里写，被模板拦下", web, 1, N, (2,), want="row-level security")
with Tx(web, all_=True) as k:
    check(
        "看全部看得到两个团队",
        k.execute("select count(*) from core.try_notes").fetchone()[0] == 2,
    )
fails("没写明给的权限就没有", web, 1, "delete from core.try_notes", want="permission denied")
fails("不跨团队干活的组，碰不到", put, None, "select * from core.try_notes", want="permission")
try:
    owner.execute("call core.team_table('try_notes', 'insert')")
    check("模板要写全“模块.表”，只写表名当场报错", False)
except psycopg.Error as e:
    check("模板要写全“模块.表”，只写表名当场报错", "does not exist" in str(e), str(e))
owner.execute("drop table core.try_notes")

# ===== 按天、按月分开存的表 =====
parts = rows(
    boss,
    None,
    "select t.parent::text, t.every, t.ahead, count(c.oid), bool_and(c.relrowsecurity) from core.timed_tables t join pg_inherits i on i.inhparent=t.parent join pg_class c on c.oid=i.inhrelid group by 1,2,3",
)
check(
    "每张小表都开了隔离，前两个和后面几个都建好了",
    len(parts) == one(boss, None, "select count(*) from core.timed_tables")
    and all(n == ahead + 3 and rls for _, _, ahead, n, rls in parts),
    parts,
)
check(
    "按天分的有，按月分的也有",
    {every for _, every, *_ in parts} == {"day", "month"},
)
TODO = "select parent::text, on_day, todo from core.parts_todo() order by 1, 2"
check("刚建好的库，没有要建、要拿掉的", rows(worker, 1, TODO) == [], rows(worker, 1, TODO))

ADD = "select core.add_part('{}', %s)"
DROP = "select core.drop_part('{}', %s)"
one(worker, 1, ADD.format("catalog.offer_obs"), ("2025-10-01",))
check(
    "满一年的月份，后台能整月拿掉",
    one(worker, 1, DROP.format("catalog.offer_obs"), ("2025-10-01",)) == "offer_obs_202510",
)
fails(
    "没到期的月份，拿不掉",
    worker,
    1,
    DROP.format("catalog.offer_obs"),
    (today - timedelta(days=90),),
    want="还没到期",
)
fails(
    "别的表，拿不掉",
    worker,
    1,
    DROP.format("orders.orders"),
    ("2020-01-01",),
    want="没登记成按天或按月分开存的表",
)
fails(
    "别的表，也建不了小表",
    worker,
    1,
    ADD.format("orders.orders"),
    ("2020-01-01",),
    want="没登记成按天或按月分开存的表",
)
for who, c in (("网页", web), ("采集接口", col), ("写入者", put)):
    fails(
        f"{who}建不了也拿不掉小表",
        c,
        1,
        DROP.format("work.run_items"),
        ("2020-01-01",),
        want="permission denied",
    )

# 按天的
old = today - timedelta(days=15)
one(worker, 1, ADD.format("collect.inbox"), (old,))
one(worker, 1, ADD.format("collect.inbox"), (today - timedelta(days=14),))
check(
    "收件箱满 14 天的那一天，能整天拿掉；刚好第 14 天的还留着",
    [r[1:] for r in rows(worker, 1, TODO)] == [(old, "drop")]
    and one(worker, 1, DROP.format("collect.inbox"), (old,)) == f"inbox_{old:%Y%m%d}"
    and rows(worker, 1, TODO) == [],
    rows(worker, 1, TODO),
)
fails(
    "没到期的那一天，拿不掉",
    worker,
    1,
    DROP.format("collect.inbox"),
    (today - timedelta(days=14),),
    want="还没到期",
)
check(
    "本来就没有的那一天，再拿一次什么都不做",
    one(worker, 1, DROP.format("collect.inbox"), (old,)) is None,
)

# 少了一张，清单说得出来；照清单做完就没有了
gone = f"collect.inbox_{today + timedelta(days=7):%Y%m%d}"
owner.execute(f"drop table {gone}")
check(
    "少建了哪一天，清单里说得出来，照着建好就没有了",
    [r[1:] for r in rows(worker, 1, TODO)] == [(today + timedelta(days=7), "add")]
    and one(worker, 1, ADD.format("collect.inbox"), (today + timedelta(days=7),)) is not None
    and rows(worker, 1, TODO) == [],
    rows(worker, 1, TODO),
)


def month():
    one(conn("worker"), 1, ADD.format("work.run_items"), ("2027-11-01",))


e = together(month, month, month)
check("几个后台同时建下个月的小表，都成功", e == [None] * 3, e)
owner.execute("drop table work.run_items_202711")

w2 = conn("worker")
w2.execute("set time zone interval '+09:00' hour to minute")
one(w2, 1, ADD.format("collect.pace_log"), ("2028-01-01",))
one(w2, 1, ADD.format("collect.inbox"), ("2028-01-01",))
with Tx(boss) as k:
    k.execute("set local time zone 'UTC'")
    bd = [
        r[0]
        for r in k.execute(
            "select pg_get_expr(relpartbound,oid) from pg_class where relname in ('pace_log_202801','inbox_20280101') order by relname desc"
        )
    ]
check(
    "机器在别的时区，每月的边界仍是标准时间零点",
    "'2028-01-01 00:00:00+00'" in bd[0] and "'2028-02-01 00:00:00+00'" in bd[0],
    bd,
)
check("按天的，一天一张", "('2028-01-01') TO ('2028-01-02')" in bd[1], bd)
owner.execute("drop table collect.inbox_20280101")
owner.execute("alter table collect.pace_log detach partition collect.pace_log_202801")
fails(
    "摘下来的月份，不会自动挂回去",
    worker,
    1,
    ADD.format("collect.pace_log"),
    ("2028-01-01",),
    want="已经摘下来",
)
owner.execute("drop table collect.pace_log_202801")

# 加一张新的：登记一行就有
owner.execute(
    "create table core.try_days (at timestamptz not null, n integer) partition by range (at)"
)
fails("不登记的，建不了小表", worker, 1, ADD.format("core.try_days"), (today,), want="没登记")
owner.execute("call core.timed_table('core.try_days', 'day', 3, 2)")
owner.execute("insert into core.try_days values (now(), 1)")
owner.execute("select core.add_part('core.try_days', (now() at time zone 'utc')::date - 5)")
check(
    "加一张按天分的表，只登记一行：小表自动建好，存得进去，到期的列得出来",
    one(boss, None, "select count(*) from pg_inherits where inhparent='core.try_days'::regclass")
    == 6
    and [r[2] for r in rows(worker, 1, TODO)] == ["drop"],
)
owner.execute("update core.timed_tables set keep=5 where parent='core.try_days'::regclass")
check("留多久是表里的一个数，改了马上算数", rows(worker, 1, TODO) == [], rows(worker, 1, TODO))
fails(
    "留多久，程序账号改不了",
    worker,
    1,
    "update core.timed_tables set keep=1",
    want="permission denied",
)
owner.execute("drop table core.try_days")
owner.execute(
    "delete from core.timed_tables t where not exists (select from pg_class c where c.oid=t.parent)"
)

# ===== 关掉一块 =====
OFF = "insert into core.switches(module,team_id,why,by_whom) values (%s,%s,'试一下','甲')"
one(worker, 1, OFF, ("library", None))
one(worker, 1, OFF, ("publish", 2))
SEE = "select array_agg(module order by module) from core.switches"
check(
    "整个系统关的，每个团队都看得到；只对一个团队关的，别的团队看不到",
    [one(web, t, SEE) for t in (1, 2)] == [["library"], ["library", "publish"]],
)
check("写入者看得到全部，没有团队也看得到", one(put, None, SEE) == ["library", "publish"])
fails("同一块整个关两遍，被拒", worker, 1, OFF, ("library", None), want="switches")
fails("网页账号自己关不了，要排任务让后台来关", web, 1, OFF, ("orders", 1), want="denied")
fails(
    "不写为什么，关不了",
    worker,
    1,
    "insert into core.switches(module,why,by_whom) values ('orders','','甲')",
    want="check",
)

# ===== 没做成的，做过的 =====
one(
    worker,
    1,
    "insert into core.failures(job_id,module,task,args,team_id,error) values (7,'library','copy_offers','{}',1,'坏了')",
)
fails("没做成的任务，团队账号看不到", web, 1, "select * from core.failures", want="denied")
with Tx(web, all_=True) as k:
    check(
        "看全部的人看得到没做成的",
        k.execute("select count(*) from core.failures where fixed_at is null").fetchone()[0] == 1,
    )
fails(
    "写了修好，不写是谁，被拒",
    worker,
    1,
    "update core.failures set fixed_at=now() where job_id=7",
    want="check",
)
one(worker, 1, "insert into core.done_jobs(job_id) values (7)")
fails(
    "同一个任务记两次“做过了”，被拒：重做的那一次就知道不用做了",
    worker,
    1,
    "insert into core.done_jobs(job_id) values (7)",
    want="done_jobs_pkey",
)

# ===== 关着没有 =====
one(
    worker, 1, "insert into core.switches(module,team_id,why,by_whom) values ('orders',2,'试','甲')"
)
one(
    worker,
    1,
    "insert into core.switches(module,team_id,why,by_whom) values ('money',null,'试','甲')",
)
ON = "select core.is_on('orders',1), core.is_on('orders',2), core.is_on('orders'), core.is_on('money',1), core.is_on('shops',1)"
check(
    "只对乙关，甲照开；全部关，谁都关。网页、采集接口、写入者问到的一样，它们没有一个看得全那张表",
    [rows(c, 1, ON) for c in (web, col, put)] == [[(True, False, True, False, True)]] * 3,
)
boss.execute("delete from core.switches where why='试'")

# ===== 认过的那份库 =====
OK = "select core.site_ok()"
check("测试库认过，每个程序问到的都一样", [one(c, None, OK) for c in (web, col, put)] == [True] * 3)
boss.execute("update core.site set timeline = timeline + 1")
moved = [one(c, None, OK) for c in (web, col, put)]
again = one(owner, None, "select core.confirm_site('real','甲','从备份恢复')")
check(
    "时间线对不上（从备份恢复出来的），马上不许；再认一次，命令行知道是“换过地方”，要先关总闸",
    moved == [False] * 3 and again == "moved" and one(web, None, OK) is True,
)
boss.execute("update core.site set db_name = 'other'")
copied = one(web, None, OK)
boss.execute("update core.site set db_name = current_database(), data_dir = '/else'")
check(
    "照正式库复制出来的、拷到别的文件夹的，也不算认过",
    (copied, one(web, None, OK)) == (False, False),
)
boss.execute("delete from core.site")
check(
    "从没认过的，不许；头一次认是 new，再认一次是 same",
    one(web, None, OK) is False
    and one(owner, None, "select core.confirm_site('rehearsal','甲','演练')") == "new"
    and one(owner, None, "select core.confirm_site('rehearsal','甲','演练')") == "same"
    and one(web, None, "select core.site_kind()") == "rehearsal",
)
fails(
    "程序账号改不了“认过的是哪一份”",
    worker,
    1,
    "update core.site set timeline=1",
    want="permission denied",
)
fails(
    "程序账号自己认不了",
    worker,
    1,
    "select core.confirm_site('real','我','x')",
    want="permission denied",
)

# ===== 标签上的数字 =====
PUT = "select core.put_counts('orders','orders',%s,%s,%s)"
one(worker, 1, PUT.replace("'orders',%s", "'returns',%s"), (["open"], [None], [7]))
one(worker, 1, PUT.replace("('orders'", "('money'"), (["owed"], [None], [8]))
one(worker, 1, PUT, (["buy", "buy", "decide"], [None, 1, None], [5, 2, 3]))
one(worker, 2, PUT, (["buy"], [None], [9]))
one(worker, 1, PUT, (["buy", "buy"], [None, 1], [4, 1]))
GOT = "select tab, shop_id, n from core.list_counts where module='orders' and list='orders' order by shop_id nulls first"
check(
    "一次交齐一个列表的全部标签，整份换掉，不留旧的；乙的不受影响，也看不到",
    rows(web, 1, GOT) == [("buy", None, 4), ("buy", 1, 1)]
    and rows(web, 2, GOT) == [("buy", None, 9)],
)
check(
    "只换这一个列表的：同一块的别的列表、别的块的同名列表，都还在",
    rows(web, 1, "select module, list, tab, n from core.list_counts where (module, list) <> ('orders','orders') order by 1")
    == [("money", "orders", "owed", 8), ("orders", "returns", "open", 7)],
)  # fmt: skip
fails("没写团队，不许存", worker, None, PUT, (["a"], [None], [1]), want="没写是哪个团队")
fails("个数对不上，不许存", worker, 1, PUT, (["a"], [None], [1, 2]), want="个数不一样")
fails(
    "同一个标签交两个数，被拒",
    worker,
    1,
    PUT,
    (["a", "a"], [None, None], [1, 2]),
    want="list_counts",
)
fails("网页存不了", web, 1, PUT, (["a"], [None], [1]), want="permission denied")

# ===== 还活着没有 =====
for c, item in ((worker, "worker:main"), (put, "apply"), (col, "collect_api"), (watch, "disk")):
    one(c, None, "select core.report_health(%s, true, '好', '1.0')", (item,))
one(watch, None, "select core.report_health('disk', false, '只剩 8%%')")
check(
    "每个程序都报得了到，看门读得到全部，同一样只有一行、写最新的",
    rows(watch, None, "select item, good from core.health order by item")
    == [("apply", True), ("collect_api", True), ("disk", False), ("worker:main", True)],
)
fails("看门碰不到别的表", watch, None, "select * from core.teams", want="permission denied")
fails(
    "网页账号看不到整台机器的情况，只有看全部的人能看",
    web,
    1,
    "select * from core.health",
    want="denied",
)

# ===== 网页交给后台的密钥 =====
drop = one(web, 1, "select core.put_sealed('shops','shop_keys','\\x01','甲')")
fails("网页交进去的，自己读不回来", web, 1, "select * from core.sealed", want="permission denied")
check(
    "后台取得到，用完删掉",
    one(worker, 1, "select body from core.sealed where id=%s", (drop,)) == b"\x01"
    and one(worker, 1, "delete from core.sealed where id=%s", (drop,)) == 1,
)

bad_values(
    "core.switches.module=A B;core.switches.why=;core.failures.times=0;core.teams.name=;core.timed_tables.every=week;core.timed_tables.keep=0;core.timed_tables.ahead=0;core.site.kind=zzz;core.site.why=;core.health.item=A B;core.health.says=;core.list_counts.module=A;core.list_counts.n=-1"
)
rights(
    "core",
    """timed_tables worker select
       switches worker insert delete
       switches apply select
       failures worker select insert update
       failures audit select insert update
       done_jobs worker select insert
       done_jobs audit select insert
       health watch select
       sealed worker select delete""",
    hidden="timed_tables:team timed_tables:all failures:team done_jobs:team done_jobs:all site:team site:all health:team sealed:team sealed:all",
)
done()
