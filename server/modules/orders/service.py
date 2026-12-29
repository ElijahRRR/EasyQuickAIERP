"""读订单：待审、列表、一单的全部。"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from server.core import db
from server.core.actor import Actor
from server.core.db import Conn
from server.core.errors import NotFound
from server.core.permissions import read_scope
from server.core.settings import get_settings
from server.modules.collect import service as collected
from server.modules.orders.judge import OrderRules
from server.modules.shops import service as shops

#: 还没发货的才要审。空是平台没给状态，照样审
OPEN = "(l.status is null or l.status in ('Created', 'Acknowledged'))"

#: 一行订单现在算哪一类。人定过的优先，没定过的看机审
_LINE_TAB = """coalesce(l.decision,
    case l.machine_verdict when 'unsure' then 'decide' else l.machine_verdict end)"""
#: 一单里几行不一样时，按要不要人动手排：等你决定、等资料、建议拒绝、通过
_ORDER_TAB = f"""case min(case {_LINE_TAB} when 'decide' then 1 when 'waiting' then 2
    when 'reject' then 3 else 4 end)
    when 1 then 'decide' when 2 then 'waiting' when 3 then 'reject' else 'pass' end"""
#: 一单在沃尔玛那边走到哪了。取消的行不算，除非全取消了
_ORDER_STAGE = """case min(case l.status when 'Acknowledged' then 2 when 'Shipped' then 3
    when 'Delivered' then 4 when 'Refund' then 4 when 'Cancelled' then 9 else 1 end)
    when 1 then 'toconfirm' when 2 then 'toship' when 3 then 'shipped' when 4 then 'delivered'
    else 'cancelled' end"""


@dataclass
class Filter:
    team_id: int | None = None
    shops: list[int] = field(default_factory=list)
    keyword: str = ""
    #: 只在哪一项里找：po、title、sku、asin、tracking。空是都找
    find_in: str = ""
    #: 下单日期，按你那边的日历，两头都算
    day_from: date | None = None
    day_to: date | None = None
    #: 机审原因的代码
    codes: list[str] = field(default_factory=list)
    #: 离最晚发货还剩几小时以内
    left: int | None = None
    page: int = 1
    size: int = 20


_FIND = {
    "po": ("o.po", "o.customer_order_no"),
    "title": ("l.title",),
    "sku": ("l.sku",),
    "asin": ("l.source_asin",),
    "tracking": ("l.tracking_no",),
}


def _where(f: Filter) -> tuple[str, dict[str, Any]]:
    """筛订单的条件。一单里有一行对得上就算。"""
    parts: list[str] = []
    args: dict[str, Any] = {}
    if f.shops:
        parts.append("o.shop_id = any(%(shops)s)")
        args["shops"] = f.shops
    here = ZoneInfo(get_settings().timezone)
    at = "coalesce(o.ordered_at, o.first_seen_at)"
    if f.day_from:
        parts.append(f"{at} >= %(from)s")
        args["from"] = datetime(f.day_from.year, f.day_from.month, f.day_from.day, tzinfo=here)
    if f.day_to:
        parts.append(f"{at} < %(to)s")
        end = f.day_to + timedelta(days=1)
        args["to"] = datetime(end.year, end.month, end.day, tzinfo=here)
    if f.left is not None:
        parts.append("o.ship_by < now() + make_interval(hours => %(left)s)")
        args["left"] = f.left
    if f.codes:
        parts.append(
            "exists (select 1 from order_lines l join order_audits a on a.id = l.audit_id"
            " where l.order_id = o.id and a.code = any(%(codes)s))"
        )
        args["codes"] = f.codes
    if word := f.keyword.strip():
        cols = _FIND.get(f.find_in) or tuple(c for some in _FIND.values() for c in some)
        words = _codes(word)
        if words:  # 一次贴了好几个编号，要一模一样
            args["words"] = words
            test = " or ".join(f"lower({c}) = any(%(words)s)" for c in cols)
        else:
            args["word"] = word.lower()
            test = " or ".join(f"position(%(word)s in lower({c})) > 0" for c in cols)
        parts.append(f"exists (select 1 from order_lines l where l.order_id = o.id and ({test}))")
    return " and ".join(parts) or "true", args


def _codes(word: str) -> list[str]:
    parts = [p.lower() for p in re.split(r"[\s,，、;；]+", word) if p]
    whole = len(parts) > 1 and all(
        re.fullmatch(r"[a-z0-9-]{6,}", p) and re.search(r"\d", p) for p in parts
    )
    return parts if whole else []


def review(actor: Actor, tab: str, f: Filter) -> dict[str, Any]:
    """待审订单的一页，和每个标签页有几单。快到发货时间的在前。"""
    where, args = _where(f)
    with db.tx(read_scope(actor, f.team_id)) as conn:
        args["off"] = shops.machine_only(conn)
        # 先按行找出待审的单，再按单筛。待审的只占很少一部分，这样快
        base = (
            f"with t as (select l.order_id, {_ORDER_TAB} as tab from order_lines l"
            f" where l.machine_verdict is not null and {OPEN}"
            " and l.shop_id <> all(%(off)s) group by l.order_id),"
            f" hit as (select t.*, o.ship_by from t join orders o on o.id = t.order_id"
            f" where {where})"
        )
        tabs = {
            r["tab"]: r["n"]
            for r in conn.execute(base + " select tab, count(*) as n from hit group by tab", args)
        }
        urgent = conn.execute(
            base + " select count(*) as n from hit"
            " where tab = 'decide' and ship_by < now() + interval '12 hours'",
            args,
        ).fetchone()
        picked = "" if tab == "all" else "where tab = %(tab)s"
        ids = [
            r["order_id"]
            for r in conn.execute(
                base + f" select order_id from hit {picked}"
                " order by ship_by nulls last, order_id limit %(size)s offset %(skip)s",
                args | {"tab": tab, "size": f.size, "skip": (f.page - 1) * f.size},
            )
        ]
        rows = _orders(conn, ids)
    assert urgent is not None
    return {
        "rows": rows,
        "total": sum(tabs.values()) if tab == "all" else tabs.get(tab, 0),
        "tabs": {k: tabs.get(k, 0) for k in ("decide", "waiting", "reject", "pass")},
        "urgent": urgent["n"],
    }


def listing(actor: Actor, tab: str, f: Filter) -> dict[str, Any]:
    """订单列表的一页，新的在前。合计不含取消的。"""
    where, args = _where(f)
    with db.tx(read_scope(actor, f.team_id)) as conn:
        base = (
            f"with hit as (select o.id, coalesce(o.ordered_at, o.first_seen_at) as at,"
            f" {_ORDER_STAGE} as tab,"
            " sum(l.amount) filter (where l.status is distinct from 'Cancelled') as amount"
            " from orders o join order_lines l on l.order_id = o.id"
            f" where {where} group by o.id)"
        )
        found = conn.execute(
            base + " select tab, count(*) as n, sum(amount) as amount,"
            " count(*) filter (where amount is null) as blank from hit group by tab",
            args,
        ).fetchall()
        picked = "" if tab == "all" else "where tab = %(tab)s"
        ids = [
            r["id"]
            for r in conn.execute(
                base + f" select id from hit {picked}"
                " order by at desc, id desc limit %(size)s offset %(skip)s",
                args | {"tab": tab, "size": f.size, "skip": (f.page - 1) * f.size},
            )
        ]
        rows = _orders(conn, ids)
    tabs = {r["tab"]: r["n"] for r in found}
    counted = [r for r in found if tab in ("all", r["tab"])]
    return {
        "rows": rows,
        "total": sum(r["n"] for r in counted),
        "tabs": {
            k: tabs.get(k, 0) for k in ("toconfirm", "toship", "shipped", "delivered", "cancelled")
        },
        "amount": sum((r["amount"] for r in counted if r["amount"] is not None), 0),
        "cancelled": sum(r["n"] for r in counted if r["tab"] == "cancelled"),
        "blank": sum(r["blank"] for r in counted if r["tab"] != "cancelled"),
    }


def _orders(conn: Conn, ids: list[int]) -> list[dict[str, Any]]:
    """按给的顺序，一单一单配齐：店铺、每一行、机审依据、谁定的。"""
    heads: dict[int, dict[str, Any]] = {
        r["id"]: r | {"lines": []}
        for r in conn.execute(
            "select o.id, o.team_id, o.shop_id, s.name as shop_name, o.po, o.customer_order_no,"
            " coalesce(o.ordered_at, o.first_seen_at) as ordered_at, o.ship_by, o.deliver_by,"
            " o.city, o.state, o.zip from orders o join shops s on s.id = o.shop_id"
            " where o.id = any(%s)",
            (ids,),
        )
    }
    lines = conn.execute(
        f"select l.id, l.order_id, l.line_no, l.sku, l.source_asin as asin, l.title, l.qty,"
        f" l.amount, l.shipping, l.refund, l.status, l.cancel_reason, l.carrier, l.tracking_no,"
        f" l.tracking_url, l.shipped_at, l.machine_verdict as machine, {_LINE_TAB} as tab,"
        f" {OPEN} as open, a.code, a.reason, a.basis, a.offer_seen_at, a.created_at as audited_at,"
        " l.decision, d.actor_name as decided_by, d.created_at as decided_at, d.note,"
        " b.verdict as then_verdict, b.reason as then_reason, d.audit_id as then_id, l.audit_id"
        " from order_lines l left join order_audits a on a.id = l.audit_id"
        " left join order_decisions d on d.id = l.decision_id"
        " left join order_audits b on b.id = d.audit_id"
        " where l.order_id = any(%s) order by l.order_id, l.id",
        (ids,),
    ).fetchall()
    pictures = collected.images(conn, {r["asin"] for r in lines if r["asin"]})
    asked = collected.latest(
        conn,
        "review",
        {
            (r["asin"], heads[r["order_id"]]["zip"][:5])
            for r in lines
            if r["machine"] == "waiting" and r["asin"] and heads[r["order_id"]]["zip"]
        },
    )
    for r in lines:
        order = heads[r["order_id"]]
        r["image"] = pictures.get(r["asin"])
        if r["machine"] == "waiting":
            r["reason"] = _waiting(asked.get((r["asin"], (order["zip"] or "")[:5])))
        # 你定过以后机审又算过一次，而且说法变了
        changed = (
            r["decision"] and r["audit_id"] != r["then_id"] and r["reason"] != r["then_reason"]
        )
        r["changed"] = f"你定的时候是“{r['then_reason'] or '还没采到价格'}”" if changed else None
        order["lines"].append({k: v for k, v in r.items() if k not in _INSIDE})
    for order in heads.values():
        order["tab"] = _worst([r["tab"] for r in order["lines"] if r["open"]])
        order["stage"] = _stage([r["status"] for r in order["lines"]])
    return [heads[i] for i in ids if i in heads]


#: 只在上面算的时候用，不给页面
_INSIDE = {"order_id", "audit_id", "then_id", "then_reason", "then_verdict"}

#: 采不到的原因，写给人看
WHY = {
    "network": "网络不通",
    "timeout": "打开太慢",
    "blocked": "被亚马逊拦了",
    "captcha": "碰到验证码",
    "zip_switch_failed": "邮编没切过去",
    "zip_not_effective": "邮编没切过去",
    "session_not_ready": "采集还没准备好",
}


def _waiting(last: dict[str, Any] | None) -> str:
    if last is None or (last["state"] in ("waiting", "running") and last["reason_code"] is None):
        return "正在采亚马逊的价格"
    why = WHY.get(last["reason_code"] or "", "没采到")
    if last["state"] in ("waiting", "running"):
        return f"{why}，正在再试（第 {last['tries'] + (last['state'] == 'waiting')} 次）"
    return f"试了 {last['tries']} 次没采到：{why}。过一小时再采"


def _worst(tabs: list[str | None]) -> str | None:
    return next((t for t in ("decide", "waiting", "reject", "pass") if t in tabs), None)


def _stage(states: list[str | None]) -> str:
    alive = [s for s in states if s != "Cancelled"]
    if not alive:
        return "cancelled"
    if any(s not in ("Acknowledged", "Shipped", "Delivered", "Refund") for s in alive):
        return "toconfirm"
    if "Acknowledged" in alive:
        return "toship"
    return "shipped" if "Shipped" in alive else "delivered"


def detail(actor: Actor, order_id: int) -> dict[str, Any]:
    """一单的全部：收件信息、每一行的依据、发生过什么。"""
    with db.tx(read_scope(actor)) as conn:
        found = _orders(conn, [order_id])
        if not found:
            raise NotFound("没找到这一单")
        order = found[0]
        to = conn.execute(
            "select ship_name as name, phone, address1, address2, city, state, zip, country"
            " from orders where id = %s",
            (order_id,),
        ).fetchone()
        audits = conn.execute(
            "select a.created_at as at, a.verdict, a.reason, l.line_no, l.sku"
            " from order_audits a join order_lines l on l.id = a.line_id"
            " where l.order_id = %s order by a.id desc limit 100",
            (order_id,),
        ).fetchall()
        done = conn.execute(
            "select created_at as at, actor_name as who, summary as what from operations"
            " where target_type = 'order' and target_id = %s order by id desc limit 100",
            (order_id,),
        ).fetchall()
    several = len(order["lines"]) > 1
    said = {"pass": "通过", "reject": "建议拒绝", "unsure": "拿不准"}
    events = [
        {
            "at": a["at"],
            "who": "机审",
            "what": f"{said[a['verdict']]}：{a['reason']}" + (f"（{a['sku']}）" if several else ""),
        }
        for a in audits
    ]
    events += done
    events += [
        {"at": x["shipped_at"], "who": "沃尔玛", "what": f"已发货，{x['carrier'] or '没写承运商'}"}
        for x in order["lines"]
        if x["shipped_at"]
    ]
    events.append({"at": order["ordered_at"], "who": "买家", "what": "下单"})
    events.sort(key=lambda e: e["at"], reverse=True)
    return order | {"to": to, "history": events}


def current_rules(conn: Conn, team_id: int) -> tuple[int, OrderRules]:
    """现在用的审核设置。还没设置过的是第 0 版：几个数是默认的，采购方和邮编都空着。"""
    row = conn.execute(
        "select version, body from order_rules where team_id = %s order by version desc limit 1",
        (team_id,),
    ).fetchone()
    return (row["version"], OrderRules.model_validate(row["body"])) if row else (0, OrderRules())


def waiting_for_me(actor: Actor, team_id: int | None) -> int:
    """菜单上的数字：几单等你决定。"""
    return int(review(actor, "decide", Filter(team_id=team_id, size=1))["tabs"]["decide"])


def counts(conn: Conn, shop_ids: list[int]) -> dict[int, dict[str, Any]]:
    """每家店有多少订单，更新到什么时候。"""
    rows = conn.execute(
        "select s.id, (select count(*) from orders o where o.shop_id = s.id) as orders,"
        " m.synced_to, m.problem"
        " from shops s left join order_marks m on m.shop_id = s.id where s.id = any(%s)",
        (shop_ids,),
    )
    return {r["id"]: r for r in rows}
