"""按关键词搜怎么写进库。一包就是一次搜索，编号是 catalog.searches 的那一行。

只有写进库这一半。搜索页怎么打开、怎么读没做，所以没有 page.py，采集进程领不到这一种。
"""

from typing import Any

from psycopg.types.json import Jsonb

from sim.pipeline.base import Conn, Pack, Shout, run

VERSION = 1


def write(pack: Pack, items: list[dict[str, Any]], ver: int) -> list[Shout]:
    given = {"rows": Jsonb(items), "site": pack.site, "team": pack.team_id}
    run(pack, "search_products", given)  # 不像商品编号的，这一句自己跳过
    found = run(pack, "search_found", given)
    not_got(pack, items)
    new = [r["product_id"] for r in found if not r["again"]]
    if new and (purpose := pack.args.get("detail")):
        _pack_details(pack, new, purpose)
    return []


def _pack_details(pack: Pack, products: list[int], purpose: str) -> None:
    """搜到以后接着采详情。一批里几个词会搜到同一个，装过包的前面已经去掉了。

    要在记进度之前装，不然这一批会先算做完。
    """
    rows = pack.conn.execute(
        "select code from catalog.products where id = any(%s) order by id", (products,)
    ).fetchall()
    given = {"team": pack.team_id, "batch": pack.batch_id, "scope": pack.scope, "after": None}
    codes = [r["code"] for r in rows]
    run(pack, "pack", {**given, "purpose": purpose, "args": "{}", "codes": codes})


def not_got(pack: Pack, rows: list[dict[str, Any]]) -> None:
    """搜完了、没搜成，都记到那一次搜索上。没有回音、整份解不开的没有时间，由那一句记成现在。"""
    run(pack, "search_done", {"rows": Jsonb(rows), "team": pack.team_id})


def fresh(conn: Conn, given: dict[str, Any]) -> dict[str, Any]:
    """搜索没有“刚搜过就直接用”，都重新搜。"""
    return {}
