"""排后台任务。任务和业务数据写在同一个事务里：事务没成，任务也不存在。"""

from collections.abc import Mapping, Sequence
from typing import Any

from procrastinate import exceptions
from procrastinate.jobs import Job
from procrastinate.manager import JobManager
from procrastinate.sync_psycopg_connector import SyncPsycopgConnector

from sim.wiring.core import registry
from sim.wiring.core.card import Lane
from sim.wiring.core.db import Conn

#: 每条道同时做几件。慢活再多，也只占 slow 那几个
LANES: dict[Lane, int] = {"urgent": 6, "normal": 16, "slow": 8}
#: 一个任务最多带几个编号
BATCH = 500

# 只用来往调用的人给的连接上写，自己不连数据库
_manager = JobManager(SyncPsycopgConnector())


def _job(task: str, lane: Lane, args: Mapping[str, Any], key: str | None = None) -> Job:
    lock = registry.current().lock(task, args)
    return Job(
        id=None, queue=lane, lock=lock, queueing_lock=key, task_name=task, task_kwargs=dict(args)
    )


def put(conn: Conn, jobs: Sequence[tuple[str, Lane, Mapping[str, Any]]]) -> int:
    """一条语句排好多个。一个都不合并，也就不会等别的事务。"""
    if jobs:
        _manager.batch_defer_jobs([_job(*j) for j in jobs], connection=conn)
    return len(jobs)


def put_ids(conn: Conn, task: str, *, team_id: int | None, ids: Sequence[int]) -> int:
    """给自己模块的一个任务排编号，500 个一段。比如新加的商品，排一个自己的任务去抄价格。"""
    module, run = task.split(".")
    lane = registry.current().cards[module].jobs[run]
    return put(conn, [(task, lane, {"team_id": team_id, "ids": p}) for p in parts(ids)])


def parts(ids: Sequence[int]) -> list[list[int]]:
    every = sorted(set(ids))
    return [every[i : i + BATCH] for i in range(0, len(every), BATCH)]


def put_once(conn: Conn, task: str, lane: Lane, key: str, **args: Any) -> bool:
    """同样的 key 已经有一个在排队，就不再排，返回 False。

    只许在很小的事务里用：同一个 key，后来的要等前一个事务提交。
    """
    try:
        with conn.transaction():  # 撞上了只退回这一句
            _manager.batch_defer_jobs([_job(task, lane, args, f"{task}:{key}")], connection=conn)
        return True
    except exceptions.AlreadyEnqueued:
        return False
