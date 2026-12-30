"""长任务的进度。页面的进度条和“运行记录”都读 app.runs。

任务先 create()（和业务数据同一个事务），真正动手时用 track() 包起来：
进度马上看得到，做完写“完成”，出错写一句人能看懂的原因。
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from psycopg.types.json import Jsonb

from server.core import db
from server.core.actor import Actor
from server.core.db import Conn

logger = logging.getLogger(__name__)


class RunFailed(Exception):
    """做不下去了，原因给人看。code 决定页面让人去改哪里。"""

    def __init__(self, code: str, reason: str, *, worth_retry: bool = False) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.worth_retry = worth_retry


class RunStopped(Exception):
    """不用做了，比如排队的时候店铺被暂停。不算失败。"""


class TryAgain(Exception):
    """这次没成，过几分钟再来一次。只给后台任务用，由它决定什么时候再来。"""


def create(conn: Conn, actor: Actor, *, team_id: int, shop_id: int | None, kind: str) -> int:
    row = conn.execute(
        "insert into runs (team_id, shop_id, kind, started_by) values (%s, %s, %s, %s)"
        " returning id",
        (team_id, shop_id, kind, actor.name),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def active(conn: Conn, shop_id: int, kind: str) -> int | None:
    """这家店这件事是不是已经在排队或者在做。"""
    row = conn.execute(
        "select id from runs where shop_id = %s and kind = %s and state in ('queued', 'running')"
        " order by id desc limit 1",
        (shop_id, kind),
    ).fetchone()
    return int(row["id"]) if row else None


class Progress:
    def __init__(self, team_id: int, run_id: int, stats: dict[str, Any] | None = None) -> None:
        self.team_id = team_id
        self.run_id = run_id
        #: 上次断在哪里也记在这里，重新开始时从这里接着做
        self.stats: dict[str, Any] = dict(stats or {})

    def update(self, conn: Conn, *, done: int, total: int | None = None, **stats: Any) -> None:
        """和这一页的数据写在同一个事务里，进度不会比数据多。"""
        self.stats.update(stats)
        conn.execute(
            "update runs set done = %s, total = coalesce(%s, total), stats = %s, beat_at = now()"
            " where id = %s",
            (done, total, Jsonb(self.stats), self.run_id),
        )


@contextmanager
def track(team_id: int, run_id: int, *, retry_in: int | None = None) -> Iterator[Progress]:
    """retry_in：值得再试的失败，几秒后再来一次。None 是这次已经是最后一次。"""
    with db.tx(db.team(team_id)) as conn:
        row = conn.execute(
            "update runs set state = 'running', started_at = coalesce(started_at, now()),"
            " beat_at = now(), reason_code = null, reason = null"
            " where id = %s returning stats",
            (run_id,),
        ).fetchone()
    assert row is not None
    try:
        yield Progress(team_id, run_id, row["stats"])
    except RunStopped as e:
        _end(team_id, run_id, "stopped", "stopped", str(e))
    except RunFailed as e:
        logger.warning("任务 %s 没做成：%s", run_id, e.code)
        if e.worth_retry and retry_in is not None:
            minutes = max(1, round(retry_in / 60))
            with db.tx(db.team(team_id)) as conn:
                conn.execute(
                    "update runs set state = 'queued', reason_code = %s, reason = %s where id = %s",
                    (e.code, f"{e.reason}。{minutes} 分钟后自动再试一次", run_id),
                )
            raise TryAgain from e
        _end(team_id, run_id, "failed", e.code, e.reason)
    except Exception:
        _end(team_id, run_id, "failed", "bug", f"程序出错了，编号 {run_id}，细节在日志里")
        logger.exception("任务 %s 出错", run_id)
        raise
    else:
        _end(team_id, run_id, "done", None, None)


def _end(team_id: int, run_id: int, state: str, code: str | None, reason: str | None) -> None:
    with db.tx(db.team(team_id)) as conn:
        conn.execute(
            "update runs set state = %s, reason_code = %s, reason = %s, finished_at = now()"
            " where id = %s",
            (state, code, reason, run_id),
        )


def latest(conn: Conn, shop_ids: list[int]) -> dict[int, dict[str, dict[str, Any]]]:
    """每家店每种任务最近一次的样子：{店铺: {种类: 进度}}。"""
    out: dict[int, dict[str, dict[str, Any]]] = {}
    for r in conn.execute(
        "select distinct on (shop_id, kind) id, shop_id, kind, state, total, done, stats,"
        " reason_code, reason, started_by, created_at, started_at, finished_at"
        " from runs where shop_id = any(%s) order by shop_id, kind, id desc",
        (shop_ids,),
    ):
        out.setdefault(r["shop_id"], {})[r["kind"]] = r
    return out
