# 接线图

自动生成的，不要手改。改了代码跑 `python -m sim.wiring.checks --accept` 重画。
从上到下排：上面的能用下面的，下面的不认识上面的。

| 层 | 模块 | 做什么 | 用谁 | 谁用它 |
|---|---|---|---|---|
| 80 | orders | 拉订单，按最新的成本判能不能买 | shops、catalog、library | 没有 |
| 70 | library | 每个团队的商品库列表，价格从 catalog 抄过来 | catalog | orders |
| 60 | submit | 往平台交东西，全系统唯一的出口 | shops | 没有 |
| 40 | catalog | 亚马逊商品现在什么样，大家共用一份 | collect | library、orders |
| 30 | collect | 收采集交上来的，按种类交给登记过的模块去写。它不懂什么是商品 | 没有 | catalog |
| 10 | shops | 店铺，每小时看一眼还连不连得上 | 没有 | orders、submit |

## 事件

| 事件 | 在哪喊 | 谁听 |
|---|---|---|
| library.products_added | modules/library/operations.py | orders.count_sold |
| submit.settled | modules/submit/operations.py | 没有 |
| catalog.offers_changed | modules/catalog/operations.py | orders.on_offers_changed、library.on_offers_changed |
| shops.enabled | modules/shops/operations.py | orders.on_shops_enabled |

## 定时

钟点按 UTC。

| 几点 | 做什么 | 一家一家排 |
|---|---|---|
| `10 19 * * *` | orders.check | orders.to_pull |
| `10 9 * * *` | orders.rebuild | 不分店 |
| `0 9 * * *` | library.rebuild | 不分店 |
| `20 9 * * *` | submit.rebuild | 不分店 |
| `20 4 * * *` | collect.clean | 不分店 |
| `5 * * * *` | shops.check_link | shops.active |

## 页面

| 页 | 块 | 哪个模块 | 接口 |
|---|---|---|---|
| product.detail | 商品资料 | catalog | `/api/catalog/products/{product_id}` |
| product.detail | 在商品库里 | library | `/api/library/products/{product_id}` |
| product.detail | 卖过几单 | orders | `/api/orders/products/{product_id}/count` |
| product.detail | 采集情况 | collect | `/api/collect/inbox` |
| shop.detail | 店铺资料 | shops | `/api/shops/shops/{shop_id}` |
| shop.detail | 这家店的订单 | orders | `/api/orders/lines?shop_id={shop_id}` |
| shop.detail | 交上去的 | submit | `/api/submit/sends?shop_id={shop_id}` |

## 平台

| 平台 | 会看什么 | 会做什么动作 |
|---|---|---|
| walmart | check、pull_orders、test_link | price、retire |

## orders

表：orders.lines、orders.pulls

公开视图：没有

后台任务：check（slow）、count_sold（normal）、on_offers_changed（normal）、on_shops_enabled（normal）、rebuild（slow）、review_now（urgent，关着时轮到就存下来）

## library

表：library.items、library.metrics

公开视图：library.pub_items（orders 在读）

后台任务：on_offers_changed（normal）、rebuild（slow）

别人的建表文件可以 call 的过程：library.add_metric、library.drop_metric

## submit

表：submit.actions、submit.sends

公开视图：没有

后台任务：rebuild（slow）、send_now（normal）

别人可以往里登记的表：submit.actions

## catalog

表：catalog.products、catalog.offers

公开视图：catalog.pub_offers（library、orders 在读）

后台任务：没有

收件箱里归它写：offer

别人的外键可以指着的键：catalog.products (id)

## collect

表：collect.kinds、collect.inbox

公开视图：没有

后台任务：clean（slow）

别人可以往里登记的表：collect.kinds

## shops

表：shops.platforms、shops.shops

公开视图：shops.pub_shops（orders、submit 在读）

后台任务：check_link（slow）

别人的外键可以指着的键：shops.shops (team_id, id)
