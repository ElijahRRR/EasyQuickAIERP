"""机审任务：找出要审的订单行，缺价格的去采，采到了就审。

一个团队一次审完，不分店：全在自己的数据库里算，几千行一两秒。拉完订单、采完一批、
改了审核设置，都会排一次。同一个团队排着的只留一次，所以多排几次没关系。

机审只写 machine_verdict 和 audit_id。人定了什么（decision）它不碰。
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from server.core import db, queue
from server.core.db import Conn
from server.core.queue import Lane
from server.modules.collect import operations as collect
from server.modules.collect import service as collected
from server.modules.orders import service
from server.modules.orders.judge import Line, Offer, Verdict, judge, zip5

logger = logging.getLogger(__name__)

#: 只审最近这么久下的单
WINDOW = timedelta(days=3)
#: 价格超过这么久就不算数，要重新采
FRESH = timedelta(hours=24)
#: 没采到或者缺东西的，隔这么久再采一次
AGAIN = timedelta(hours=1)
#: 一直采不到，这么久以后不再试，交给人看
GIVE_UP = timedelta(hours=72)

_PICK = f"""
    select l.id, l.sku, l.source_asin, l.title, l.qty, l.amount, l.machine_verdict, l.decision,
           l.price_after, l.audit_id, o.zip, a.verdict, a.code, a.reason, a.basis, a.rules_version
      from order_lines l join orders o on o.id = l.order_id
      left join order_audits a on a.id = l.audit_id
     where {service.OPEN}
       and (coalesce(o.ordered_at, o.first_seen_at) > %(since)s or l.machine_verdict = 'waiting')
     order by l.id
"""


def start(conn: Conn, team_id: int, *, lane: Lane = "normal", everything: bool = False) -> None:
    """排一次机审。everything：审核设置改了，审过的也重新算一遍。"""
    queue.enqueue(
        conn,
        "orders.review_all" if everything else "orders.review",
        lock=f"team:{team_id}:review",
        lane=lane,
        team_id=team_id,
    )


def run(team_id: int, *, everything: bool = False) -> dict[str, int]:
    now = datetime.now(UTC)
    count: dict[str, int] = {}
    with db.tx(db.team(team_id)) as conn:
        version, rules = service.current_rules(conn, team_id)
        lines = [
            r
            for r in conn.execute(_PICK, {"since": now - WINDOW}).fetchall()
            if _needs(r, everything)
        ]
        pairs = {_pair(r) for r in lines if r["source_asin"] and zip5(r["zip"])}
        offers = collected.offers(conn, pairs)
        asked = collected.latest(conn, "review", pairs)
        want: set[tuple[str, str]] = set()
        for r in lines:
            offer, last = offers.get(_pair(r)), asked.get(_pair(r))
            fresh = offer is not None and offer["seen_at"] >= max(r["price_after"], now - FRESH)
            # 这一单进来以后采的才算；更早那次失败的也不算
            if last and last["created_at"] < r["price_after"] and last["finished_at"]:
                last = None
            v = judge(
                _line(r),
                _offer(offer) if fresh else None,
                rules,
                _failed(last) if not fresh else None,
            )
            old_enough = now - r["price_after"] > GIVE_UP
            if v.said == "waiting" and old_enough:
                v = Verdict("unsure", "not_got", "3 天都没采到亚马逊的价格，要你看", v.basis)
            elif (
                v.again
                and not old_enough
                and not r["decision"]
                and _time_to_ask(offer if fresh else None, last, now)
            ):
                want.add(_pair(r))
            if _save(conn, team_id, r, v, version, offer["seen_at"] if fresh and offer else None):
                count[v.said] = count.get(v.said, 0) + 1
        if want:
            count["asked"] = collect.want(conn, team_id, want)
    if count:
        logger.info("团队 %s 机审：%s", team_id, count)
    return count


def _needs(r: dict[str, Any], everything: bool) -> bool:
    if r["code"] == "zip_blocked" and r["machine_verdict"] == "reject":
        return False  # 黑名单邮编定了就不改，要改只能人点“重新审”
    if r["machine_verdict"] in (None, "waiting") or everything:
        return True
    if r["decision"] is None and r["machine_verdict"] == "unsure":
        return True
    # 审过的不反复审，除非订单本身变了：买家改了数量，或者补上了货源
    b = r["basis"] or {}
    now = (zip5(r["zip"]), r["source_asin"], r["qty"], _plain(r["amount"]))
    return now != (b.get("zip"), b.get("asin"), b.get("qty"), b.get("amount"))


def _time_to_ask(offer: dict[str, Any] | None, last: dict[str, Any] | None, now: datetime) -> bool:
    """在排队的不用再排（库里也拦着）；刚采过的等一小时。"""
    tried = [at for at in (offer and offer["seen_at"], last and (last["finished_at"] or now)) if at]
    return not tried or now - max(tried) > AGAIN


def _failed(last: dict[str, Any] | None) -> str | None:
    if last is None or last["finished_at"] is None:
        return None
    return str(last["reason_code"] if last["state"] == "failed" else last["state"])


def _pair(r: dict[str, Any]) -> tuple[str, str]:
    return r["source_asin"], zip5(r["zip"])


def _line(r: dict[str, Any]) -> Line:
    return Line(r["zip"], r["source_asin"], r["sku"], r["title"], r["qty"], r["amount"])


def _offer(o: dict[str, Any] | None) -> Offer | None:
    return Offer(**{k: o[k] for k in Offer.__dataclass_fields__}) if o else None


def _plain(v: Any) -> Any:
    return str(v) if isinstance(v, Decimal) else v


def _save(
    conn: Conn, team_id: int, r: dict[str, Any], v: Verdict, version: int, seen: datetime | None
) -> bool:
    """写下这次的结论。和上次一样就不写，返回 False。

    最后都带着 price_after 去改：正算着的时候你点了“重新采”，这次算的就不作数。
    """
    if v.said == "waiting":
        # 已经有结论的，等新价格的时候先留着原来的。换了货源或者邮编，原来的就不作数了
        old = r["basis"] or {}
        same_goods = all(old.get(k) == v.basis[k] for k in ("asin", "zip"))
        if r["machine_verdict"] == "waiting" or (r["machine_verdict"] and same_goods):
            return False
        return _set(conn, r, "waiting", None)
    basis = {k: _plain(x) for k, x in v.basis.items()}
    same = (v.said, v.code, v.reason, basis) == (r["verdict"], r["code"], r["reason"], r["basis"])
    if same and r["machine_verdict"] == v.said:
        return False
    row = conn.execute(
        "insert into order_audits (team_id, line_id, verdict, code, reason, basis, rules_version,"
        " offer_seen_at) values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (team_id, r["id"], v.said, v.code, v.reason, Jsonb(basis), version, seen),
    ).fetchone()
    assert row is not None
    return _set(conn, r, v.said, row["id"])


def _set(conn: Conn, r: dict[str, Any], said: str, audit_id: int | None) -> bool:
    done = conn.execute(
        "update order_lines set machine_verdict = %s, audit_id = %s"
        " where id = %s and price_after = %s",
        (said, audit_id, r["id"], r["price_after"]),
    )
    return done.rowcount == 1
