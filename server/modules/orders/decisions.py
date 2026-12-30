"""你对订单的决定：通过、建议拒绝、改回等你决定、重新采、补货源。

只记下来，不向沃尔玛确认、取消或退款。
"""

import re
from collections.abc import Callable
from typing import Any, Literal

from server.core import db, oplog
from server.core.actor import Actor
from server.core.db import Conn
from server.core.errors import NotFound, UserError
from server.core.oplog import Once
from server.core.permissions import read_scope, require
from server.modules.orders import review

Kind = Literal["pass", "reject"]
WORDS = {"pass": "通过", "reject": "建议拒绝"}
#: 一次最多定几行。页面一页 20 单，全选也到不了
MOST = 2000


def decide(
    actor: Actor, kind: Kind, line_ids: list[int], note: str | None, request_id: str
) -> dict[str, Any]:
    """一批订单行标成通过或建议拒绝。已经有人定过的、取消了的、发了货的跳过，返回原因。"""

    def one(conn: Conn, r: dict[str, Any]) -> str | None:
        if why := _shut(r):
            return why
        if r["decision"]:
            return f"{r['decided_by']}已经定过：{WORDS[r['decision']]}"
        _write(conn, actor, r, kind, note)
        return None

    return _each(actor, "orders.decide", line_ids, request_id, one, WORDS[kind], note)


def undo(actor: Actor, line_ids: list[int], request_id: str) -> dict[str, Any]:
    """改回等你决定。"""

    def one(conn: Conn, r: dict[str, Any]) -> str | None:
        if not r["decision"]:
            return "还没有人定过"
        _write(conn, actor, r, "undo", None)
        return None

    return _each(actor, "orders.undo", line_ids, request_id, one, "改回等你决定", None)


def recheck(actor: Actor, line_ids: list[int], request_id: str) -> dict[str, Any]:
    """重新采价格、重新审。现在这份价格不再算数。"""

    def one(conn: Conn, r: dict[str, Any]) -> str | None:
        if why := _shut(r):
            return why
        if r["decision"]:
            return "已经定过了，先改回等你决定"
        conn.execute(
            "update order_lines set machine_verdict = 'waiting', audit_id = null,"
            " price_after = now() where id = %s",
            (r["id"],),
        )
        return None

    return _each(actor, "orders.recheck", line_ids, request_id, one, "重新采价格、重新审", None)


def set_source(actor: Actor, line_id: int, asin: str) -> None:
    """告诉系统这一行的货源是哪个亚马逊商品。同一家店同一个 SKU 还没定的订单一起补上。

    只写在订单上，不改在线商品的货源：那个一改，以后系统就会去动它的价格和库存。
    """
    asin = asin.strip().upper()
    if not re.fullmatch(r"B[0-9A-Z]{9}|[0-9]{9}[0-9X]", asin):
        raise UserError("bad_asin", "ASIN 是 10 位，一般以 B 开头", field="asin")
    with db.tx(read_scope(actor)) as conn:
        found = conn.execute(
            "select team_id, shop_id, sku from order_lines where id = %s", (line_id,)
        ).fetchone()
    if found is None:
        raise NotFound("没找到这一单")
    team_id = found["team_id"]
    require(actor, "orders.source", team_id)
    with db.tx(db.team(team_id)) as conn:
        rows = conn.execute(
            "update order_lines set source_asin = %s where shop_id = %s and sku = %s"
            " and decision is null and (source_asin is null or id = %s)"
            " and (id = %s or machine_verdict is not null)"
            " returning id, order_id",
            (asin, found["shop_id"], found["sku"], line_id, line_id),
        ).fetchall()
        if not rows:
            raise UserError("decided", "已经定过了，先改回等你决定")
        for order_id in {r["order_id"] for r in rows}:
            oplog.record(
                conn,
                actor,
                team_id=team_id,
                action="orders.source",
                target=("order", order_id),
                summary=f"把 {found['sku']} 的货源填成 {asin}",
            )
        review.start(conn, team_id, lane="urgent")


def _shut(r: dict[str, Any]) -> str | None:
    if r["status"] == "Cancelled":
        return "客户已经取消"
    if r["status"] not in (None, "Created", "Acknowledged"):
        return "已经发货了"
    return None


def _write(conn: Conn, actor: Actor, r: dict[str, Any], kind: str, note: str | None) -> None:
    row = conn.execute(
        "insert into order_decisions (team_id, line_id, kind, actor_id, actor_name, note, audit_id)"
        " values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (r["team_id"], r["id"], kind, actor.user_id, actor.name, note, r["audit_id"]),
    ).fetchone()
    assert row is not None
    keep = kind != "undo"
    conn.execute(
        "update order_lines set decision = %s, decision_id = %s where id = %s",
        (kind if keep else None, row["id"] if keep else None, r["id"]),
    )


def _each(
    actor: Actor,
    action: str,
    line_ids: list[int],
    request_id: str,
    one: Callable[[Conn, dict[str, Any]], str | None],
    summary: str,
    note: str | None,
) -> dict[str, Any]:
    """一行一行做，做不了的记下原因，其余照做。超级用户能一次选几个团队的，按团队分开做。"""
    if len(line_ids) > MOST:
        raise UserError("too_many", f"一次最多 {MOST} 行，分几次来")
    with db.tx(read_scope(actor)) as conn:
        teams: dict[int, list[int]] = {}
        for r in conn.execute(
            "select id, team_id from order_lines where id = any(%s) order by id", (line_ids,)
        ):
            teams.setdefault(r["team_id"], []).append(r["id"])
    if not teams:
        raise NotFound("没找到这些订单，刷新看看")
    done, skipped = 0, []
    for team_id, ids in teams.items():
        require(actor, action, team_id)
        with db.tx(db.team(team_id)) as conn:
            once = Once(conn, actor, action, f"{request_id}:{team_id}", team_id)
            result = once.result
            if not once.repeated:
                result = once.finish(_do(conn, actor, action, team_id, ids, one, summary, note))
        done += result["done"]
        skipped += result["skipped"]
    return {"done": done, "skipped": skipped}


def _do(
    conn: Conn,
    actor: Actor,
    action: str,
    team_id: int,
    ids: list[int],
    one: Callable[[Conn, dict[str, Any]], str | None],
    summary: str,
    note: str | None,
) -> dict[str, Any]:
    rows = conn.execute(
        "select l.id, l.team_id, l.order_id, l.status, l.decision, l.audit_id, o.po,"
        " d.actor_name as decided_by"
        " from order_lines l join orders o on o.id = l.order_id"
        " left join order_decisions d on d.id = l.decision_id"
        " where l.id = any(%s) order by l.id for update of l",
        (ids,),
    ).fetchall()
    skipped, orders = [], {}
    for r in rows:
        if why := one(conn, r):
            skipped.append({"line_id": r["id"], "po": r["po"], "why": why})
        else:
            orders[r["order_id"]] = True
    for order_id in orders:
        oplog.record(
            conn,
            actor,
            team_id=team_id,
            action=action,
            target=("order", order_id),
            summary=summary + (f"，备注：{note}" if note else ""),
        )
    if orders and action != "orders.decide":
        review.start(conn, team_id, lane="urgent")
    return {"done": len(rows) - len(skipped), "skipped": skipped}
