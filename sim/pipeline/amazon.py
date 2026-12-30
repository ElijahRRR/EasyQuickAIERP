"""假的亚马逊，连同它前面的假代理。真的 HTTP，一条连接一个出口。

什么时候拦、给残缺页、变慢、拒绝新连接，用的是 sim/collect/world.py 那一套，
它和旧采集器的真实记录对过。
这里只加两样：按编号稳定地造出虚构的商品；自己记账，哪一刻给了谁什么，最后好核对。

世界有“第几版”：版本一换，三成商品的价格、库存就变了。
"""

import argparse
import asyncio
import json
import random
import time
import zlib
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import uvloop

from sim.collect.clock import Clock
from sim.collect.world import Product, Setting, World, flat
from sim.pipeline.base import follow_parent

BRANDS = ("Northlake", "Fernhill", "Pebble & Co", "Quillon", "Tamarack", "Generic", "Oakrun")
THINGS = ("lamp", "kettle", "backpack", "notebook", "garden hose", "desk mat", "mug", "blanket")
ROOTS = ("Home & Kitchen", "Office Products", "Sports & Outdoors", "Patio, Lawn & Garden")
#: 这个开头的编号，价格大得存不进整数的分。拿来试“一份里坏了一个”
POISON = "B0BAD"
#: 这个开头的编号，页面一打开，采集进程就死。真的可能是页面大得把内存占满，这里只写一句暗号。
#: 开头是 A，排在一包的最前面，头一个就打开它：别的都还没来得及交，是最坏的情况
DEADLY, BOMB = "A0DIE", "<!-- too much for one process -->"


def _dice(*of: object) -> random.Random:
    return random.Random(zlib.crc32(repr(of).encode()))


@lru_cache(300_000)
def goods(asin: str, version: int, zip_: str) -> dict[str, Any]:
    """这个编号在第几版世界里是什么样。同样的问法，永远同样的答案。"""
    d = _dice(asin)
    kind = d.random()
    if kind < 0.08:
        return {"kind": "variant"}
    # 有的一直没有；有的这一版没有，下一版又有了
    if kind < 0.09 or _dice(asin, version, "gone").random() < 0.01:
        return {"kind": "gone"}
    brand, thing, base = d.choice(BRANDS), d.choice(THINGS), d.randint(499, 19_999)
    g: dict[str, Any] = {
        "kind": "ok",
        "title": f"{brand} {d.choice(('Small', 'Large', 'Folding', 'Soft'))} {thing} {asin[-4:]}",
        "brand": brand,
        "maker": f"{brand} Trading" if brand != "Generic" else "Hollow Creek Goods",
        "nodes": [1000 + ROOTS.index(d.choice(ROOTS)), 2000 + THINGS.index(thing)],
        "seller": f"A{d.randint(10**9, 10**10)}",
        "images": d.randint(1, 5),
        "no_weight": d.random() < 0.05,
        "used": d.random() < 0.03,
        "prime": d.choice((True, True, False)),
        "stars": round(d.uniform(2.5, 5.0), 1),
        "reviews": d.randint(3, 40_000),
    }
    # 每过一版，三成的商品变一次。没变的，值和上一版一样
    moved = max((v for v in range(1, version + 1) if _dice(asin, v).random() < 0.3), default=0)
    m = _dice(asin, moved, "now")
    g["price"] = round(base * m.uniform(0.8, 1.25))
    g["state"] = m.choices(("in", "few", "out", "gone_now", "no_box"), (60, 25, 7, 5, 3))[0]
    g["left"] = m.randint(1, 20)
    g["days"] = m.randint(1, 9) + _dice(asin, zip_).randint(0, 2)
    g["ship"] = m.choice(("prime", "free", "paid"))
    g["ship_cents"] = m.randint(199, 1999)
    g["rank"] = m.randint(10, 900_000)
    return g


