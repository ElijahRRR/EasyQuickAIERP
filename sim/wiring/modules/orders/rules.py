"""规则。纯计算，不碰数据库。"""


def verdict(sold_cents: int, cost_cents: int | None, stock: int | None) -> str:
    """成本不超过卖价的七成五就能买。没采到的不猜，先等着。"""
    if cost_cents is None or stock is None:
        return "hold"
    if stock == 0 or cost_cents * 100 > sold_cents * 75:
        return "reject"
    return "pass"
