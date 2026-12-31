from sim.wiring.core.card import Block, Card, Do, Every

CARD = Card(
    name="ads",
    does="站内广告：花了多少，带来多少，改出价",
    level=75,
    tables=("ads.plans",),
    needs=("shops", "catalog", "submit", "library"),
    listens={
        "shops.enabled": Do("first_pull"),
        "library.products_added": Do("count"),
        "submit.settled": Do("bid_settled"),
    },
    every=(Every("pull", "40 10 * * *", each="shops.active"),),
    # 先算后写，两个一起做会把旧的写在后面，所以一个团队一个一个来
    locks={"count": "team:{team_id}:ads", "pull": "shop:{shop_id}:ads"},
    rebuild="40 9 * * *",
    blocks=(
        Block("product.detail", "广告", "/api/ads/plans?product_id={product_id}", 65),
        Block("shop.detail", "这家店的广告", "/api/ads/plans?shop_id={shop_id}", 40),
        # 小样的登记卡还没有“待办”这一格，先当成待办页上的一块
        Block("board.todo", "只花钱、不出单的广告", "/api/ads/todo", 40),
    ),
)
