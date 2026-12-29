"""读订单。"""

from typing import Any

from server.core.db import Conn


def counts(conn: Conn, shop_ids: list[int]) -> dict[int, dict[str, Any]]:
    """每家店有多少订单，更新到什么时候。"""
    rows = conn.execute(
        "select s.id, (select count(*) from orders o where o.shop_id = s.id) as orders,"
        " m.synced_to, m.problem"
        " from shops s left join order_marks m on m.shop_id = s.id where s.id = any(%s)",
        (shop_ids,),
    )
    return {r["id"]: r for r in rows}
