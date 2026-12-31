"""沃尔玛的新本事：改广告出价。"""

from typing import Any

from sim.wiring.platforms import Refused
from sim.wiring.platforms.walmart import client

ACTIONS = {"ad_bid": "PUT /ads/bid"}


def send(send_id: int, shop_id: int, action: str, about: str, body: dict[str, Any]) -> str:
    if body["cents"] < 10:  # 真的那份，这句话是平台回的
        raise Refused("出价太低")
    return client.change(send_id, ACTIONS[action], about, body)
