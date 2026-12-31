"""商品页：怎么打开，怎么读，读得到哪几样。只报看到了什么、哪几样没看到，不猜。"""

import re
from typing import Any

#: 改了读法就加一。解析版本高的，盖得住同一次采集的旧结果
VERSION = 1


def path(key: str) -> str:
    return f"/dp/{key}"


def _all(html: str) -> dict[str, str]:
    return dict(re.findall(r'<\w+ id="([\w-]+)">([^<]*)<', html))


def _money(text: str | None) -> int | None:
    m = re.search(r"\$([\d,]+)\.(\d\d)", text or "")
    return int(m[1].replace(",", "")) * 100 + int(m[2]) if m else None


def _number(text: str | None) -> int | None:
    m = re.search(r"[\d,]+", text or "")
    return int(m[0].replace(",", "")) if m else None


def _stock(text: str | None) -> tuple[str | None, int | None]:
    """有没有货，几件。只写“有货”的不知道几件，就是空，不补数。"""
    if not text:
        return None, None
    if "left in stock" in text:
        return "in_stock", _number(text)
    if "In Stock" in text:
        return "in_stock", None
    if "No featured offers" in text:
        return "no_buybox", None
    return ("unavailable", None) if "unavailable" in text else ("out_of_stock", 0)


def _ship(text: str | None) -> int | None:
    if text is None or "Prime" in text:
        return None
    return 0 if "FREE" in text else _money(text)


def read(html: str, key: str) -> dict[str, Any]:
    """page 是这一页是什么：ok、variant（打开的是别的规格）、thin（残缺，有几样读几样）。"""
    at = re.search(r'data-asin="(\w+)" data-rid="(\d+)"', html)
    seen = _all(html)
    if not at:
        return {"page": "thin", "facts": {}, "missing": []}
    if at[1] != key:
        return {"page": "variant", "facts": {}, "missing": []}
    state, stock = _stock(seen.get("avail"))
    ship = seen.get("ship")
    path_text = seen.get("crumbs")
    cats = [int(x) for x in re.findall(r'data-node="(\d+)"', html)]
    root = re.search(r"#([\d,]+) in (.+)", seen.get("rank", ""))
    images = re.findall(r'<img src="([^"]+)"', html)
    facts: dict[str, Any] = {
        "title": seen.get("title"),
        "brand": seen.get("brand"),
        "manufacturer": seen.get("maker"),
        "category_path": path_text,
        "category_id": cats[-1] if cats else None,
        "category_ids": cats[::-1] or None,
        "bullets": re.findall(r"<li>([^<]+)</li>", html) or None,
        "description": seen.get("about"),
        "images": images or None,
        "image": images[0] if images else None,
        "specs": {"weight": seen["weight"]} if "weight" in seen else None,
        "price_cents": _money(seen.get("price")),
        # 会员免和人人免分开：会员免的，别人要付多少页面上没写，就是空
        "prime_free": None if ship is None else "Prime" in ship,
        "ship_cents": _ship(ship),
        "stock_state": state,
        "stock": stock,
        "days": _number(seen.get("days")),
        "channel": None if "from" not in seen else "FBA" if "Amazon" in seen["from"] else "FBM",
        "condition": seen.get("cond"),
        "seller_id": seen.get("seller"),
        "rating": float(seen["stars"].split()[0]) if "stars" in seen else None,
        "reviews": _number(seen.get("reviews")),
        "rank": _number(root[1]) if root else None,
        "rank_root": root[2] if root else None,
        "rid": int(at[2]),
    }
    names = {
        "category": "category_id",
        "price": "price_cents",
        "ship": "prime_free",
        "seller": "seller_id",
        "weight": "specs",
    }
    look = ["title", "brand", "manufacturer", "category", "bullets", "description", "images"]
    look += ["specs", "weight", "stock_state", "rating", "reviews", "rank"]
    if state == "in_stock":  # 没货的谈不上缺价格
        look += ["price", "ship", "stock", "days", "channel", "condition", "seller"]
    missing = [n for n in look if facts[names.get(n, n)] is None]
    return {
        "page": "ok" if 'id="end"' in html else "thin",
        "facts": {k: v for k, v in facts.items() if v is not None},
        "missing": missing,
    }
