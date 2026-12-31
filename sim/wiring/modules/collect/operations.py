"""收结果，写结果。"""

import logging
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from sim.wiring.core import db, registry, switches
from sim.wiring.core.db import Conn

logger = logging.getLogger(__name__)


def deliver(conn: Conn, parcel: UUID, kind: str, body: Any) -> bool:
    """采集交来一份，原样收下。同一份再交一次返回 False，不会多一份。"""
    row = conn.execute(
        "insert into collect.inbox (parcel, kind, body) values (%s, %s, %s)"
        " on conflict (parcel) do nothing returning id",
        (parcel, kind, Jsonb(body)),
    ).fetchone()
    return row is not None


def write_one() -> bool:
    """写入者：取一份，一份一个小事务。写坏的一份记下来放一边，不拖住后面的。"""
    with db.tx(db.shared(), account="apply") as conn:
        # 关着的模块的，先留在收件箱里，打开了再写
        off = switches.off(conn)
        kinds = [k for k, (m, _) in registry.current().handles.items() if m not in off]
        row = conn.execute(
            "select id, kind, body from collect.inbox where state = 'waiting' and kind = any(%s)"
            " order by id limit 1 for update skip locked",
            ([] if "collect" in off else kinds,),
        ).fetchone()
        if row is None:
            return False
        state, error = "done", None
        try:
            with conn.transaction():
                registry.current().handler(row["kind"])(conn, row["body"])
        except Exception as e:
            logger.exception("收件箱第 %s 份没写成", row["id"])
            state, error = "failed", f"{type(e).__name__}: {e}"[:500]
        conn.execute(
            "update collect.inbox set state = %s, error = %s where id = %s",
            (state, error, row["id"]),
        )
        return True


def write_all() -> int:
    n = 0
    while write_one():
        n += 1
    return n


def redo() -> int:
    """处理办法修好了，没写成的重来一遍。原件都还在。"""
    with db.tx(db.shared(), account="apply") as conn:
        return conn.execute(
            "update collect.inbox set state = 'waiting', error = null where state = 'failed'"
        ).rowcount
