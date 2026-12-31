from sim.wiring.core.card import Block, Card, Event

CARD = Card(
    name="catalog",
    does="亚马逊商品现在什么样，大家共用一份",
    level=40,
    tables=("catalog.products", "catalog.offers"),
    needs=("collect",),
    emits={"catalog.offers_changed": Event("商品", per_team=False)},
    handles={"offer": "apply_offers"},
    blocks=(Block("product.detail", "商品资料", "/api/catalog/products/{product_id}", 10),),
    keys=("catalog.products (id)",),
)
