"""店铺账号本身：Partner ID 和仓库。搬自 WalmartAPI-Contral 的 api/settings.py。"""

from dataclasses import dataclass
from typing import Any

from server.platforms.errors import OddReply, PlatformFault
from server.platforms.walmart.client import Walmart


@dataclass(frozen=True)
class ShipNode:
    code: str
    name: str
    kind: str
    active: bool


def partner_id(shop: Walmart) -> str:
    """取 partnerId，不是旁边那个 partnerStoreId，两个数不一样。"""
    r = shop.get("/v3/settings/partnerprofile", bucket="settings.partnerprofile")
    if r.status != 200:
        raise PlatformFault(r.status)
    found = ((r.data or {}).get("partner") or {}).get("partnerId") if _is_dict(r.data) else None
    if not found:
        raise OddReply("返回里没有 partnerId")
    return str(found)


def ship_nodes(shop: Walmart) -> list[ShipNode]:
    """每家店至少有一个默认仓库，所以一个都读不出来是出了问题，不是“没有仓库”。"""
    r = shop.get("/v3/settings/shipping/shipnodes", bucket="settings.shipnodes")
    if r.status != 200:
        raise PlatformFault(r.status)
    rows: Any = r.data
    if _is_dict(rows):  # 有时直接是列表，有时包了一层
        rows = next(
            (
                rows[k]
                for k in ("payload", "elements", "shipNodes")
                if isinstance(rows.get(k), list)
            ),
            [],
        )
    nodes = [
        ShipNode(
            code=str(n["shipNode"]),
            name=str(n.get("shipNodeName") or n["shipNode"]),
            kind=str(n.get("nodeType") or ""),
            active=str(n.get("status") or "ACTIVE").upper() == "ACTIVE",
        )
        for n in (rows if isinstance(rows, list) else [])
        if _is_dict(n) and n.get("shipNode")
    ]
    if not nodes:
        raise OddReply("一个仓库都没读出来")
    return sorted(nodes, key=lambda n: n.code)


def _is_dict(v: Any) -> bool:
    return isinstance(v, dict)
