"""后台任务。"""

from sim.wiring.core import db, queue
from sim.wiring.core.runtime import each, teams
from sim.wiring.modules.library.public import put_metric

from . import service


def look(team_id: int | None, ids: list[int]) -> None:
    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            put_metric(conn, "season_hot", service.mark(conn, team, ids))

    each("算当季，团队", teams(team_id), one)


def rebuild(team_id: int | None = None) -> None:
    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            rows = conn.execute("select product_id from catalog.pub_offers").fetchall()
            ids = [r["product_id"] for r in rows]
            queue.put_ids(conn, "season.look", team_id=team, ids=ids)

    each("当季从头算一遍，团队", teams(team_id), one)
