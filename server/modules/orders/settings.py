"""审核设置：采购方、黑名单邮编、机审用的几个数。改一次加一版，旧的不动。"""

from typing import Any

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from server.core import db, oplog
from server.core.actor import Actor
from server.core.errors import Conflict
from server.core.permissions import read_scope, require
from server.modules.orders import review, service
from server.modules.orders.judge import OrderRules, Supplier, check


def view(actor: Actor, team_id: int) -> dict[str, Any]:
    with db.tx(read_scope(actor, team_id)) as conn:
        version, rules = service.current_rules(conn, team_id)
        history = conn.execute(
            "select created_at as at, actor_name as who, summary as what from operations"
            " where target_type = 'order_rules' and target_id = %s order by id desc limit 50",
            (team_id,),
        ).fetchall()
    return {"team_id": team_id, "version": version, "body": rules, "history": history}


def save(actor: Actor, team_id: int, rules: OrderRules, version: int) -> None:
    """version 是打开页面时看到的。存好以后，没发货的订单马上按新的重新算一遍。"""
    require(actor, "rules.order", team_id)
    check(rules)
    try:
        with db.tx(db.team(team_id)) as conn:
            now, old = service.current_rules(conn, team_id)
            if now != version:
                raise Conflict("changed", "审核设置刚被别人改过，刷新看看再改")
            said = changes(old, rules)
            if not said:
                return
            conn.execute(
                "insert into order_rules (team_id, version, body, created_by)"
                " values (%s, %s, %s, %s)",
                (
                    team_id,
                    version + 1,
                    Jsonb(rules.model_dump(mode="json", by_alias=True)),
                    actor.name,
                ),
            )
            oplog.record(
                conn,
                actor,
                team_id=team_id,
                action="rules.order",
                target=("order_rules", team_id),
                summary="；".join(said),
            )
            review.start(conn, team_id, lane="urgent", everything=True)
    except UniqueViolation as e:  # 两个人同时点保存
        raise Conflict("changed", "审核设置刚被别人改过，刷新看看再改") from e


_NUMBERS = {
    "cap_rate": ("限价比例", ""),
    "tax_rate": ("税费系数", ""),
    "max_days": ("最长配送时长", " 天"),
    "min_similarity": ("标题相似度", ""),
}


def changes(old: OrderRules, new: OrderRules) -> list[str]:
    said = [
        f"{name}从 {getattr(old, k)}{unit} 改成 {getattr(new, k)}{unit}"
        for k, (name, unit) in _NUMBERS.items()
        if getattr(old, k) != getattr(new, k)
    ]
    gone = [s for s in old.suppliers if s not in new.suppliers]
    added = [s for s in new.suppliers if s not in old.suppliers]
    said += [f"删掉采购方 {_say(s)}" for s in gone] + [f"加上采购方 {_say(s)}" for s in added]
    for word, zips in (
        ("加进", set(new.zips) - set(old.zips)),
        ("移出", set(old.zips) - set(new.zips)),
    ):
        if zips:
            some = "、".join(sorted(zips)[:5]) + (f" 等 {len(zips)} 个" if len(zips) > 5 else "")
            said.append(f"把邮编 {some} {word}黑名单")
    return said


def _say(s: Supplier) -> str:
    upper = f"到 ${s.to}" if s.to is not None else "以上"
    return f"{s.name}（{s.channel} ${s.from_} {upper}，汇率 {s.rate}{'' if s.on else '，停用'}）"
