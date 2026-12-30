from sim.wiring.core.card import Block, Card, Event, Every

CARD = Card(
    name="shops",
    does="店铺，每小时看一眼还连不连得上",
    level=10,
    tables=("shops.platforms", "shops.shops"),
    emits={"shops.enabled": Event("店铺")},
    every=(Every("check_link", "5 * * * *", each="shops.active"),),
    blocks=(Block("shop.detail", "店铺资料", "/api/shops/shops/{shop_id}", 10),),
    keys=("shops.shops (team_id, id)",),
)
