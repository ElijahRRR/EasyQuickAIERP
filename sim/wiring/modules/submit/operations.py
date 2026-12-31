"""往平台交。先记账，后交；一条只交一次。"""

from typing import Any

from psycopg.types.json import Jsonb

from sim.wiring.core import db, events, queue
from sim.wiring.core.db import Conn
from sim.wiring.platforms import Refused, read, send


def can(platform: str, action: str) -> bool:
    """这家平台会不会做这个动作。不会的，页面上不给按钮。"""
    return send.can(platform, action)


def put(
    conn: Conn, team_id: int, shop_id: int, action: str, about: str, body: dict[str, Any]
) -> int:
    """记一条要交的。别的模块要改店铺，都从这里进。about 是对着什么，比如 listing:12。"""
    row = conn.execute(
        "insert into submit.sends (team_id, shop_id, action, about, body)"
        " values (%s, %s, %s, %s, %s) returning id",
        (team_id, shop_id, action, about, Jsonb(body)),
    ).fetchone()
    assert row is not None
    queue.put_ids(conn, "submit.send_now", team_id=team_id, ids=[row["id"]])
    return int(row["id"])


def send_one(team_id: int, send_id: int) -> None:
    """等平台的时候不占着事务。标成 sending 以后断了，不会再交一次，等人去查。"""
    with db.tx(db.team(team_id)) as conn:
        row = conn.execute(
            "update submit.sends x set state = 'sending' from shops.pub_shops s"
            " where x.team_id = %s and x.id = %s and x.state = 'ready'"
            " and s.team_id = x.team_id and s.id = x.shop_id"
            " returning x.shop_id, x.action, x.about, x.body, s.platform",
            (team_id, send_id),
        ).fetchone()
    if row is None:
        return
    state = "refused"
    why: str | None = None
    receipt: str | None = None
    where = row["platform"], send_id, row["shop_id"]
    try:
        receipt = send.send(*where, row["action"], row["about"], row["body"])
        state = "done" if read.of(row["platform"]).check(row["shop_id"], receipt) else "sent"
    except Refused as no:
        why = str(no)
    with db.tx(db.team(team_id)) as conn:
        conn.execute(
            "update submit.sends set state = %s, why = %s, receipt = %s"
            " where team_id = %s and id = %s",
            (state, why, receipt, team_id, send_id),
        )
        if state != "sent":  # 有结果了。和写结果在同一个事务里喊，放它的那一块自己来问
            events.emit(conn, "submit.settled", team_id=team_id, ids=[send_id])
