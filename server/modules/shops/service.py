"""读店铺。"""

from typing import Any

from server.core import runs, secrets
from server.core.actor import Actor
from server.core.db import Conn, all_teams, tx
from server.core.errors import NotFound
from server.core.permissions import read_scope
from server.modules.shops import rules
from server.platforms.walmart.client import Access

_NOT_FOUND = "没找到这家店"

_SELECT = """
select s.id, s.team_id, t.name as team_name, s.platform, s.name, s.seller_name, s.status,
       s.link_state, s.link_note, s.link_checked_at, s.partner_id, s.ship_node, s.modes,
       s.categories, s.enabled_at, s.created_at,
       k.client_id,
       p.id as proxy_id, p.kind as proxy_kind, p.host as proxy_host, p.port as proxy_port,
       p.username as proxy_username,
       r.rule_id, r.own as rule_own, h.name as rule_name
  from shops s
  join teams t on t.id = s.team_id
  left join shop_keys k on k.shop_id = s.id
  left join proxies p on p.id = s.proxy_id
  left join shop_rules r on r.shop_id = s.id
  left join haul_rules h on h.id = r.rule_id
"""


def team_of(actor: Actor, shop_id: int) -> int:
    """这家店属于哪个团队。看不到的店和不存在的店一样，都是“没找到”。"""
    with tx(read_scope(actor)) as conn:
        row = conn.execute("select team_id from shops where id = %s", (shop_id,)).fetchone()
    if row is None:
        raise NotFound(_NOT_FOUND)
    return int(row["team_id"])


def lock(conn: Conn, shop_id: int) -> dict[str, Any]:
    """改店铺之前先锁住这一行，两个人同时点也一个一个来。"""
    row = conn.execute("select * from shops where id = %s for update", (shop_id,)).fetchone()
    if row is None:
        raise NotFound(_NOT_FOUND)
    return row


def listing(actor: Actor, team_id: int | None = None) -> list[dict[str, Any]]:
    with tx(read_scope(actor, team_id)) as conn:
        rows = conn.execute(
            _SELECT + " where s.status <> 'closed' order by s.created_at desc, s.id desc"
        ).fetchall()
        return _dress(conn, rows)


def detail(actor: Actor, shop_id: int) -> dict[str, Any]:
    with tx(read_scope(actor)) as conn:
        rows = conn.execute(_SELECT + " where s.id = %s", (shop_id,)).fetchall()
        if not rows:
            raise NotFound(_NOT_FOUND)
        shop = _dress(conn, rows)[0]
        shop["nodes"] = conn.execute(
            "select code, name, kind, active from ship_nodes where shop_id = %s order by name",
            (shop_id,),
        ).fetchall()
        shop["history"] = conn.execute(
            "select created_at as at, actor_name as who, summary as what from operations"
            " where target_type = 'shop' and target_id = %s order by id desc limit 50",
            (shop_id,),
        ).fetchall()
        return shop


def _dress(conn: Conn, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """配上进度和共用代理的店数。凭证只露头尾。"""
    ids = [r["id"] for r in rows]
    progress = runs.latest(conn, ids)
    shared = {
        r["proxy_id"]: r["n"]
        for r in conn.execute(
            "select proxy_id, count(*) as n from shops"
            " where proxy_id = any(%s) and status in ('active', 'paused') group by proxy_id",
            ([r["proxy_id"] for r in rows if r["proxy_id"]],),
        )
    }
    out = []
    for r in rows:
        shop = {k: v for k, v in r.items() if not k.startswith("proxy_") and k != "client_id"}
        shop["client_id_hint"] = secrets.tail(r["client_id"]) if r["client_id"] else None
        shop["proxy"] = (
            {
                "id": r["proxy_id"],
                "kind": r["proxy_kind"],
                "host": r["proxy_host"],
                "port": r["proxy_port"],
                "username": r["proxy_username"],
                "shops": shared.get(r["proxy_id"], 0),
            }
            if r["proxy_id"]
            else None
        )
        shop["runs"] = progress.get(r["id"], {})
        shop["channels"] = rules.channels(r["modes"])
        out.append(shop)
    return out


def proxies(actor: Actor, team_id: int | None = None) -> list[dict[str, Any]]:
    with tx(read_scope(actor, team_id)) as conn:
        return conn.execute(
            "select p.id, p.team_id, p.kind, p.host, p.port, p.username,"
            " (select count(*) from shops s where s.proxy_id = p.id"
            "   and s.status in ('active', 'paused')) as shops"
            " from proxies p order by p.id"
        ).fetchall()


def access(conn: Conn, shop_id: int) -> Access | None:
    """连这家店要的凭证和代理。没存凭证就是 None。"""
    row = conn.execute(
        "select k.client_id, k.secret_sealed, p.kind, p.host, p.port, p.username,"
        " p.password_sealed from shops s join shop_keys k on k.shop_id = s.id"
        " left join proxies p on p.id = s.proxy_id where s.id = %s",
        (shop_id,),
    ).fetchone()
    if row is None:
        return None
    return Access(
        row["client_id"], secrets.unseal(row["secret_sealed"]), _url(row) if row["kind"] else None
    )


def proxy_url_of(conn: Conn, proxy_id: int) -> str:
    row = conn.execute("select * from proxies where id = %s", (proxy_id,)).fetchone()
    if row is None:
        raise NotFound("没找到这个代理")
    return _url(row)


def _url(row: dict[str, Any]) -> str:
    password = secrets.unseal(row["password_sealed"]) if row["password_sealed"] else None
    return rules.proxy_url(row["kind"], row["host"], row["port"], row["username"], password)


def active() -> list[tuple[int, int]]:
    """所有启用着的店：[(团队, 店铺)]。只给时间表用。"""
    with tx(all_teams()) as conn:
        rows = conn.execute(
            "select team_id, id from shops where status = 'active' order by id"
        ).fetchall()
    return [(r["team_id"], r["id"]) for r in rows]


def rule_parts(
    conn: Conn, shop_id: int
) -> tuple[int | None, dict[str, Any] | None, dict[str, Any]]:
    """这家店用哪一套、那一套的内容，和它单独改的几项。"""
    row = conn.execute(
        "select r.rule_id, h.body, r.own from shop_rules r"
        " left join haul_rules h on h.id = r.rule_id where r.shop_id = %s",
        (shop_id,),
    ).fetchone()
    return (row["rule_id"], row["body"], row["own"]) if row else (None, None, {})


def machine_only(conn: Conn) -> list[int]:
    """关掉了“机审拿不准的由用户看”的店。它们的订单只过机审，不进待审订单。"""
    rows = conn.execute(
        "select r.shop_id from shop_rules r left join haul_rules h on h.id = r.rule_id"
        " where coalesce(r.own->'review', h.body->'review') = 'false'::jsonb"
    )
    return [r["shop_id"] for r in rows]
