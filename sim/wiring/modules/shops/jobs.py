"""后台任务。"""

from sim.wiring.core import db
from sim.wiring.modules.shops import service
from sim.wiring.platforms import read


def check_link(team_id: int, shop_id: int) -> None:
    """等平台的时候不占着事务。"""
    with db.tx(db.team(team_id)) as conn:
        platform = service.platform(conn, team_id, shop_id)
    if read.of(platform).test_link(shop_id) is True:
        with db.tx(db.team(team_id)) as conn:
            conn.execute(
                "update shops.shops set link_checked_at = now() where team_id = %s and id = %s",
                (team_id, shop_id),
            )
