from sim.wiring.core.card import Block, Card

CARD = Card(
    name="notes",
    does="在商品上贴便签",
    level=75,
    tables=("notes.notes",),
    needs=("catalog",),
    blocks=(Block("product.detail", "便签", "/api/notes/products/{product_id}", 60),),
)
