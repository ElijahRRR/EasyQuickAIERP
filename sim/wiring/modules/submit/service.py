"""读账本。"""

from typing import Any

from sim.wiring.core.db import Conn


def sends(conn: Conn, team_id: int, shop_id: int) -> list[dict[str, Any]]:
    return conn.execute(
        "select s.id, a.label as action, s.about, s.state, s.why, s.receipt from submit.sends s"
        " join submit.actions a on a.action = s.action"
        " where s.team_id = %s and s.shop_id = %s order by s.id desc limit 50",
        (team_id, shop_id),
    ).fetchall()


def results(conn: Conn, team_id: int, ids: list[int]) -> list[dict[str, Any]]:
    """这几条对着什么，成没成。还没有结果的不给。听到 submit.settled 以后来问。"""
    return conn.execute(
        "select id, action, about, state = 'done' as done, why from submit.sends"
        " where team_id = %s and id = any(%s) and state in ('done', 'refused') order by id",
        (team_id, ids),
    ).fetchall()
