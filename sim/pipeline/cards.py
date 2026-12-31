"""谁喊什么，谁在听。登记卡和“喊一声”的写法直接用 sim/wiring/core，不另写一份。

那边的卡按文件夹收，听众的代码也要放在它的模块里；这里只要“喊的时候给每个听众各排一个任务”这一半，
所以自己写几张卡交给它。事件名照 docs/plan/15-architecture.md 第三节，一字不差。
"""

from sim.wiring.core.card import Card, Do, Event
from sim.wiring.core.registry import Registry, use

CARDS = (
    Card(
        name="collect",
        does="采集",
        level=30,
        emits={"collect.batch_done": Event("批次")},
        tasks=(Do("fill", off="keep"),),
    ),
    Card(
        name="catalog",
        does="亚马逊商品",
        level=40,
        needs=("collect",),
        emits={
            "catalog.offers_changed": Event("商品", per_team=False),
            "catalog.content_changed": Event("商品", per_team=False),
        },
    ),
    Card(
        name="library",
        does="商品库",
        level=70,
        needs=("catalog",),
        emits={"library.products_added": Event("商品")},
        listens={
            "catalog.offers_changed": Do("copy"),
            "catalog.content_changed": Do("words"),
        },
        rebuild="10 3 * * *",
    ),
    Card(
        name="orders",
        does="订单，只有一个占位：把每张单要的价格记下来，价格变了跟着改",
        level=80,
        needs=("catalog", "collect"),
        # 两声都要听。价格没变就不喊“报价变了”，单子会一直等，要靠“这一批完了”；
        # 单子记下价以后，别人又采到新价，要靠“报价变了”。
        # 前一声人在等，走快的那条道；后一声每写一份就有一回，走平常的，不去挡它
        listens={
            "collect.batch_done": Do("price", "urgent"),
            "catalog.offers_changed": Do("again"),
        },
        rebuild="20 3 * * *",
    ),
    Card(
        name="flaky",
        does="一个故意会坏的听众",
        level=90,
        needs=("catalog",),
        listens={"catalog.offers_changed": Do("note", "slow")},
        rebuild="30 3 * * *",
    ),
)


def wire() -> None:
    use(Registry(CARDS))
