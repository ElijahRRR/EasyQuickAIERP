"""加完便签、当季、站内广告和第二个平台以后，真的跑一遍。

只在测试的临时副本里用，结果打印成一行 JSON。

python -m sim.wiring.example.story
"""

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any

import psycopg
from fastapi.testclient import TestClient

from sim.wiring import database
from sim.wiring.core import db, queue, runtime, switches
from sim.wiring.core.web import make_app
from sim.wiring.modules.collect.public import write_all
from sim.wiring.modules.shops import operations

GONE = Path(__file__).parent / "gone" / "migrations"
#: 小样以后多了别的块，这里不管它
SHOWN = {"shops", "collect", "catalog", "submit", "library", "orders", "notes", "season", "ads"}


def main() -> dict[str, object]:
    admin = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
    name = f"wiring_story_{os.getpid()}"
    try:
        urls, all_role = database.create(admin, name)
        db.open_pools(urls, all_role)
        with psycopg.connect(database.at(admin, name), autocommit=True) as owner:
            owner.execute("insert into core.teams (name) values ('示例团队')")
        web = TestClient(make_app(), headers={"X-Team": "1"})
        app = runtime.build(urls["team"])

        def collected(stock: int, day: int, code: int = 1) -> None:
            one = {"code": f"B{code:09}", "stock": stock, "price_cents": 500, "parser": 1}
            body = [{**one, "seen_at": f"2026-01-{day:02}T00:00:00Z"}]
            parcel = {"parcel": str(uuid.uuid4()), "kind": "offer", "body": body}
            web.post("/api/collect/parcels", json=parcel)
            write_all()

        def work() -> None:
            app.periodic_registry.periodic_tasks.clear()
            for _ in range(3):
                asyncio.run(runtime.work(app, wait=False))

        def switch(module: str, on: bool) -> None:
            with db.tx(db.shared()) as conn:
                if on:
                    switches.turn_on(conn, module, "示例管理员")
                else:
                    switches.turn_off(conn, module, "试一下", "示例管理员")

        def page(which: str) -> dict[str, Any]:
            """一页上有哪几块，各块里是什么。"""
            blocks = web.get(f"/api/core/page/{which}?product_id=1&shop_id=1").json()
            return {b["name"]: web.get(b["url"]).json() for b in blocks if b["name"] in SHOWN}

        def numbers(code: str, least: int | None = None) -> dict[int, int | None]:
            """列表上每个商品的这个数。"""
            only = "" if least is None else f"?metric={code}&least={least}"
            rows = web.get(f"/api/library/items{only}").json()
            return {r["product_id"]: r["metrics"][code] for r in rows}

        def columns() -> list[str]:
            """列表上有哪几个别的块算的数。"""
            shown = web.get("/api/library/items").json()[0]["metrics"]
            return sorted(shown.keys() & {"sold", "season_hot", "ads_spent"})

        def shop(platform: str) -> int:
            with db.tx(db.team(1)) as conn:
                one = operations.add(conn, 1, f"示例店 {platform}", platform)
                operations.enable(conn, 1, one)
            return one

        def sent(shop_id: int) -> list[list[str]]:
            rows = web.get(f"/api/submit/sends?shop_id={shop_id}").json()
            return [[s["action"], s["about"], s["state"], s["why"] or s["receipt"]] for s in rows]

        # 这些都发生在 season 打开之前
        collected(stock=3, day=1)
        web.post("/api/library/items", json=[1])
        work()
        out: dict[str, object] = {
            "season 关着时的块": list(page("product.detail")),
            "season 关着时列表上的数": columns(),
        }
        switch("season", on=True)
        work()
        out["打开以后的块"] = list(page("product.detail"))
        out["打开以后的数"] = numbers("season_hot")
        # 早就采到了、后来才加进商品库的，也要有数
        collected(stock=30, day=1, code=2)
        work()
        web.post("/api/library/items", json=[2])
        work()
        out["后加的也有数"] = numbers("season_hot")
        out["按当季筛"] = numbers("season_hot", least=1)
        out["按没登记的数筛"] = web.get("/api/library/items?metric=cost_cents").status_code
        collected(stock=50, day=2)
        work()
        out["库存多了以后"] = web.get("/api/season/products/1").json()
        web.post("/api/notes/products/1", json={"words": "下周再看"})
        out["便签"] = [n["words"] for n in web.get("/api/notes/products/1").json()]

        # 站内广告。启用一家店，它自己听到、自己去拉
        walmart = shop("walmart")
        work()
        out["广告费"] = numbers("ads_spent")
        out["广告费 1000 以上的"] = numbers("ads_spent", least=1000)
        out["店铺页的块"] = list(page("shop.detail"))

        def todo() -> list[list[Any]]:
            keys = ("product_id", "spent_cents", "sold_cents", "can_bid", "bid_why")
            return [[one[k] for k in keys] for one in page("board.todo")["ads"]]

        seen = [todo()]
        for cents in (5, 35):  # 太低的平台不收，回到待办，写明为什么；再改一次就成了
            assert web.post("/api/ads/plans/2/bid", json={"cents": cents}).is_success
            seen.append(todo())
            work()
            seen.append(todo())
        out["待办"] = seen
        out["改出价"] = sent(walmart)
        switch("ads", on=False)
        out["广告关着时"] = {
            "列表上的数": columns(),
            "按广告费筛": web.get("/api/library/items?metric=ads_spent").status_code,
            "还剩广告的页": [
                p for p in ("product.detail", "shop.detail", "board.todo") if "ads" in page(p)
            ],
        }
        switch("ads", on=True)
        work()
        out["广告打开以后"] = numbers("ads_spent")

        # 第二个平台：会改价，不会停用，也没有订单和广告
        out["登记时要填"] = {
            p["code"]: [c["label"] for c in p["cells"]]
            for p in web.get("/api/shops/platforms").json()
        }
        ebay = shop("ebay")
        for action in ("price", "retire"):
            one = {"shop_id": ebay, "action": action, "about": "listing:1"}
            web.post("/api/submit/sends", json={**one, "body": {}})
        with db.tx(db.shared()) as conn:
            each_shop = ("shops.check_link.all", "orders.check.all", "ads.pull.all")
            queue.put(conn, [(name, "normal", {"timestamp": 0}) for name in each_shop])
        work()
        with psycopg.connect(database.at(admin, name), autocommit=True) as owner:
            pulled = owner.execute("select shop_id from orders.pulls order by 1").fetchall()
            out["第二个平台"] = {
                "连得上": web.get(f"/api/shops/shops/{ebay}").json()["link_checked"],
                "拉过订单": (ebay,) in pulled,
                "交上去的": sent(ebay),
            }
            out["没做成的"] = runtime.failed()

            # 有数据的库上，把广告真的拆掉
            switch("ads", on=False)
            for file in sorted(GONE.glob("*.sql")):
                owner.execute(file.read_text().encode())
            left = owner.execute(
                "select to_regclass('ads.plans')::text, count(*) from pg_attribute"
                " where attrelid = 'library.items'::regclass and attname = 'ads_spent'"
            ).fetchone()
            out["拆掉广告以后"] = {
                "表和那一列都没了": left == (None, 0),
                "列表上的数": columns(),
                "交过的还查得到": sent(walmart),
            }
        return out
    finally:
        db.close_pools()
        database.drop(admin, name)


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False))
