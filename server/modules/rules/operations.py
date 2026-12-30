"""改搬砖规则。改了以后，用这套规则的店跟着变，单独改过的几项不变。"""

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from server.core import db, oplog
from server.core.actor import Actor
from server.core.errors import Conflict, UserError
from server.core.permissions import require
from server.modules.rules import rules, service
from server.modules.rules.rules import Channel, HaulRule


def _channels(rule: HaulRule) -> list[Channel]:
    """模板至少要有一种货的定价；写了哪种就查哪种。"""
    found = sorted({b.channel for b in rule.bands})
    if not found:
        raise UserError("bad_rule", "至少写一段价格区间", field="bands")
    return found


def dump(rule: HaulRule) -> dict[str, object]:
    return rule.model_dump(mode="json", by_alias=True)


def create(actor: Actor, team_id: int, name: str, rule: HaulRule) -> int:
    require(actor, "rules.haul", team_id)
    rules.check(rule, _channels(rule))
    try:
        with db.tx(db.team(team_id)) as conn:
            return insert(conn, actor, team_id, name, rule)
    except UniqueViolation as e:
        raise Conflict("name_taken", f"已经有一套叫“{name}”", field="name") from e


def insert(conn: db.Conn, actor: Actor, team_id: int, name: str, rule: HaulRule) -> int:
    """在别的事务里顺手存一套，比如登记店铺时勾了“存成模板”。"""
    row = conn.execute(
        "insert into haul_rules (team_id, name, body) values (%s, %s, %s) returning id",
        (team_id, name, Jsonb(dump(rule))),
    ).fetchone()
    assert row is not None
    oplog.record(
        conn,
        actor,
        team_id=team_id,
        action="rules.haul",
        target=("haul_rule", row["id"]),
        summary=f"新写一套搬砖规则“{name}”",
        after=dump(rule),
    )
    return int(row["id"])


def save(actor: Actor, rule_id: int, name: str, rule: HaulRule, version: int) -> None:
    """version 是页面打开时看到的版本。别人先改过就不让存，免得把别人改的盖掉。"""
    team_id = service.team_of(actor, rule_id)
    require(actor, "rules.haul", team_id)
    rules.check(rule, _channels(rule))
    try:
        with db.tx(db.team(team_id)) as conn:
            old = conn.execute(
                "select name, body, version from haul_rules where id = %s for update", (rule_id,)
            ).fetchone()
            assert old is not None
            if old["version"] != version:
                raise Conflict("changed", "这套规则刚被别人改过，刷新看看再改")
            before = HaulRule.model_validate(old["body"])
            said = rules.changes(before, rule)
            if old["name"] != name:
                said.insert(0, f"改名为“{name}”")
            if not said:
                return
            conn.execute(
                "update haul_rules set name = %s, body = %s, version = version + 1,"
                " updated_at = now() where id = %s",
                (name, Jsonb(dump(rule)), rule_id),
            )
            oplog.record(
                conn,
                actor,
                team_id=team_id,
                action="rules.haul",
                target=("haul_rule", rule_id),
                summary="；".join(said),
                before=old["body"],
                after=dump(rule),
            )
    except UniqueViolation as e:
        raise Conflict("name_taken", f"已经有一套叫“{name}”", field="name") from e


def remove(actor: Actor, rule_id: int) -> None:
    """删掉没有店在用的一套。有店在用就不让删：删了那些店就没有定价了。"""
    team_id = service.team_of(actor, rule_id)
    require(actor, "rules.haul", team_id)
    with db.tx(db.team(team_id)) as conn:
        # 锁住这一套。正要选用它的店会等在外键上，然后发现它没了
        old = conn.execute(
            "select name, body from haul_rules where id = %s for update", (rule_id,)
        ).fetchone()
        if old is None:
            return
        if service.users(conn, rule_id):
            raise Conflict("in_use", "还有店在用这一套，先给它们换一套再删")
        conn.execute("delete from haul_rules where id = %s", (rule_id,))
        oplog.record(
            conn,
            actor,
            team_id=team_id,
            action="rules.haul",
            target=("haul_rule", rule_id),
            summary=f"删掉搬砖规则“{old['name']}”",
            before=old["body"],
        )
