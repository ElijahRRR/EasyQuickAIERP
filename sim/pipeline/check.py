"""最后的核对：数对不对得上，库里的现状是不是假亚马逊最后给出去的值。

核对用管理员账号读，绕开隔离，看的是全部。
"""

import json
import zlib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sim.pipeline.amazon import DEADLY, POISON, expect
from sim.pipeline.base import Conn

HOME = "10001"


@dataclass
class Found:
    what: str
    good: bool
    say: str


def _n(conn: Conn, text: str, *args: object) -> int:
    row = conn.execute(text, args).fetchone()  # 查询是写死的
    assert row
    return int(next(iter(row.values())))


def counts(conn: Conn) -> list[Found]:
    """每一批加得起来；每个编号恰好一个结果；没有落下的。"""
    b = conn.execute(
        "select count(*) as n, count(*) filter (where state <> 'done') as open,"
        " count(*) filter"
        " (where n_reused + n_ok + n_partial + n_gone + n_failed <> n_total) as odd,"
        " coalesce(sum(n_total), 0)::int as total, coalesce(sum(n_reused), 0)::int as reused,"
        " coalesce(sum(n_ok), 0)::int as ok, coalesce(sum(n_partial), 0)::int as partial,"
        " coalesce(sum(n_gone), 0)::int as gone, coalesce(sum(n_failed), 0)::int as failed"
        " from collect.batches where state <> 'cancelled'"
    ).fetchone()
    assert b
    out = [
        Found(
            "每一批五种结果加起来等于总数，而且都做完了",
            b["odd"] == b["open"] == 0 and b["n"] > 0,
            f"{b['n']} 批，共 {b['total']} 个：直接用 {b['reused']}，采到 {b['ok']}，"
            f"缺资料 {b['partial']}，没有了 {b['gone']}，没采到 {b['failed']}；"
            f"没做完 {b['open']} 批，加不起来 {b['odd']} 批",
        )
    ]
    log = conn.execute(
        "select b.id, b.n_total, b.source_file, array_agg(l.key) as keys"
        " from collect.batches b join collect.purposes u using (purpose)"
        " left join collect.batch_log l on l.batch_id = b.id"
        " where u.log_all and b.state <> 'cancelled' group by b.id"
    ).fetchall()
    twice = sum(len(r["keys"]) - len(set(r["keys"])) for r in log)
    short = sum(len(set(r["keys"])) != r["n_total"] for r in log)
    lost = extra = 0
    for r in log:
        with open(r["source_file"]) as f:
            asked = set(f.read().split())
        lost += len(asked - set(r["keys"]))
        extra += len(set(r["keys"]) - asked)
    out.append(
        Found(
            "名单上每个编号，batch_log 里恰好一条",
            twice == short == lost == extra == 0,
            f"查了 {len(log)} 批：重复 {twice}，落下 {lost}，多出来 {extra}",
        )
    )
    left = _n(
        conn, "select count(*) from collect.packages where state not in ('done', 'cancelled')"
    )
    new = _n(conn, "select count(*) from collect.inbox where state = 'new'")
    bad = _n(conn, "select count(*) from collect.inbox where state = 'bad'")
    lost = _n(conn, "select count(*) from collect.batch_log where reason = 'lost'")
    say = f"没做完的包 {left}，收件箱没写的 {new}，标坏的 {bad}，几次都没有回音的 {lost} 个"
    out.append(Found("没有剩下的包，收件箱写空了", left == new == 0, say))
    return out


def handed_in(conn: Conn) -> dict[tuple[str, str, int | None], list[dict[str, Any]]]:
    """收件箱里的原件全解开：哪个编号、哪个邮编、给谁的，交上来过哪几次。"""
    out: dict[tuple[str, str, int | None], list[dict[str, Any]]] = defaultdict(list)
    rows = conn.execute(
        "select i.body, p.scope, p.team_id, round(extract(epoch from i.fast_by))::float8 as fast,"
        " extract(epoch from i.got_at)::float8 as got_at,"
        " extract(epoch from b.created_at)::float8 as since from collect.inbox i"
        " join collect.packages p on p.id = i.package_id"
        " join collect.batches b on b.id = p.batch_id"
        " where i.kind = 'product' and i.state <> 'new' and i.format = 'json.zlib'"
    )
    for r in rows:
        try:
            items = json.loads(zlib.decompress(r["body"]))
        except zlib.error:
            continue
        team = None if r["scope"] == HOME else r["team_id"]
        for i in items:
            i["at"] = min(max(i["at"] - r["fast"], r["since"]), r["got_at"])
            if not i["key"].startswith(POISON):
                out[i["key"], r["scope"], team].append(i)
    return out


NAMES = ("price_cents", "ship_cents", "prime_free", "stock", "stock_state", "days")


