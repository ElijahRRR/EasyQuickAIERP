"""沃尔玛的新本事：看站内广告。加在小文件夹里，不改沃尔玛原来的文件。"""

from typing import Any

from sim.wiring.platforms.walmart import client


def pull_ads(shop_id: int) -> list[dict[str, Any]]:
    """每个广告计划花了多少、带来多少。小样里写死三个：第二个只花钱、没有单。"""
    client.get("GET /ads")
    return [
        {"plan": "A-1", "product": "B000000001", "spent_cents": 700, "sold_cents": 5000},
        {"plan": "A-2", "product": "B000000002", "spent_cents": 1400, "sold_cents": 0},
        {"plan": "A-3", "product": "B000000031", "spent_cents": 300, "sold_cents": 900},
    ]