def _usd(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


def expect(asin: str, version: int, zip_: str, kind: str) -> dict[str, Any] | None:
    """这一次给出去的，库里应当是什么样。thin 是残缺页：价格、运费那一块没给。"""
    g = goods(asin, version, zip_)
    if g["kind"] != "ok" or kind not in ("ok", "thin"):
        return None
    few = {"in": None, "few": g["left"], "out": 0}
    state = {"in": "in_stock", "few": "in_stock", "out": "out_of_stock", "gone_now": "unavailable"}
    out: dict[str, Any] = {"stock_state": state.get(g["state"], "no_buybox")}
    out["stock"] = few.get(g["state"])
    has = out["stock_state"] == "in_stock" and kind == "ok"
    price = 99_999_999_999 if asin.startswith(POISON) else g["price"]
    out["price_cents"] = price if has else None
    out["prime_free"] = g["ship"] == "prime" if has else None
    out["ship_cents"] = {"free": 0, "paid": g["ship_cents"]}.get(g["ship"]) if has else None
    out["days"] = g["days"] if has else None
    return out


def page(asin: str, version: int, zip_: str, rid: int, thin: bool) -> str:
    if asin.startswith(DEADLY):
        return f"<html>{BOMB}</html>"
    g = goods(asin, version, zip_)
    if g["kind"] == "gone":
        return f"<html><title>Page Not Found</title><p>rid {rid}</p></html>"
    shown = asin if g["kind"] == "ok" else asin[:-1] + ("X" if asin[-1] != "X" else "Y")
    if g["kind"] == "variant":  # 打开的是同款的另一个
        return (
            f'<html><span id="glow">{zip_}</span><div id="dp" data-asin="{shown}" data-rid="{rid}">'
            '<span id="end"></span></div></html>'
        )
    text = {
        "in": "In Stock",
        "few": f"Only {g['left']} left in stock",
        "out": "Temporarily out of stock",
        "gone_now": "Currently unavailable",
        "no_box": "No featured offers available",
    }[g["state"]]
    parts = [
        f'<html><span id="glow">{zip_}</span><div id="dp" data-asin="{asin}" data-rid="{rid}">',
        f'<h1 id="title">{g["title"]}</h1><a id="brand">{g["brand"]}</a>',
        f'<span id="maker">{g["maker"]}</span><div id="crumbs">{ROOTS[g["nodes"][0] - 1000]}</div>',
        *(f'<i data-node="{n}"></i>' for n in g["nodes"]),
        *(f"<li>{g['brand']} point {i}, made for daily use</li>" for i in range(5)),
        f'<p id="about">{g["title"]}. ' + "A made up product for tests. " * 12 + "</p>",
        *(f'<img src="https://img.example.com/{asin}-{i}.jpg"/>' for i in range(g["images"])),
        "" if g["no_weight"] else '<td id="weight">1.2 pounds</td>',
        f'<span id="stars">{g["stars"]} out of 5</span>',
        f'<span id="reviews">{g["reviews"]:,} ratings</span>',
        f'<span id="rank">#{g["rank"]:,} in {ROOTS[g["nodes"][0] - 1000]}</span>',
        f'<div id="avail">{text}</div>',
    ]
    if g["state"] in ("in", "few") and not thin:
        ship = {"prime": "FREE Prime delivery", "free": "FREE delivery"}
        price = 99_999_999_999 if asin.startswith(POISON) else g["price"]
        parts += [
            f'<span id="price">{_usd(price)}</span>',
            f'<span id="ship">{ship.get(g["ship"], _usd(g["ship_cents"]) + " delivery")}</span>',
            f'<span id="days">in {g["days"]} days</span>',
            f'<span id="from">{"Amazon" if g["prime"] else "Seller"}</span>',
            f'<span id="cond">{"Used" if g["used"] else "New"}</span>',
            f'<span id="seller">{g["seller"]}</span>',
        ]
    return "".join(parts) + ("" if thin else '<span id="end"></span>') + "</div></html>"


def reviews(asin: str, version: int, zip_: str, rid: int, thin: bool) -> str:
    """评分页。加“评分”这一种时一起加的。"""
    g = goods(asin, version, zip_)
    if g["kind"] != "ok":
        return page(asin, version, zip_, rid, thin)
    head = f'<html><span id="glow">{zip_}</span><div data-asin="{asin}" data-rid="{rid}">'
    body = f'<b id="stars">{g["stars"]} out of 5</b><b id="reviews">{g["reviews"]:,} ratings</b>'
    return head + ("" if thin else body + '<span id="end"></span>') + "</div></html>"


WALLS = (
    "<html><p>To discuss automated access to our data please contact us.</p></html>",
    "<html><p>Enter the characters you see below</p></html>",
)


@dataclass
class Amazon:
    """now 是模拟里的秒，speed 倍于真的秒。"""

    speed: float
    setting: Setting
    version: int = 1
    clock: Clock = field(default_factory=Clock)
    #: 编号，给了谁，哪个邮编，几点，第几版，给的是什么
    book: list[tuple[int, str, str, float, int, str]] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)

    def __post_init__(self) -> None:
        self.start = time.monotonic()
        self.world = World(self.clock, self.setting, random.Random(5))

    def tick(self) -> None:
        self.clock.now = (time.monotonic() - self.start) * self.speed

    def set(self, q: dict[str, str]) -> None:
        if "v" in q:
            self.version = int(q["v"])
        for name in ("capacity", "connects", "latency", "base_hard", "base_soft", "base_timeout"):
            if name in q:
                setattr(self.setting, name, flat(float(q[name])))
        if "life" in q:
            self.setting.life = float(q["life"])

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await self._talk(reader, writer)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def _talk(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def say(status: str, body: str = "", *, last: bool = False) -> None:
            data = body.encode()
            head = f"HTTP/1.1 {status}\r\nContent-Length: {len(data)}\r\n"
            head += "Connection: close\r\n\r\n" if last else "\r\n"
            writer.write(head.encode() + data)

        via, zip_ = None, "00000"
        while True:
            head = await reader.readuntil(b"\r\n\r\n")
            method, target, _ = head.split(b"\r\n", 1)[0].decode().split(" ")
            url = urlsplit(target)
            q = dict(parse_qsl(url.query))
            self.tick()
            if url.path == "/_set":
                self.set(q)
                say("200 OK")
            elif url.path == "/_book":
                say("200 OK", json.dumps(self.book))
            elif url.path == "/_count":
                say("200 OK", json.dumps({**self.counts, "at": time.time()}))
            elif method == "CONNECT":  # 代理。每秒最多新建几条，超过就不让
                got = self.world.connect()
                self.counts[got.kind if got.kind == "refused" else "opened"] += 1
                await asyncio.sleep(got.seconds / self.speed)
                if got.exit is None:
                    say("429 Too Many Connections", last=True)
                    return
                via = got.exit
                say("200 Connection established")
            elif via is None:  # 没走代理的，一个字不给
                say("403 Forbidden", last=True)
                return
            elif url.path in ("/", "/zip"):
                self.counts["setup"] += 1
                await asyncio.sleep(self.world.home().seconds / self.speed)
                # 换邮编偶尔不生效，要看下一页顶上写的对不对
                if "to" in q and self.world.rng.random() > 0.02:
                    zip_ = q["to"]
                say("200 OK", "<html>home</html>")
            else:
                asin, version = url.path.rsplit("/", 1)[1], self.version
                got = self.world.page(via, Product("ok", 1))
                rid = len(self.book) + 1
                g = goods(asin, version, zip_)["kind"]
                kind = {"ok": g, "soft": "thin" if g == "ok" else g}.get(got.kind, got.kind)
                self.book.append((rid, asin, zip_, time.time(), version, kind))
                self.counts[kind] += 1
                await asyncio.sleep(got.seconds / self.speed)
                if kind == "timeout":
                    return
                last = via.left <= 0
                if kind == "hard":
                    say("200 OK", WALLS[rid % 2], last=last)
                    continue
                draw = reviews if url.path.startswith("/product-reviews/") else page
                say("200 OK", draw(asin, version, zip_, rid, kind == "thin"), last=last)
            await writer.drain()
            if via is not None and via.left <= 0:
                return


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--speed", type=float, default=1)
    p.add_argument("--capacity", type=float, default=40)
    p.add_argument("--latency", type=float, default=2.8)
    a = p.parse_args()
    follow_parent()
    amazon = Amazon(a.speed, Setting(capacity=flat(a.capacity), latency=flat(a.latency)))
    server = await asyncio.start_server(amazon.serve, "127.0.0.1", a.port, backlog=512)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    uvloop.run(main())
