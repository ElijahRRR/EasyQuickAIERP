"""喊一声。喊的人不知道谁在听。

在当前事务里，给每个听的人各排一个任务。事务退回，谁也听不到；一个听的人坏了，只有它自己的任务失败，
失败的留在队列表里，修好了能重做。只带编号，听的人自己去读最新的。
"""

from collections.abc import Sequence
from contextvars import ContextVar

from sim.wiring.core import queue, registry
from sim.wiring.core.db import Conn

#: 一件事引出下一件，最多传几手。超过就是转圈了：甲喊乙听，乙又让甲喊
MAX_HOPS = 6
HOPS = "_hops"
hops: ContextVar[int] = ContextVar("hops", default=0)


class BadEvent(Exception):
    """喊错了。当场报，不留到后台才发现。"""


def emit(
    conn: Conn, event: str, *, team_id: int | None, ids: Sequence[int], **more: int | None
) -> int:
    """返回排了几个任务。一段最多 500 个编号。"""
    reg = registry.current()
    spec = reg.events.get(event)
    if spec is None:
        raise BadEvent(f"没有登记过 {event}。在会喊它的模块的 card.py 里写进 emits")
    if spec.per_team != (team_id is not None):
        say = "要写明是哪个团队" if spec.per_team else "是大家共用的，不带团队"
        raise BadEvent(f"{event} {say}")
    if missing := spec.added.keys() - more.keys():
        raise BadEvent(f"{event} 少给了 {'、'.join(sorted(missing))}")
    if extra := more.keys() - spec.added.keys():
        names = "、".join(sorted(extra))
        raise BadEvent(f"{event} 没有登记过 {names}，要加就先写进 card.py 的 added")
    if any(type(v) is not int for v in (*ids, *more.values()) if v is not None):
        raise BadEvent(f"{event} 只能带编号。内容让听的人自己去读最新的")
    hop = hops.get() + 1
    if hop > MAX_HOPS:
        raise BadEvent(f"{event} 已经传了 {MAX_HOPS} 手，多半是转圈了。看 map.md 里谁喊谁听")
    return queue.put(
        conn,
        [
            (task, lane, {"team_id": team_id, "ids": part, **more, HOPS: hop})
            for task, lane in reg.listeners[event]
            for part in queue.parts(ids)
        ],
    )
