"""后台任务。"""

from sim.wiring.core import db, queue
from sim.wiring.core.runtime import each, teams
from sim.wiring.modules.library import operations


def on_offers_changed(team_id: int | None, ids: list[int]) -> None:
    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            operations.copy_prices(conn, team, ids)

    each("商品库抄价格，团队", teams(team_id), one)


def rebuild(team_id: int | None = None) -> None:
    """从头算一遍：每个团队的每个商品都排一次。"""

    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            rows = conn.execute(
                "select product_id from library.items where team_id = %s", (team,)
            ).fetchall()
            queue.put_ids(
                conn,
                "library.on_offers_changed",
                team_id=team,
                ids=[r["product_id"] for r in rows],
            )

    each("商品库从头抄一遍，团队", teams(team_id), one)
