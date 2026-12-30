"""假的沃尔玛，会改店铺的那一半。每种动作怎么拼、调哪个接口，只写在这里。"""

from typing import Any

from sim.wiring.platforms.walmart import client

ACTIONS = {"price": "PUT /price", "retire": "DELETE /items"}


def send(send_id: int, shop_id: int, action: str, about: str, body: dict[str, Any]) -> str:
    return client.change(send_id, ACTIONS[action], about, body)
