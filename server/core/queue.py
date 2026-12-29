"""后台任务队列。业务只用 enqueue()，不引用 jobs 里的东西。

任务和业务数据写在同一个事务里：事务没成，任务也不存在。
"""

from typing import Any, Literal

import procrastinate
from procrastinate import exceptions

from server.core.db import CONNECT_KWARGS, Conn
from server.core.settings import get_settings

app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(
        conninfo=get_settings().database_url.get_secret_value(), kwargs=CONNECT_KWARGS
    ),
    # 关机一整天，开机后定时的事补最近一次；再早的不补
    periodic_defaults={"max_delay": 86400},
)


#: 人在等的另有几个线程，后台再忙也不用排队。数字是同时做几件
Lane = Literal["urgent", "normal"]
LANES: dict[Lane, int] = {"urgent": 6, "normal": 24}


def enqueue(conn: Conn, task: str, *, lock: str, lane: Lane = "normal", **args: Any) -> bool:
    """排一个任务。lock 相同的任务一个做完才做下一个；已经有一个在排队就不再排，返回 False。

    lane：人在等的放 urgent，其余放 normal。
    """
    job = app.configure_task(
        name=task, queue=lane, lock=lock, queueing_lock=f"{task}:{lock}", connection=conn
    )
    try:
        with conn.transaction():  # 撞上排队锁时只退回这一句，不毁掉外面的事务
            job.defer(**args)
        return True
    except exceptions.AlreadyEnqueued:
        return False
