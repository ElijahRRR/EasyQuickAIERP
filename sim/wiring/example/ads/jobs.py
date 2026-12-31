"""后台任务。"""

from sim.wiring.core import db, queue
from sim.wiring.core.runtime import each, teams
from sim.wiring.modules.library.public import put_metric
from sim.wiring.platforms import NO, read

from . import operations, service


def pull(team_id: int, shop_id: int) -> None:
    """拉一家店的广告。等平台的时候不占着事务。"""
    with db.tx(db.team(team_id)) as conn:
        platform = service.platform(conn, team_id, shop_id)
    got = read.of(platform).pull_ads(shop_id)
    if got == NO:
        return
    with db.tx(db.team(team_id)) as conn:
        products = service.save(conn, team_id, shop_id, got)
        queue.put_ids(conn, "ads.count", team_id=team_id, ids=products)


def first_pull(team_id: int, ids: list[int]) -> None:
    each("第一次拉广告，店", ids, lambda shop: pull(team_id, shop))


def count(team_id: int, ids: list[int]) -> None:
    """这几个商品花了多少广告费，放到商品库列表上。"""
    with db.tx(db.team(team_id)) as conn:
        put_metric(conn, "ads_spent", service.spent(conn, team_id, ids))


def bid_settled(team_id: int, ids: list[int]) -> None:
    """交上去的有结果了。"""
    with db.tx(db.team(team_id)) as conn:
        operations.settled(conn, team_id, ids)


def rebuild(team_id: int | None = None) -> None:
    """从头算一遍。听的每一件事都要补得回来：第一次拉、花了多少、改出价成没成。"""

    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            shops = service.never_pulled(conn, team)
            queue.put_ids(conn, "ads.first_pull", team_id=team, ids=shops)
            queue.put_ids(conn, "ads.count", team_id=team, ids=service.products(conn, team))
            queue.put_ids(conn, "ads.bid_settled", team_id=team, ids=service.asked(conn, team))

    each("广告从头算，团队", teams(team_id), one)
