from sim.wiring.core.card import Block, Card, Do, Event

CARD = Card(
    name="submit",
    does="往平台交东西，全系统唯一的出口",
    level=60,
    tables=("submit.actions", "submit.sends"),
    needs=("shops",),
    emits={"submit.settled": Event("提交")},
    tasks=(Do("send_now"),),
    rebuild="20 9 * * *",
    blocks=(Block("shop.detail", "交上去的", "/api/submit/sends?shop_id={shop_id}", 30),),
    open_lists=("submit.actions",),
)
