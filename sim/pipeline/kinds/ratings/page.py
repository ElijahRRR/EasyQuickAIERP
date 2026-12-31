"""评分页：只看几颗星、多少条评论。拿它试“加一种要采的东西要动几处”。"""

import re
from typing import Any

VERSION = 1


def path(key: str) -> str:
    return f"/product-reviews/{key}"


def read(html: str, key: str) -> dict[str, Any]:
    at = re.search(r'data-asin="(\w+)"', html)
    if at and at[1] != key:
        return {"page": "variant", "facts": {}, "missing": []}
    stars = re.search(r'id="stars">([\d.]+) out of', html)
    count = re.search(r'id="reviews">([\d,]+) ratings', html)
    facts: dict[str, Any] = {}
    if stars:
        facts["rating"] = float(stars[1])
    if count:
        facts["reviews"] = int(count[1].replace(",", ""))
    return {
        "page": "ok" if 'id="end"' in html else "thin",
        "facts": facts,
        "missing": [n for n in ("rating", "reviews") if n not in facts],
    }
