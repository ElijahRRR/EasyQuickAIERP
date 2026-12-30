from sim.wiring.core.card import Block, Card, Do, Every

CARD = Card(
    name="orders",
    does="拉订单，按最新的成本判能不能买",
    level=80,
    tables=("orders.lines", "orders.pulls"),
    needs=("shops", "catalog", "library"),
    listens={
        "catalog.offers_changed": Do("on_offers_changed"),
        "shops.enabled": Do("on_shops_enabled"),
        "library.products_added": Do("count_sold"),
    },
    every=(Every("check", "10 19 * * *", each="orders.to_pull"),),
    # 人点的，从头算一遍补不出“他点过”，所以关着时要存下来
    tasks=(Do("review_now", "urgent", off="keep"),),
    # 数卖过几单：先数后写，两个一起做会把旧的数写在后面，所以一个团队一个一个来
    locks={"check": "shop:{shop_id}:orders", "count_sold": "team:{team_id}:sold"},
    rebuild="10 9 * * *",
    blocks=(
        Block("product.detail", "卖过几单", "/api/orders/products/{product_id}/count", 30),
        Block("shop.detail", "这家店的订单", "/api/orders/lines?shop_id={shop_id}", 20),
    ),
)
