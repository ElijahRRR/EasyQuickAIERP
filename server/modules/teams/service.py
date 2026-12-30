"""读团队。"""

from typing import Any

from server.core.actor import Actor
from server.core.db import tx
from server.core.errors import NotAllowed, NotFound, UserError
from server.core.permissions import read_scope


def visible(actor: Actor) -> list[dict[str, Any]]:
    with tx(read_scope(actor)) as conn:
        return conn.execute("select id, name from teams order by id").fetchall()


def target(actor: Actor, team_id: int | None) -> int:
    """新建东西时放在哪个团队。成员永远是自己的团队；超级用户必须说明白。"""
    if not actor.superuser:
        if actor.team_id is None:
            raise NotAllowed("这个账号还没有加入团队")
        return actor.team_id
    if team_id is None:
        raise UserError("no_team", "先选属于哪个团队", field="teamId")
    if team_id not in {t["id"] for t in visible(actor)}:
        raise NotFound("没有这个团队")
    return team_id
