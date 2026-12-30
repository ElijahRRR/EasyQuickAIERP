from sim.wiring.core.card import Block, Card, Every

CARD = Card(
    name="collect",
    does="收采集交上来的，按种类交给登记过的模块去写。它不懂什么是商品",
    level=30,
    tables=("collect.kinds", "collect.inbox"),
    every=(Every("clean", "20 4 * * *"),),
    blocks=(Block("product.detail", "采集情况", "/api/collect/inbox", 90),),
    open_lists=("collect.kinds",),
)
