"""假的 eBay 接口，不连网。"""

from typing import Any

from sim.wiring.platforms.limits import limit


def change(send_id: int, call: str, about: str, body: dict[str, Any]) -> str:
    limit("ebay", call)
    return f"ebay {call} {about} {sorted(body.items())}"
