"""假的沃尔玛，只看的那一半。小样没有“在卖”这一块，所以没有拉在线商品。"""

from typing import Any

from sim.wiring.platforms.walmart import client


def test_link(shop_id: int) -> bool:
    return True


def pull_orders(shop_id: int) -> list[Any]:
    return client.get("GET /orders")


def check(shop_id: int, receipt: str) -> bool:
    """交上去的那一条，平台做完了没有。"""
    return True
