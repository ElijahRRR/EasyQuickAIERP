"""读商品库。"""

from typing import Any

from psycopg import sql

from sim.wiring.core.db import Conn


class NotFilterable(Exception):
    """没登记过，或者登记成不能筛的数。"""


def items(
    conn: Conn,
    team_id: int,
    product_id: int | None = None,
    metric: str | None = None,
    least: int | None = None,
) -> list[dict[str, Any]]:
    """别的模块算的数，这里不认识，登记了哪几个就给哪几个。空是还没算，不是 0。

    算它的那一块关着，这个数就不给，也不能按它筛：停在关之前那一刻的旧数，会让人照着它做事。

    metric 和 least 是按其中一个数筛。列名先对过登记表才拼进去。
    """
    only: sql.Composable = sql.SQL("")
    if metric is not None:
        known = (
            "select 1 from library.metrics where code = %s and can_filter and core.is_on(owner, %s)"
        )
        if conn.execute(known, (metric, team_id)).fetchone() is None:
            raise NotFilterable(metric)
        only = sql.SQL("and i.{} >= %(least)s").format(sql.Identifier(metric))
    return conn.execute(
        sql.SQL(
            "with shown as materialized (select code from library.metrics"
            "   where core.is_on(owner, %(team)s))"
            " select i.product_id, i.cost_cents, i.stock,"
            " (select coalesce(jsonb_object_agg(code, to_jsonb(i) -> code), jsonb_build_object())"
            "   from shown) as metrics from library.items i where i.team_id = %(team)s"
            " and (%(id)s::bigint is null or i.product_id = %(id)s) {}"
            " order by i.product_id limit 50"
        ).format(only),
        {"team": team_id, "id": product_id, "least": least},
    ).fetchall()
