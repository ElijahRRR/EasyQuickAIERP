"""后台任务。"""

from sim.wiring.core import db, queue
from sim.wiring.core.runtime import each, teams
from sim.wiring.modules.library.public import put_metric
from sim.wiring.modules.orders import operations, service


def on_offers_changed(team_id: int | None, ids: list[int]) -> None:
    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            operations.judge(conn, team, ids)

    each("订单重审，团队", teams(team_id), one)


def review_now(team_id: int, ids: list[int]) -> None:
    """人点了“现在重审”。做的事一样，走人在等的那条道。"""
    on_offers_changed(team_id, ids)


def on_shops_enabled(team_id: int, ids: list[int]) -> None:
    """新启用的店，第一次拉订单。"""
    each("第一次拉单，店", ids, lambda shop: operations.pull(team_id, shop))


def count_sold(team_id: int, ids: list[int]) -> None:
    """这几个商品卖过几单，放到商品库列表上。"""
    with db.tx(db.team(team_id)) as conn:
        put_metric(conn, "sold", service.sold(conn, team_id, ids))


def check(team_id: int, shop_id: int) -> None:
    """每天整段核对一次。一家店一个任务。"""
    operations.pull(team_id, shop_id, checked=True)


def rebuild(team_id: int | None = None) -> None:
    """从头算一遍。听的每一件事都要补得回来：重审、第一次拉单、卖过几单。"""

    def one(team: int) -> None:
        with db.tx(db.team(team)) as conn:
            ordered = service.ordered(conn, team)
            shops = service.never_pulled(conn, team)
            items = service.in_library(conn, team)
            queue.put_ids(conn, "orders.on_offers_changed", team_id=team, ids=ordered)
            queue.put_ids(conn, "orders.on_shops_enabled", team_id=team, ids=shops)
            queue.put_ids(conn, "orders.count_sold", team_id=team, ids=items)

    each("订单从头算，团队", teams(team_id), one)
