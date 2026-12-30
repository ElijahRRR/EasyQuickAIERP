"""任务队列谁能用（docs/plan/schema/jobs-grants.sql）。

真的装上 Procrastinate 的表，执行那一份授权，再用各个登录账号去排、去做、去看。排任务走的是 Procrastinate 自己的程序，
不是照着它的语句抄：升级以后它多了新的表和函数、授权漏了，这里会红。
"""
# ruff: noqa: E501

import asyncio

import procrastinate
import psycopg
from procrastinate import exceptions
from procrastinate.jobs import Job
from procrastinate.manager import JobManager
from procrastinate.schema import SchemaManager
from procrastinate.sync_psycopg_connector import SyncPsycopgConnector

from tests.schema.build import GROUPS, SCHEMA
from tests.schema.harness import (
    USERS,
    Tx,
    boss,
    check,
    done,
    fails,
    owner,
    rights,
    two_teams,
)

two_teams()
QUEUE = "-csearch_path=jobs"  # 队列自己的函数和触发器不写模块名，靠它找表
web, worker, col, put, watch = (
    psycopg.connect(USERS[x], autocommit=True, options=QUEUE)
    for x in ("web", "worker", "collector", "apply", "watch")
)
manager = JobManager(SyncPsycopgConnector())


def put_in(c, team=None, task="demo.hello", key=None, **args):
    """照 core/queue.py 的写法排一个，连接是调用的人自己的。返回编号；同一个 key 已经在排的是空。"""
    job = Job(
        id=None, queue="normal", lock=None, queueing_lock=key, task_name=task, task_kwargs=args
    )
    try:
        with Tx(c, team) as k:
            return manager.batch_defer_jobs([job], connection=k)[0].id
    except exceptions.AlreadyEnqueued:
        return None


def refused(c, team=None):
    """排不了，而且真的是因为没有权限。连 schema 都进不去的，数据库报的是“没有这个类型”，不是“没有权限”。"""
    try:
        put_in(c, team)
        return "居然排进去了"
    except (psycopg.Error, exceptions.ConnectorException) as e:
        why = repr(e.__cause__ or e)
        return "permission denied" in why or "procrastinate_job_to_defer" in why or why


# ===== 装上 =====
owner.execute("create schema jobs")
owner.execute("set search_path = jobs")
owner.execute(SchemaManager.get_schema())
owner.execute("set search_path = ''")
check(
    "只装了 Procrastinate 的表，还没授权：谁都排不了任务",
    [refused(c) for c in (web, worker, put)] == [True] * 3,
    [refused(c) for c in (web, worker, put)],
)
GRANTS = (SCHEMA / "jobs-grants.sql").read_text(encoding="utf-8")
owner.execute(GRANTS)
owner.execute(GRANTS)
check("那一份授权执行两遍也不报错", True)

# ===== 网页和写入者：只能排 =====
a, b = put_in(web, 1, shop_id=3), put_in(put, ids=[1, 2])
check("网页和写入者都能排任务，拿得回编号", bool(a) and bool(b) and a != b, (a, b))
check(
    "同一件事已经在排了，再排一次只是没排上，不报没有权限",
    [bool(put_in(web, 1, key="copy:3")), put_in(web, 1, key="copy:3"), put_in(put, key="copy:3")]
    == [True, None, None],
)
with web.transaction():
    web.execute("select set_config('app.team_id','1',true)")
    web.execute(
        "insert into collect.batches(team_id,kind,purpose,lane,site) values (1,'product','upload',1,'US')"
    )
    manager.batch_defer_jobs(
        [
            Job(
                id=None,
                queue="normal",
                lock=None,
                queueing_lock=None,
                task_name="undone",
                task_kwargs={},
            )
        ],
        connection=web,
    )
    raise psycopg.Rollback
check(
    "和业务数据在同一个事务里排：事务没成，任务也不存在",
    boss.execute(
        "select count(*) from jobs.procrastinate_jobs where task_name='undone'"
    ).fetchone()[0]
    == 0,
)
for who, c in (("网页", web), ("写入者", put)):
    for what, sql in (
        ("看别人排了什么", "select args from jobs.procrastinate_jobs"),
        ("看什么时候做的", "select * from jobs.procrastinate_events"),
        ("改任务", "update jobs.procrastinate_jobs set priority=9"),
        ("删任务", "delete from jobs.procrastinate_jobs"),
        ("把任务领走", "select jobs.procrastinate_fetch_job_v2(null, 1)"),
        ("撤别人的任务", f"select jobs.procrastinate_cancel_job_v1({a}, false, false)"),
        ("冒充后台报到", "select * from jobs.procrastinate_register_worker_v1()"),
    ):
        fails(f"{who}不能{what}", c, 1, sql, want="permission denied")

