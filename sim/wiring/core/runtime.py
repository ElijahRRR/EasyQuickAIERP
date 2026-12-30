"""后台。把每张登记卡上的任务、听的事、定时装到队列上，一条道一条道地跑。

一个任务失败，只影响它自己：别的听众有自己的任务，别的店也有自己的任务。
失败的记下是哪个模块、哪个任务、什么参数、什么错，修好了点重做。
"""

import asyncio
import inspect
import logging
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from typing import Any

import procrastinate
from procrastinate import exceptions
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from sim.wiring.core import db, queue, registry, switches
from sim.wiring.core.card import Card, Every, Lane
from sim.wiring.core.events import HOPS, hops
from sim.wiring.core.queue import LANES

logger = logging.getLogger(__name__)

#: 失败了隔多久再试、最多再试几次。还不行就留在表里等人
RETRY = procrastinate.RetryStrategy(max_attempts=2, wait=30)

#: 正在做的是哪个模块的哪个任务
_doing: ContextVar[tuple[str | None, int | None]] = ContextVar("doing", default=(None, None))


def build(url: str, retry: procrastinate.RetryStrategy = RETRY) -> procrastinate.App:
    """url 是网页和后台用的 team 账号。"""
    app = procrastinate.App(
        connector=procrastinate.PsycopgConnector(conninfo=url, kwargs=db.CONNECT),
        periodic_defaults={"max_delay": 86400},  # 关机一整天，开机后定时的事补最近一次
    )
    for card in registry.current().cards.values():
        for run, lane in card.jobs.items():
            app.task(name=f"{card.name}.{run}", queue=lane, retry=retry, pass_context=True)(
                _guard(card, run, _by_name(card.name, run))
            )
        for e in card.timed:
            task = app.task(name=f"{card.name}.{e.run}.all", queue="normal", pass_context=True)(
                _guard(card, f"{e.run}.all", _round(card, e))
            )
            app.periodic(cron=e.cron)(task)
    app.periodic(cron="* * * * *")(app.task(name="core.rescue", queue="urgent")(_rescue(app)))
    return app


def takes(module: str, run: str) -> Mapping[str, inspect.Parameter]:
    """这个任务收哪些参数。"""
    return inspect.signature(getattr(registry.code(module, "jobs"), run)).parameters


def sample(module: str, run: str) -> dict[str, Any]:
    """这一版的任务内容长什么样。存进合同，以后的代码都要能接。"""
    given = {"ids": [1], HOPS: 1} if "ids" in takes(module, run) else {}
    return {k: 1 for k in takes(module, run) if k != "ids"} | given


def _by_name(module: str, run: str) -> Callable[..., Any]:
    """动手的时候才去模块里找函数。"""
    file = registry.code(module, "jobs")
    known = takes(module, run)  # 卡上写了、代码里没有的，启动时就报

    def call(**args: Any) -> Any:
        # 多出来的不管：别人给事件加了字段，听的人不用跟着改
        return getattr(file, run)(**{k: v for k, v in args.items() if k in known})

    return call


def _guard(card: Card, name: str, fn: Callable[..., Any]) -> Callable[..., None]:
    """每个任务外面都包这一层：看开关、补旧任务缺的字段、记失败。"""
    task = f"{card.name}.{name}"
    added = registry.current().added.get(task, {})

    def run(context: procrastinate.JobContext, **args: Any) -> None:
        job, hop = context.job.id, args.pop(HOPS, 0)
        if switches.is_off(card.name, args.get("team_id")):
            logger.info("%s 关着，%s 不做", card.name, task)
            if name in card.keeps:
                _note(job, card.name, task, args, switches.HELD)
            return
        hopped, doing = hops.set(hop), _doing.set((card.name, job))
        try:
            fn(**{**added, **args})
        except Exception as e:
            _note(job, card.name, task, args, f"{type(e).__name__}: {e}"[:500])
            raise
        finally:
            hops.reset(hopped)
            _doing.reset(doing)
        if context.job.attempts:
            _fixed(job)

    return run


def _round(card: Card, e: Every) -> Callable[..., None]:
    """到点了，一家店排一个任务。哪一家排不上，别的照排。"""

    module, fn = e.each.split(".") if e.each else (None, "")
    lists = getattr(registry.code(module, "public"), fn) if module else None

    def queue_all(timestamp: int) -> None:
        with db.tx(db.all_teams()) as conn:
            items: list[Mapping[str, Any]] = lists(conn) if lists else [{}]

        def one(args: Mapping[str, Any]) -> None:
            key = ":".join(str(v) for v in args.values())
            with db.tx(db.shared()) as conn:
                queue.put_once(conn, f"{card.name}.{e.run}", e.lane, key, **args)

        each(f"{card.name}.{e.run} 排任务", items, one)

    return queue_all


class SomeFailed(Exception):
    """一批里有几个没做成。别的都做完了。"""