def values(conn: Conn, book: list[list[Any]]) -> list[Found]:
    """库里的现状，等于按采到时间最晚的那一次，假亚马逊给出去的值。"""
    gave = {rid: (asin, zip_, t, v, kind) for rid, asin, zip_, t, v, kind in book}
    now = {
        (r["code"], r["zip"], r["for_team"]): r
        for r in conn.execute(
            "select p.code, o.*, extract(epoch from o.seen_at)::float8 as seen,"
            " extract(epoch from o.tried_at)::float8 as tried"
            " from catalog.offers o join catalog.products p on p.id = o.product_id"
        )
    }
    came = handed_in(conn)
    wrong, stale, versions = [], [], set()
    looked = 0
    for who, items in came.items():
        row = now.get(who)
        oks = [i for i in items if i["outcome"] == "ok"]
        last = max(items, key=lambda i: i["at"])
        if (
            row is None
            or row["outcome"] != last["outcome"]
            or abs(row["tried"] - last["at"]) > 1e-4
        ):
            stale.append(who)
        if not oks:
            continue
        looked += 1
        best = max(oks, key=lambda i: i["at"])
        asin, zip_, _, version, kind = gave[best["rid"]]
        versions.add(version)
        want = expect(asin, version, zip_, kind)
        got = {n: row[n] for n in NAMES} if row else None
        if want is None or got != {n: want[n] for n in NAMES} or asin != who[0]:
            wrong.append((who, asin, want, got))
    out = [
        Found(
            "现状 = 假亚马逊最后一次给出去的值",
            not wrong and looked > 0,
            f"逐个比了 {looked} 个，世界换过 {len(versions)} 版，不一样 {len(wrong)}"
            + (f"：{wrong[0]}" if wrong else ""),
        ),
        Found("最近一次去过的时间和结果也对", not stale, f"比了 {len(came)} 个，不对 {len(stale)}"),
    ]
    # 反过来看：给出去了、没交上来的，是采集进程拿到以后被杀掉的，或者另一次看得更全
    sent = {i["rid"] for items in came.values() for i in items if "rid" in i}
    latest: dict[tuple[str, str], list[Any]] = {}
    for b in book:
        if b[5] in ("ok", "thin") and not b[1].startswith((POISON, DEADLY)):
            old = latest.get((b[1], b[2]))
            if old is None or b[3] > old[3]:
                latest[b[1], b[2]] = b
    lost = sum(b[0] not in sent for b in latest.values())
    print(
        f"{len(latest)} 个编号里，最后给的那一页没交上来的有 {lost} 个"
        "（拿到以后采集进程被杀了，或者那一页更不全）"
    )
    rows = _n(conn, "select count(*) from catalog.offer_obs")
    each = sum(len({(i["at"]) for i in items}) for items in came.values())
    bad = _n(
        conn,
        "select count(*) from catalog.offer_obs h join catalog.offers o on o.id = h.offer_id"
        " join catalog.products p on p.id = o.product_id where p.code ^@ %s",
        POISON,
    )
    out.append(
        Found(
            "历史：采一次一行，不多不少",
            rows - bad == each,
            f"历史 {rows - bad} 行，交上来 {each} 次",
        )
    )
    return out


def listeners(conn: Conn) -> list[Found]:
    differs = _n(
        conn,
        "select count(*) from library.team_products t"
        " join catalog.products p on p.id = t.product_id"
        " left join catalog.pub_home_offers o on o.product_id = t.product_id"
        " where (t.cost_cents, t.up_cents, t.stock, t.days, t.brand_key)"
        " is distinct from (o.cost_cents, o.up_cents, o.stock, o.days, p.brand_key)",
    )
    rows = _n(conn, "select count(*) from library.team_products")
    words = _n(
        conn,
        "select count(*) from library.product_search s"
        " join catalog.products p on p.id = s.product_id"
        " where s.words is distinct from library.words_of(p.brand, p.title)",
    )
    checks = conn.execute(
        "select coalesce(sum(b.n_total), 0)::int as want,"
        " (select count(*) from sim.order_prices) as got"
        " from collect.batches b where b.purpose = 'order_check'"
    ).fetchone()
    assert checks
    stale = _n(
        conn,
        "select count(*) from sim.order_prices o join sim.order_wants w using (batch_id, key)"
        " join catalog.sites s on s.site = 'US' left join catalog.offers f"
        " on f.product_id = w.product_id and f.zip = w.zip and f.for_team is not distinct from"
        " case when w.zip <> s.default_zip then w.team_id end"
        " where o.cost_cents is distinct from f.cost_cents",
    )
    jobs = _n(
        conn,
        "select count(*) from jobs.procrastinate_jobs"
        " where status in ('todo', 'doing') and task_name <> 'flaky.note'",
    )
    return [
        Found("商品库列表和 catalog 一样", differs == 0, f"{rows} 行，不一样 {differs}"),
        Found("搜索的词是最新的", words == 0, f"不一样 {words}"),
        Found(
            "每张审单要的价都记下来了",
            checks["want"] == checks["got"],
            f"要 {checks['want']} 个，记了 {checks['got']} 个",
        ),
        Found(
            "单子上的价和 catalog 现在的一样",
            stale == 0,
            f"{checks['got']} 个，不一样 {stale}",
        ),
        Found("好的两个听众没有欠活", jobs == 0, f"还欠 {jobs} 个"),
    ]


def flaky_done(conn: Conn) -> Found:
    """坏过的听众修好以后，变过的商品它都见过。"""
    missed = _n(
        conn,
        "select count(distinct o.product_id) from catalog.offers o"
        " where o.seen_at is not null"
        " and not exists (select from sim.flaky_seen f where f.product_id = o.product_id)",
    )
    seen = _n(conn, "select count(*) from sim.flaky_seen")
    return Found("坏过的听众补齐了", missed == 0, f"见过 {seen} 个商品，漏了 {missed}")


def show(found: list[Found]) -> bool:
    for f in found:
        print(f"{'过  ' if f.good else '没过'} {f.what}。{f.say}", flush=True)
    return all(f.good for f in found)
