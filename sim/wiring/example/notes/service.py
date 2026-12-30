"""读写便签。就几句，不另分 operations.py。"""

from typing import Any

from sim.wiring.core.db import Conn


def of(conn: Conn, team_id: int, product_id: int) -> list[dict[str, Any]]:
    return conn.execute(
        "select id, words from notes.notes where team_id = %s and product_id = %s order by id",
        (team_id, product_id),
    ).fetchall()


def add(conn: Conn, team_id: int, product_id: int, words: str) -> int:
    row = conn.execute(
        "insert into notes.notes (team_id, product_id, words) values (%s, %s, %s) returning id",
        (team_id, product_id, words),
    ).fetchone()
    assert row is not None
    return int(row["id"])
