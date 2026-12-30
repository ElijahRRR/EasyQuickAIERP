from sim.wiring.core.card import Block, Card, Do, Event

CARD = Card(
    name="library",
    does="每个团队的商品库列表，价格从 catalog 抄过来",
    level=70,
    tables=("library.items", "library.metrics"),
    needs=("catalog",),
    emits={"library.products_added": Event("商品")},
    listens={"catalog.offers_changed": Do("on_offers_changed")},
    rebuild="0 9 * * *",
    blocks=(Block("product.detail", "在商品库里", "/api/library/products/{product_id}", 20),),
    open_calls=("library.add_metric", "library.drop_metric"),
)
