from sim.wiring.core.card import Block, Card, Do

CARD = Card(
    name="season",
    does="看哪些商品当季。小样里的算法是编的：快卖完了就算当季",
    level=75,
    tables=("season.marks",),
    needs=("catalog", "library"),
    listens={"catalog.offers_changed": Do("look"), "library.products_added": Do("look")},
    # 先读价格后写自己的，两个一起做会把旧的写在后面，所以一个一个来
    locks={"look": "season"},
    rebuild="30 9 * * *",
    blocks=(Block("product.detail", "当季吗", "/api/season/products/{product_id}", 70),),
)