# ===== 后台：真的把任务领走、做完 =====
seen = []


def background():
    app = procrastinate.App(
        connector=procrastinate.PsycopgConnector(
            conninfo=USERS["worker"], kwargs={"options": QUEUE}
        ),
        periodic_defaults={"max_delay": 86400},
    )

    @app.task(name="demo.hello", queue="normal")
    def hello(**args):
        seen.append(args)

    @app.task(name="demo.broken", queue="normal", retry=1)
    def broken():
        raise RuntimeError("故意的")

    @app.periodic(cron="* * * * *")
    @app.task(name="demo.every", queue="normal", pass_context=False)
    def every(timestamp):
        seen.append("定时")

    async def go():
        async with app.open_async():
            await app.configure_task("demo.broken").defer_async()
            await app.run_worker_async(wait=False, install_signal_handlers=False)
            old = await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=0)
            await app.job_manager.delete_old_jobs(nb_hours=0, include_failed=True)
            return list(old)

    return asyncio.run(go())


status = "select task_name, status::text, count(*) from jobs.procrastinate_jobs group by 1,2 order by 1,2"
before = watch.execute(status).fetchall()
background()
check(
    "后台领得到网页和写入者排的任务，做得完；定时的排得上；失败的重试得了；做完的清得掉",
    [x for x in seen if x != "定时"] == [{"shop_id": 3}, {"ids": [1, 2]}, {}]
    and boss.execute(status).fetchall() in ([], [("demo.every", "todo", 1)]),
    (seen, boss.execute(status).fetchall()),
)
check(
    "第 6 步起的审核后台，也能领、能记做完",
    [
        boss.execute("select has_table_privilege('eqe_g_audit', c.oid, 'select,insert') and has_table_privilege('eqe_g_audit', c.oid, 'update') and has_table_privilege('eqe_g_audit', c.oid, 'delete') from pg_class c where relname='procrastinate_jobs' and relnamespace='jobs'::regnamespace").fetchone()[0],
        boss.execute("select has_function_privilege('eqe_g_audit', 'jobs.procrastinate_fetch_job_v2(varchar[],bigint)', 'execute')").fetchone()[0],
    ]
    == [True, True],
)  # fmt: skip

# ===== 看门：只看 =====
check("看门数得出积了几个", before == [("demo.hello", "todo", 3)], before)
for what, sql in (
    ("改任务", "update jobs.procrastinate_jobs set priority=9"),
    ("删任务", "delete from jobs.procrastinate_jobs"),
    ("领任务", "select jobs.procrastinate_fetch_job_v2(null, 1)"),
):
    fails(f"看门不能{what}", watch, None, sql, want="permission denied")
check("看门排不了任务", refused(watch) is True, refused(watch))

# ===== 采集接口、看全部：连门都进不去 =====
LOOK = "select count(*) from jobs.procrastinate_jobs"
fails("采集接口看不到任务", col, None, LOOK, want="permission denied for schema jobs")
check("采集接口排不了任务", refused(col) is True, refused(col))
try:
    with Tx(web, all_=True) as k:
        k.execute(LOOK)
    check("网页切到“看全部”以后，也看不到任务", False, "居然成功了")
except psycopg.errors.InsufficientPrivilege as e:
    check("网页切到“看全部”以后，也看不到任务", "schema jobs" in str(e), str(e))

# ===== 一字不差 =====
TABLES = [f"procrastinate_{t}" for t in ("jobs", "events", "workers", "periodic_defers")]
rights(
    "jobs",
    "\n".join(
        [
            *(f"{t} {g} insert" for t in TABLES[:2] for g in ("team", "apply")),
            *(f"procrastinate_jobs(id) {g} select" for g in ("team", "apply")),
            *(f"{t} {g} select insert update delete" for t in TABLES for g in ("worker", "audit")),
            *(f"{t} watch select" for t in TABLES),
        ]
    ),
    hidden=" ".join(f"{t}:{g}" for t in TABLES for g in ("team", "all")),
)
call = {
    r[0]
    for r in boss.execute(
        "select distinct g from pg_proc p, unnest(%s::text[]) g where pronamespace='jobs'::regnamespace and has_function_privilege('eqe_g_'||g, p.oid, 'execute')",
        (list(GROUPS),),
    )
}
number = {
    r[0]
    for r in boss.execute(
        "select distinct g from pg_class c, unnest(%s::text[]) g where relnamespace='jobs'::regnamespace and relkind='S' and has_sequence_privilege('eqe_g_'||g, c.oid, 'usage,select,update')",
        (list(GROUPS),),
    )
}
check(
    "队列的函数和编号，只有排任务的、做任务的用得了",
    call == number == {"team", "worker", "apply", "audit"},
    (call, number),
)
done()
