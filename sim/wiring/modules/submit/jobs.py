"""后台任务。"""

from sim.wiring.core import db, queue
from sim.wiring.core.runtime import each, teams
from sim.wiring.modules.submit import operations


def send_now(team_id: int, ids: list[int]) -> None:
    each("往平台交，第几条", ids, lambda one: operations.send_one(team_id, one))


def rebuild(team_id: int | None = None) -> None:
    """记下来还没交的，再排一次。"""

    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            rows = conn.execute(
                "select id from submit.sends where team_id = %s and state = 'ready'", (team,)
            ).fetchall()
            queue.put_ids(conn, "submit.send_now", team_id=team, ids=[r["id"] for r in rows])

    each("没交的再排一次，团队", teams(team_id), one)
