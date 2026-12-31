"""排活：把一批 ASIN 装成包。

ask 是网页账号就能调的：开一张批次单，名单存好，排一个后台任务，马上返回。
fill 是后台做的：一次一千个，按商品编号排好，刚采过的直接用，其余装包，断了从 filled_rows 接着。
分成两步，是因为网页账号写不了 batch_log（“刚采过、直接用”的要记在那里），
十万个也不可能在一次点击里排完。
审单的一张只有几个，后台拉到订单时自己当场排完，不绕一圈。
"""

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from psycopg.types.json import Jsonb

from sim.pipeline.base import SQL, Conn, part_of
from sim.wiring.core import events, queue

CHUNK = 1000


class Asked(NamedTuple):
    batch: int
    twice: int  # 名单里有几行是重的，去掉了。当场告诉人，不然他数出来的和这一批的总数对不上


def ask(
    conn: Conn,
    *,
    team_id: int,
    purpose: str,
    codes: list[str],
    lists: Path,
    scope: str = "10001",
    site: str = "US",
    after: datetime | None = None,
    library: bool = False,
    now: bool = False,
) -> Asked:
    """要什么：这些商品、这个邮编、为了什么用、多新算新（after 以后采的）。

    返回批次号，和名单里重了几行。
    conn 已经写明是哪个团队。now 要用后台账号。
    """
    name = lists / f"{uuid.uuid4()}.txt"
    # 整份先去重，再存。装包只在一千行里面去重：同一个编号隔了一千行再出现，会采两遍、数两个
    every = dict.fromkeys(codes)
    name.write_text("\n".join(every))
    options = Jsonb({"library": library, "after": after and after.isoformat()})
    # list_rows：去重以后一共几行。排到一半被停下，接着采的时候靠它知道还没排完
    row = conn.execute(
        "insert into collect.batches"
        " (team_id, kind, purpose, lane, site, scope, source_file, list_rows, options)"
        " select %s, u.kind, u.purpose, u.lane, %s, %s, %s, %s, %s from collect.purposes u"
        " where u.purpose = %s returning id",
        (team_id, site, scope, str(name), len(every), options, purpose),
    ).fetchone()
    if row is None:
        raise ValueError(f"没有登记过这个用途：{purpose}")
    batch: int = row["id"]
    if now:
        while not fill(conn, team_id, batch):
            pass
    else:
        queue.put(conn, [("collect.fill", "normal", {"team_id": team_id, "batch_id": batch})])
    return Asked(batch, len(codes) - len(every))


class Taken(Exception):
    """这一段别人已经排过了。整个事务退回，从头读一遍排到第几行再来。"""


def fill(conn: Conn, team_id: int, batch_id: int) -> bool:
    """排一千个，一个事务。全排完了返回 True。

    次序照 apply.sql 开头写的：补商品编号、reuse、pack、reused、listed，排完了再 filled。
    pack 一上来就锁住这一批，写入者收同一批的结果时要等它，所以慢的都放在它前面。
    停着的照排，装好的包跟着停。
    """
    b = conn.execute(
        "select b.*, s.code_like from collect.batches b join catalog.sites s using (site)"
        " where team_id = %s and id = %s",
        (team_id, batch_id),
    ).fetchone()
    if b is None or b["filled_at"] or b["state"] in ("cancelled", "done"):
        return True
    every = Path(b["source_file"]).read_text().split()
    part = every[b["filled_rows"] : b["filled_rows"] + CHUNK]
    if part and not _pack(conn, b, part):
        return True  # 刚撤掉
    if b["filled_rows"] + len(part) < b["list_rows"]:
        return False
    done = conn.execute(SQL["filled"], {"team": team_id, "batch": batch_id}).fetchone()
    if done and done["state"] == "done":
        # 全都刚采过，或者采得比排得快：写入者不会再来收这一批，这里替它喊
        events.emit(conn, "collect.batch_done", team_id=team_id, ids=[batch_id])
    return True


def _pack(conn: Conn, b: dict[str, Any], part: list[str]) -> bool:
    good = [c for c in part if re.fullmatch(b["code_like"], c)]
    known = set(good)
    bad = [c for c in part if c not in known]
    conn.execute(
        "insert into catalog.products (site, code) select %s, c from unnest(%s::text[]) c"
        " order by c on conflict (site, code) do nothing",
        (b["site"], good),
    )
    rows = conn.execute(
        "select id, code from catalog.pub_products where site = %s and code = any(%s) order by id",
        (b["site"], good),
    ).fetchall()
    if b["options"].get("library"):
        _add(conn, b["team_id"], [r["id"] for r in rows])
    codes = [r["code"] for r in rows]
    of = {"team": b["team_id"], "batch": b["id"]}
    given = {
        **of,
        "purpose": b["purpose"],
        "site": b["site"],
        "scope": b["scope"],
        "after": b["options"].get("after"),
    }
    # 刚采过、够不够用，各种东西自带一份判断
    fresh = part_of(b["kind"], "write").fresh(conn, {**given, "codes": codes})
    rest = [c for c in codes if c not in fresh]
    if conn.execute(SQL["pack"], {**given, "codes": rest, "args": "{}"}).fetchone() is None:
        return False
    seen = {"codes": list(fresh), "seen": list(fresh.values())}
    conn.execute(SQL["reused"], {**of, "scope": b["scope"], **seen})
    at = {**of, "start": b["filled_rows"], "n": len(part), "bad": bad}
    if conn.execute(SQL["listed"], at).fetchone() is None:
        raise Taken
    return True


def _add(conn: Conn, team_id: int, ids: list[int]) -> None:
    """加进商品库。这一刻不抄价格：正好有人在改价时会抄到旧的。给自己排个任务，提交以后再抄。"""
    conn.execute(
        "insert into library.team_products (team_id, product_id)"
        " select %s, unnest(%s::bigint[]) on conflict do nothing",
        (team_id, ids),
    )
    queue.put(conn, [("library.words", "normal", {"ids": p}) for p in queue.parts(ids)])
    events.emit(conn, "library.products_added", team_id=team_id, ids=ids)


def resume(conn: Conn, team_id: int, batch_id: int) -> str:
    """接着采一批停着的。名单还没排完的，在同一个事务里再排一个任务，从停下的那一行往下。"""
    of = {"team": team_id, "batch": batch_id}
    row = conn.execute(SQL["go_on"], of).fetchone()
    if row is None:
        return "没有停着"
    if row["state"] == "done":
        events.emit(conn, "collect.batch_done", team_id=team_id, ids=[batch_id])
    if row["state"] == "filling":
        queue.put(conn, [("collect.fill", "normal", {"team_id": team_id, "batch_id": batch_id})])
    return str(row["state"])
