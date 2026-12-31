"""给公用的测试用：我听的事，怎么发生一次，才碰得到我的数据。

公用测试有一套现成的（tests/test_sim_wiring.py 的 HAPPENS）。那一套碰不到这一块的，才写在这里。
"""

from sim.wiring.core.db import Conn

from . import operations, service


def bids(conn: Conn, team_id: int) -> None:
    for plan in service.plans(conn, team_id, None, None):
        operations.bid(conn, team_id, plan["id"], 35)


HAPPENS = {"submit.settled": bids}