def each[T](what: str, items: Iterable[T], do: Callable[[T], object]) -> None:
    """一个一个做，一个出错别的照做。全做完了再报，点出是哪几个。

    每个自己开自己的事务。报错以后整个任务会重做，所以 do 重做一遍不能出错。
    """
    bad: list[str] = []
    for item in items:
        try:
            do(item)
        except Exception as e:
            logger.exception("%s：%s 没做成，接着做下一个", what, item)
            bad.append(f"{item}（{e}）")
    if bad:
        raise SomeFailed(f"{what}：{len(bad)} 个没做成：{'；'.join(bad)}")


def teams(team_id: int | None) -> list[int]:
    """这个任务要替哪几个团队做。写明了就是那一个；大家共用的事是全部团队，只对它关着的不算。"""
    return [team_id] if team_id is not None else switches.teams_on(_doing.get()[0])


def first_time(conn: db.Conn) -> bool:
    """这个任务是不是头一回做到这里。和业务写在同一个事务里。

    任务做完、还没来得及记“做完了”，程序就没了，这个任务会再来一遍。覆盖着写的不怕；
    往后面加一行、发一条提醒这种重做会多出来的，先问这一句。
    """
    job = _doing.get()[1]
    if job is None:
        return True
    row = conn.execute(
        "insert into core.done_jobs (job_id) values (%s) on conflict do nothing returning 1", (job,)
    ).fetchone()
    return row is not None


# ---- 失败的看得见，能重做 ----


def _note(job: int | None, module: str, task: str, args: dict[str, Any], error: str) -> None:
    with db.tx(db.shared()) as conn:
        conn.execute(
            "insert into core.failures as f (job_id, module, task, args, team_id, error)"
            " values (%s, %s, %s, %s, %s, %s) on conflict (job_id) do update"
            " set times = f.times + 1, error = excluded.error, last_at = now(),"
            " fixed_at = null, fixed_by = null",
            (job, module, task, Jsonb(args), args.get("team_id"), error),
        )


def _fixed(job: int | None) -> None:
    with db.tx(db.shared()) as conn:
        conn.execute(
            "update core.failures set fixed_at = now(), fixed_by = '系统' where job_id = %s", (job,)
        )


def failed(module: str | None = None) -> list[dict[str, Any]]:
    """没做成、等人看的。任务名对不上的也在里面，它走不到我们的代码，没有原因可写。"""
    with db.tx(db.shared()) as conn:
        return conn.execute(
            "select j.id, split_part(j.task_name, '.', 1) as module, j.task_name as task, j.args,"
            " coalesce(f.error, '代码里没有这个任务') as error, f.times, f.first_at"
            " from jobs.procrastinate_jobs j left join core.failures f on f.job_id = j.id"
            " where j.status = 'failed'"
            " and (%(m)s::text is null or split_part(j.task_name, '.', 1) = %(m)s)"
            " order by j.id",
            {"m": module},
        ).fetchall()


def redo(module: str | None = None) -> int:
    """修好了，重做。返回重新排了几个。"""
    n = 0
    for job in failed(module):
        with db.tx(db.shared()) as conn:
            try:
                with conn.transaction():
                    conn.execute(
                        "select jobs.procrastinate_retry_job_v2(%s, now(), null, null, null)",
                        (job["id"],),
                    )
                n += 1
            except UniqueViolation:
                # 同一件事已经又排了一次，这一个不用重做
                conn.execute("delete from jobs.procrastinate_jobs where id = %s", (job["id"],))
    return n


def _rescue(app: procrastinate.App) -> Callable[..., Any]:
    async def rescue(timestamp: int = 0) -> None:
        await rescue_stalled(app)

    return rescue


async def rescue_stalled(app: procrastinate.App, seconds: float = 60) -> int:
    """程序被关掉、机器断电时做到一半的，重新排队。"""
    n = 0
    for job in await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=seconds):
        try:
            await app.job_manager.retry_job(job)
            n += 1
        except exceptions.ConnectorException:
            # 同一件事已经又排了一次。不收掉的话它会一直占着
            await app.job_manager.finish_job(
                job, status=procrastinate.jobs.Status.FAILED, delete_job=True
            )
    return n


async def work(
    app: procrastinate.App, lanes: Mapping[Lane, int] = LANES, *, wait: bool = True
) -> None:
    """跑这几条道。人在等的那条可以单独开一个进程：lanes={"urgent": 6}。"""
    # 任务都是普通函数，在同一个线程池里跑。不设的话只有“核数加 4”个线程，
    # 慢活会占满，人在等的也要排队
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(sum(lanes.values()) + 2))
    async with app.open_async():
        await asyncio.gather(
            *(
                app.run_worker_async(
                    queues=[lane],
                    name=lane,
                    concurrency=size,
                    wait=wait,
                    delete_jobs="successful",
                    install_signal_handlers=False,
                    shutdown_graceful_timeout=20,
                )
                for lane, size in lanes.items()
            )
        )
