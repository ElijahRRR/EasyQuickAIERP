"""假的 eBay，只看的那一半。先不做订单，所以没有 pull_orders。"""


def test_link(shop_id: int) -> bool:
    return True


def check(shop_id: int, receipt: str) -> bool:
    return True
