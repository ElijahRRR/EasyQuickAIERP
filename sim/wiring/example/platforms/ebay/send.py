"""假的 eBay，会改店铺的那一半。只会改价。"""

from typing import Any

from . import client

ACTIONS = {"price": "POST /bulk_update_price_quantity"}


def send(send_id: int, shop_id: int, action: str, about: str, body: dict[str, Any]) -> str:
    return client.change(send_id, ACTIONS[action], about, body)
