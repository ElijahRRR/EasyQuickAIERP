"""解析，单独一个进程。标准输入一行一页，标准输出一行一个结果，次序不变。

采集进程没了，这边读到头就自己退。它自己崩了，采集进程再开一个，那一页记成读不出来。
"""

import json
import re
import sys
from typing import Any

from sim.pipeline.base import kinds, part_of

READ = {k: part_of(k, "page").read for k in kinds("page")}


def look(kind: str, key: str, html: str) -> dict[str, Any]:
    """先看是不是拦人的页，再交给这一种自己的读法。只认出是验证码，不去过它。"""
    if "Enter the characters you see" in html:
        return {"page": "captcha"}
    if "automated access" in html:
        return {"page": "blocked"}
    if "Page Not Found" in html:
        return {"page": "gone"}
    try:
        out: dict[str, Any] = READ[kind](html, key)
    except Exception as e:
        return {"page": "parse_error", "error": repr(e)[:200]}
    zip_ = re.search(r'<span id="glow">(\d+)<', html)
    return {**out, "zip": zip_[1] if zip_ else None}


def main() -> None:
    for line in sys.stdin.buffer:
        kind, key, html = json.loads(line)
        sys.stdout.write(json.dumps([key, look(kind, key, html)]) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # 采集进程没了
        sys.stderr.close()
