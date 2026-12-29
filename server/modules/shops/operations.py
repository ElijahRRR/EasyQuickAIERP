"""改店铺的动作。一个动作一个函数，页面点的、定时做的都走这里。"""

from datetime import UTC, datetime
from typing import Any, Literal

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from server.core import db, oplog, secrets
from server.core.actor import Actor
from server.core.db import Conn
from server.core.errors import Conflict, NotFound, UserError
from server.core.permissions import require
from server.core.schema import Model
from server.modules.listings import operations as listings
from server.modules.orders import operations as orders
from server.modules.rules import operations as rule_ops
from server.modules.rules import rules as haul
from server.modules.rules import service as rule_service
from server.modules.rules.rules import HaulRule
from server.modules.shops import link, rules, service
from server.platforms.walmart.client import Access


class ProxyForm(Model):
    """选一个存过的（只填 id），或者填一个新的。新的要填齐类型、地址、端口。"""

    id: int | None = None
    kind: Literal["http", "socks5"] | None = None
    host: str | None = Field(default=None, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = None
    password: str | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def whole(self) -> "ProxyForm":
        # 只填一半不能当成没填：那会拿真凭证直连出去
        if self.id is None and not (self.kind and self.host and self.port):
            raise ValueError("代理要填齐类型、地址和端口")
        if bool(self.username) != bool(self.password):
            raise ValueError("代理的账号和密码要么都填，要么都不填")
        return self


class LinkForm(Model):
    """凭证空着就是沿用存过的。proxy 是 null 就是直连。"""

    client_id: str | None = None
    client_secret: str | None = Field(default=None, repr=False)
    proxy: ProxyForm | None = None

    @model_validator(mode="after")
    def both(self) -> "LinkForm":
        if bool(self.client_id) != bool(self.client_secret):
            raise ValueError("Client ID 和 Client Secret 要一起填")
        return self


class BasicForm(Model):
    name: str = Field(min_length=1, max_length=60)
    seller_name: str = Field(min_length=1, max_length=120)
    ship_node: str | None = None


class PlanForm(Model):
    """经营规则，可以整个不填。"""

    modes: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    #: 用哪套现成的
    rule_id: int | None = None
    #: 单独改了哪几项；没用现成的，就全写在这里
    own: dict[str, Any] = Field(default_factory=dict)
    #: 填了就顺手存成一套，给别的店用
    save_as: str | None = Field(default=None, max_length=60)


def create(actor: Actor, team_id: int, basic: BasicForm, form: LinkForm) -> int:
    """存草稿。凭证可以先不填。"""
    require(actor, "shops.create", team_id)
    with _unique_name(basic.name), db.tx(db.team(team_id)) as conn:
        row = conn.execute(
            "insert into shops (team_id, name, seller_name) values (%s, %s, %s) returning id",
            (team_id, basic.name, basic.seller_name),
        ).fetchone()
        assert row is not None
        shop_id = int(row["id"])
        _save_link(conn, team_id, shop_id, form)
        _log(conn, actor, team_id, shop_id, "shops.create", "开始登记店铺")
        return shop_id


def edit(actor: Actor, shop_id: int, basic: BasicForm, form: LinkForm | None) -> None:
    """改店名、卖家名称、仓库。草稿还能直接改凭证和代理，已启用的要走 change_link。"""
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.create", team_id)
    with _unique_name(basic.name), db.tx(db.team(team_id)) as conn:
        shop = service.lock(conn, shop_id)
        if (
            basic.ship_node
            and not conn.execute(
                "select 1 from ship_nodes where shop_id = %s and code = %s and active",
                (shop_id, basic.ship_node),
            ).fetchone()
        ):
            raise UserError("bad_node", "这家店没有这个仓库", field="shipNode")
        said = [
            f"{label}从“{shop[col] or '没选'}”改成“{new}”"
            for col, label, new in (
                ("name", "店铺名", basic.name),
                ("seller_name", "卖家名称", basic.seller_name),
                ("ship_node", "仓库", basic.ship_node or shop["ship_node"]),
            )
            if shop[col] != new
        ]
        conn.execute(
            "update shops set name = %s, seller_name = %s, ship_node = coalesce(%s, ship_node),"
            " updated_at = now() where id = %s",
            (basic.name, basic.seller_name, basic.ship_node, shop_id),
        )
        if form is not None:
            if shop["status"] != "draft":
                raise Conflict("not_draft", "已经启用的店，用“换凭证或代理”来改")
            _save_link(conn, team_id, shop_id, form)
        if said and shop["status"] != "draft":
            _log(conn, actor, team_id, shop_id, "shops.edit", "；".join(said))


def test_link(actor: Actor, shop_id: int) -> link.LinkResult:
    """用存着的凭证和代理连一次，记下结果。"""
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.link", team_id)
    with db.tx(db.team(team_id)) as conn:
        access = service.access(conn, shop_id)
    if access is None:
        raise UserError("no_key", "先填 Client ID 和 Client Secret", field="clientId")
    result = link.probe(access)  # 要等网络，不能放在事务里
    with db.tx(db.team(team_id)) as conn:
        shop = service.lock(conn, shop_id)
        if service.access(conn, shop_id) != access:
            raise Conflict("changed", "测试的时候凭证或代理被改了，再测一次")
        if result.ok:
            _same_shop(shop, result)
        _save_result(conn, team_id, shop_id, result)
    return result


def change_link(actor: Actor, shop_id: int, form: LinkForm) -> link.LinkResult:
    """换凭证或代理：先测新的，通过才换。没通过之前一直用旧的。"""
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.link", team_id)
    with db.tx(db.team(team_id)) as conn:
        access = _preview(conn, shop_id, form)
    result = link.probe(access)
    if not result.ok:
        return result
    with db.tx(db.team(team_id)) as conn:
        shop = service.lock(conn, shop_id)
        _same_shop(shop, result)
        old = _via(conn, shop["proxy_id"])
        _save_link(conn, team_id, shop_id, form)
        _save_result(conn, team_id, shop_id, result)
        new = _via(conn, service.lock(conn, shop_id)["proxy_id"])
        said = ["换了一份新的凭证"] if form.client_id else []
        said += [f"从{old}换成{new}"] if old != new else []
        if said:
            _log(conn, actor, team_id, shop_id, "shops.link", f"{'，'.join(said)}，连接测试通过")
    return result


def set_plan(actor: Actor, shop_id: int, form: PlanForm) -> None:
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.plan", team_id)
    rules.check_operate(form.modes, form.categories)
    try:
        with db.tx(db.team(team_id)) as conn:
            shop = service.lock(conn, shop_id)
            old_id, old_body, old_own = service.rule_parts(conn, shop_id)
            name, template = rule_service.get(conn, form.rule_id) if form.rule_id else ("", None)
            channels = rules.channels(form.modes)
            own, rule_id = _own(template, form.own), form.rule_id
            if channels:
                rule = haul.merge(template, own)
                haul.check(rule, channels)  # type: ignore[arg-type]  # 只会是 FBA、FBM
                if form.save_as:
                    rule_id = rule_ops.insert(conn, actor, team_id, form.save_as, rule)
                    own = {}
            conn.execute(
                "update shops set modes = %s, categories = %s, updated_at = now() where id = %s",
                (form.modes, form.categories, shop_id),
            )
            conn.execute(
                "insert into shop_rules (shop_id, team_id, rule_id, own) values (%s, %s, %s, %s)"
                " on conflict (shop_id) do update set rule_id = excluded.rule_id,"
                " own = excluded.own, updated_at = now()",
                (shop_id, team_id, rule_id, Jsonb(own)),
            )
            said = _plan_changes(shop, form)
            if channels:
                before = haul.merge(old_body, old_own)
                if form.rule_id and form.rule_id != old_id:
                    # 换了一套：说换成哪一套，再说另外单独改了什么
                    said.append(f"搬砖规则用“{name}”")
                    before = haul.merge(template, {})
                said += haul.changes(before, rule)
                if form.save_as:
                    said.append(f"把这一套存成“{form.save_as}”")
            if said:
                _log(conn, actor, team_id, shop_id, "shops.plan", "；".join(said))
    except UniqueViolation as e:
        raise Conflict("name_taken", f"已经有一套叫“{form.save_as}”", field="saveAs") from e


def enable(actor: Actor, shop_id: int, request_id: str) -> dict[str, Any]:
    """启用：店铺改成已启用，写操作记录，排拉订单和拉在线商品。三样要么都有，要么都没有。"""
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.enable", team_id)
    with db.tx(db.team(team_id)) as conn:
        shop = service.lock(conn, shop_id)
    if shop["status"] == "draft" and not rules.is_fresh(
        shop["link_state"], shop["link_checked_at"], datetime.now(UTC)
    ):
        result = test_link(actor, shop_id)
        if not result.ok:
            raise UserError(f"link_{result.state}", f"连接测试没通过：{result.note}")
    try:
        with db.tx(db.team(team_id)) as conn:
            once = oplog.Once(conn, actor, "shops.enable", request_id, team_id)
            if once.repeated:
                return dict(once.result)
            shop = service.lock(conn, shop_id)
            if shop["status"] != "draft":
                raise Conflict("not_draft", "这家店已经启用过了")
            if shop["link_state"] != "ok":
                raise UserError("untested", "先测试连接")
            if not shop["ship_node"]:
                raise UserError("no_node", "先选一个仓库", field="shipNode")
            conn.execute(
                "update shops set status = 'active', enabled_at = now(), updated_at = now()"
                " where id = %s",
                (shop_id,),
            )
            _log(
                conn, actor, team_id, shop_id, "shops.enable", "启用店铺，连接测试通过", request_id
            )
            return once.finish(_start_pulls(conn, actor, team_id, shop_id))
    except UniqueViolation as e:
        # 不说是谁登记的：可能在别的团队
        raise Conflict("already_there", "这家沃尔玛店已经登记过了，不能再登记一次") from e


def pull_now(actor: Actor, shop_id: int) -> dict[str, Any]:
    """现在就拉一次。已经在拉就接着看那一次的进度。"""
    team_id = service.team_of(actor, shop_id)
    require(actor, "shops.pull", team_id)
    with db.tx(db.team(team_id)) as conn:
        if service.lock(conn, shop_id)["status"] != "active":
            raise Conflict("not_active", "店铺没有启用，不能拉")
        return _start_pulls(conn, actor, team_id, shop_id)


def pause(actor: Actor, shop_id: int) -> None:
    _switch(actor, shop_id, "active", "paused", "shops.pause", "停用店铺")


def resume(actor: Actor, shop_id: int) -> None:
    """恢复以后马上补拉一次。"""
    team_id = _switch(actor, shop_id, "paused", "active", "shops.resume", "重新启用店铺")
    with db.tx(db.team(team_id)) as conn:
        service.lock(conn, shop_id)
        _start_pulls(conn, actor, team_id, shop_id)


def _switch(actor: Actor, shop_id: int, old: str, new: str, action: str, summary: str) -> int:
    team_id = service.team_of(actor, shop_id)
    require(actor, action, team_id)
    with db.tx(db.team(team_id)) as conn:
        shop = service.lock(conn, shop_id)
        if shop["status"] == new:
            return team_id
        if shop["status"] != old:
            raise Conflict("wrong_state", f"现在不能{summary}")
        conn.execute(
            "update shops set status = %s, updated_at = now() where id = %s", (new, shop_id)
        )
        _log(conn, actor, team_id, shop_id, action, summary)
    return team_id


def _start_pulls(conn: Conn, actor: Actor, team_id: int, shop_id: int) -> dict[str, Any]:
    return {
        "orders": orders.start_pull(conn, actor, team_id, shop_id),
        "listings": listings.start_pull(conn, actor, team_id, shop_id, lane="urgent"),
    }


def _save_link(conn: Conn, team_id: int, shop_id: int, form: LinkForm) -> None:
    """存凭证和代理。和原来不一样，上次的测试就作废。"""
    before = service.access(conn, shop_id)
    if form.client_id and form.client_secret:
        conn.execute(
            "insert into shop_keys (shop_id, team_id, client_id, secret_sealed)"
            " values (%s, %s, %s, %s) on conflict (shop_id) do update set"
            " client_id = excluded.client_id, secret_sealed = excluded.secret_sealed,"
            " updated_at = now()",
            (shop_id, team_id, form.client_id, secrets.seal(form.client_secret)),
        )
    proxy_id = _save_proxy(conn, team_id, form.proxy) if form.proxy else None
    conn.execute("update shops set proxy_id = %s where id = %s", (proxy_id, shop_id))
    if service.access(conn, shop_id) != before:
        conn.execute(
            "update shops set link_state = 'untested', link_note = null, link_checked_at = null"
            " where id = %s",
            (shop_id,),
        )


def _save_proxy(conn: Conn, team_id: int, form: ProxyForm) -> int:
    if form.id is not None:
        if not conn.execute("select 1 from proxies where id = %s", (form.id,)).fetchone():
            raise NotFound("没找到这个代理")
        return form.id
    row = conn.execute(
        "insert into proxies (team_id, kind, host, port, username, password_sealed)"
        " values (%s, %s, %s, %s, %s, %s)"
        " on conflict (team_id, kind, host, port, username) do update set"
        " password_sealed = excluded.password_sealed returning id",
        (
            team_id,
            form.kind,
            form.host,
            form.port,
            form.username or None,
            secrets.seal(form.password) if form.password else None,
        ),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def _via(conn: Conn, proxy_id: int | None) -> str:
    """怎么连，写进操作记录。账号密码不写。"""
    if proxy_id is None:
        return "直连"
    p = conn.execute("select kind, host, port from proxies where id = %s", (proxy_id,)).fetchone()
    assert p is not None
    return f"代理 {p['host']}:{p['port']}"


def _preview(conn: Conn, shop_id: int, form: LinkForm) -> Access:
    """还没存的凭证和代理，拼成能连的样子。"""
    kept = service.access(conn, shop_id)
    client_id = form.client_id or (kept.client_id if kept else None)
    secret = form.client_secret or (kept.client_secret if kept else None)
    if not client_id or not secret:
        raise UserError("no_key", "先填 Client ID 和 Client Secret", field="clientId")
    proxy = None
    if form.proxy and form.proxy.id is not None:
        proxy = service.proxy_url_of(conn, form.proxy.id)
    elif form.proxy:
        p = form.proxy
        assert p.kind
        assert p.host
        assert p.port
        proxy = rules.proxy_url(p.kind, p.host, p.port, p.username, p.password)
    return Access(client_id, secret, proxy)


def _same_shop(shop: dict[str, Any], result: link.LinkResult) -> None:
    if shop["status"] != "draft" and shop["partner_id"] != result.partner_id:
        raise Conflict("other_shop", "这是另一家店的凭证，Partner ID 对不上，没有换")


def _save_result(conn: Conn, team_id: int, shop_id: int, result: link.LinkResult) -> None:
    link.record(conn, shop_id, result.state, result.note)
    if not result.ok:
        return
    with conn.cursor() as cur:
        cur.execute("update ship_nodes set active = false where shop_id = %s", (shop_id,))
        cur.executemany(
            "insert into ship_nodes (shop_id, code, team_id, name, kind, active)"
            " values (%s, %s, %s, %s, %s, %s) on conflict (shop_id, code) do update set"
            " name = excluded.name, kind = excluded.kind, active = excluded.active,"
            " seen_at = now()",
            [(shop_id, n.code, team_id, n.name, n.kind, n.active) for n in result.nodes],
        )
    usable = [n.code for n in result.nodes if n.active]
    # 只有一个仓库就不用人选；原来选的已经没了，就要重新选
    conn.execute(
        "update shops set partner_id = %s, ship_node = case when ship_node = any(%s)"
        " then ship_node when %s = 1 then %s when status = 'draft' then null"
        " else ship_node end where id = %s",
        (result.partner_id, usable, len(usable), usable[0] if usable else None, shop_id),
    )


def _own(template: dict[str, Any] | None, own: dict[str, Any]) -> dict[str, Any]:
    """只留真的和那一套不一样的几项。那一套以后改了，没单独改过的几项会跟着变。"""
    if unknown := own.keys() - haul.FIELDS.keys():
        raise UserError("bad_rule", f"没有“{sorted(unknown)[0]}”这一项")
    clean = rule_ops.dump(HaulRule.model_validate({**(template or {}), **own}))
    return {k: clean[k] for k in own if template is None or clean[k] != template.get(k)}


def _plan_changes(shop: dict[str, Any], form: PlanForm) -> list[str]:
    out = []
    if sorted(shop["modes"]) != sorted(form.modes):
        names = "、".join(rules.MODES[m] for m in form.modes) or "都不做"
        out.append(f"运营模式改成{names}")
    if shop["categories"] != form.categories:
        out.append(f"大类目改成{'、'.join(form.categories) or '不限'}")
    return out


def _log(
    conn: Conn,
    actor: Actor,
    team_id: int,
    shop_id: int,
    action: str,
    summary: str,
    request_id: str | None = None,
) -> None:
    oplog.record(
        conn,
        actor,
        team_id=team_id,
        action=action,
        target=("shop", shop_id),
        summary=summary,
        request_id=request_id,
    )


class _unique_name:
    """店名重复时，把数据库的报错变成一句人话。"""

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind: object, e: BaseException | None, tb: object) -> None:
        if isinstance(e, UniqueViolation) and e.diag.constraint_name == "shops_name":
            raise Conflict("name_taken", f"已经有一家店叫“{self.name}”", field="name") from e
