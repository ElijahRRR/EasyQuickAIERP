# 现在的 server/ 怎么改成新的接法

这一篇只管一件事：第 1、2、4 步已经写好的代码，怎么一次一小步改成 [15-architecture.md](./15-architecture.md) 的接法。第 3 步最先做它，做完这一篇就没用了，可以删。

对着的是第 3 步动手之前的代码（server/ 共 5,486 行，空行和注释都算）。样子照 `sim/wiring/`。行号都是现在文件里的行号。提到的三份补丁和三份测试不在仓库里，做这一步的人手上有。

写“实测”的是真跑过，写“推算”的是照着小样和原型估的行数，写“没试过”的就是没试过。

## 先看结论

- 分七次改，一次一个提交（第 4 次分七个），每次改完原来的 85 条测试都要过。先修毛病，再改表名，再搬地基，再解圈，再装检查，最后分进程和网页。**改列、改账号（03-database.md 最后一节那张清单）放在第 5 次之后**，那时检查已经在替你看着。改账号那一次，任务队列的表建好以后要执行一遍 [schema/jobs-grants.sql](./schema/jobs-grants.sql)。
- 隔离的新模板 `core.team_table()` 也等改账号那一次再换。它只授权给七个新的账号组，而那时之前程序还挂在 `eqe_app` 这一个组上，提前换，程序什么表都读不到（试过）。所以第 2 到 5 次新加的表，先照现在的写法授权给 `eqe_app`。
- 第 2 次（每张表搬进自己的分区，SQL 里写全名）**已经整个试过**：server 129 行、迁移 125 行、测试 21 行，一个列都没动，85 条全过。改法存成了补丁 `wiring_names.diff`，在现在的代码上 `git apply` 就能用。
- 同一次把三个迁移拆成一块一个，**也试过**：拆完建出来的库逐行比过，和没拆时一样，85 条全过。补丁是 `migrations_split.diff`，接着上一份打。
- 另外做过一个原型，把第 3 次和第 4 次的一部分合在一起改，85 条里有 4 条没过。**已经改好试过，85 条全过**。为什么没过、怎么改，见下面单独一节。
- 照小样的检查扫了一遍现在的代码，查的是谁碰了谁的表、谁引用了谁，报 31 处，全部是真的。清单在第 4 次里，改完应该是 0。连外面那一条已经写进 `pyproject.toml`，现在就过，从今天起守着。外键、调数据库函数、平台两头对账这三种，还没在现在的代码上扫过，装检查那一次会一起扫到。
- 小样里没有、正式的要补上的有 6 样，在最后一节。

| 第几次 | 做什么 | 新写或改 | 删掉 | 数从哪来 |
|---|---|---|---|---|
| 1 | 修一个坏拖垮全部的毛病 | 约 100 行，测试约 150 行 | 约 10 行 | 推算 |
| 2 | 表搬进各自分区，SQL 写全名；三个迁移拆成一块一个 | 275 行左右，改的都是同一行；迁移七个文件共 612 行，只换位置 | 0 | 实测 |
| 3 | 登记卡、喊一声、开关、后台 | 约 1,100 行，其中约 750 行照抄小样 | 约 190 行 | 推算，小样的行数是实数 |
| 4 | 解开绕圈的，搬走不该在那儿的，平台适配分成只看和会改两份 | 约 470 行，另有约 420 行只换位置 | 约 100 行 | 推算 |
| 5 | 装检查 | 约 1,400 行照抄，约 50 行要改；测试约 1,000 行 | 0 | 小样的行数是实数，测试的是推算 |
| 6 | 人在等的那条道单独一个进程 | 约 40 行 | 约 10 行 | 推算 |
| 7 | 网页按块分，坏一块只丢一块 | 约 300 行，不含搬位置 | 约 90 行 | 推算，没试过 |

## 第 1 次：先修毛病，不动结构

这几处和分块无关，今天就会让一条坏数据拖垮全部。改动小，先做，后面改结构时才分得清是谁弄坏的。

| 文件 | 改什么 | 行 |
|---|---|---|
| `server/jobs/worker.py:12` | 自己设线程数：`set_default_executor(ThreadPoolExecutor(各条道相加 + 2))`。现在用 Python 自带的，4 核机器只有 8 个线程，24 个慢活同时只跑 8 个，人点的要排队 | 4 |
| `server/core/queue.py:23-25` | 加一条慢活的道 `slow`。人在等的 6、平常的 16、慢的 8 | 4 |
| `server/jobs/schedule.py:32-64` | 三个循环都包一层：一家店排不上，记下来，接着下一家，最后一起报。现在前面一家出错，后面所有店、所有团队这一轮都不做 | 15 |
| `server/modules/orders/review.py:71-94` | 一行订单一个保存点。算不出来的记下来，别的照审。现在一行坏，整个团队停 | 15 |
| `server/modules/orders/operations.py:262-301` | 存一页订单：先整页一起存；出错就退回来，一单一单存，坏的点名 | 25 |
| `server/modules/orders/operations.py:312-332` | 查货源单独一个保存点。查不到，订单照样先存下，货源以后补 | 5 |
| `server/modules/collect/operations.py:107-119` | 一个团队出错，别的团队照存 | 8 |
| `server/core/runs.py:49-56` | `active()` 只认“队列里真有活任务”的。现在任务没了、单子还写着在排队，以后每次点“现在拉”都说已经在拉，永远不动 | 12 |
| `server/modules/orders/service.py:331`、`server/modules/rules/operations.py:68`、`server/modules/rules/rules.py:117-119` | 从库里读规则时放宽：`model_validate(body, extra="ignore")`，套在里面的也一起放宽，试过。往网页送的时候先这样读一遍再送。收表单照旧严格。不放宽的话，退回旧版本时，库里多一个不认识的项，整个团队机审停 | 6 |
| `server/cli.py:139-140` | 网页和后台，一个没了就把它拉起来，不是把另一个也关掉 | 10 |

验证：

- 原来 85 条一条不改，全过。
- 每处加一条测试，**在改之前先跑，要看到它不过**。已经写好三份，可以直接拿：`b_test_break.py`、`b_test_json.py`、`b_test_lanes.py`。

## 第 2 次：每张表搬进自己的分区，SQL 写全名

纯机械的，不动列、不动约束，所以能用补丁一次打完。**放这么前，是因为检查靠表名认主人**：全在 `app` 里，检查看不出谁碰了谁。

| 现在 | 搬到 |
|---|---|
| `app.teams`、`users`、`sessions`、`operations`、`request_keys` | `core` |
| `app.runs` | `work` |
| `app.shops`、`shop_keys`、`proxies`、`ship_nodes`、`shop_rules`、`haul_rules` | `shops` |
| `app.collect_items` | `collect` |
| `shared.products`、`product_offers` | `catalog` |
| `app.listings` | `listings` |
| `app.orders`、`order_lines`、`order_marks`、`order_rules`、`order_audits`、`order_decisions` | `orders` |

| 文件 | 行（实测） |
|---|---|
| 三个迁移和 `migrations/helpers.py` | 125 |
| `server/core/db.py:25`、`server/cli.py:87`：`search_path` 只留 `jobs` | 2 |
| `server/` 里其余的 SQL，19 个文件 | 127 |
| 测试：`test_shops.py`、`test_core.py`、`test_review.py`、`fakes/collector.py` | 21 |

- `search_path` 不能清空：任务队列（Procrastinate）自己的触发器要靠它找表，清空了删任务会报错，实测过。只留 `jobs`，业务的表没写全，当场报没有这张表。
- **三个迁移拆成一块一个。** 现在 `0001` 装了 2 块的表，`0002` 装了 3 块，`0003` 装了 3 块，第 5 次的检查过不了：一个迁移只许动一块，文件名写明是哪一块。反正这一次开发库要重建，直接拆成七个：`0001_core_base.py`、`0002_shops_base.py`、`0003_work_base.py`、`0004_collect_base.py`、`0005_catalog_base.py`、`0006_listings_base.py`、`0007_orders_base.py`。次序不能换，进度单的外键指着店铺，所以排在店铺后面。
- 拆的时候只改一处内容：`orders.order_decisions.actor_id` 不再是指着 `core.users` 的外键，列留着。core 只开放 `core.teams (id)`。改完用小样的检查扫七个文件，0 处。
- 表名这一次不改（还叫 `orders.order_lines`）。目标表结构里叫什么，等改列那一次一起换。
- 第 3 步做完之前，凡是动了已有迁移的，开发库都要丢掉重建：第 2、3、4 次，和第 5 次之后改列、改账号那一次。版本表里已经记着做过了，只跑一遍 `migrate` 不会补上，会缺表缺视图。

验证：打两份补丁，跑 85 条，全过。再 `grep` 一遍 `app\.`、`shared\.`，除了三个小函数不该有别的。

## 第 3 次：登记卡、喊一声、开关、后台

新建，照抄 `sim/wiring/core/` 再改：

| 新文件 | 照抄 | 要改的 | 行 |
|---|---|---|---|
| `server/core/card.py` | 整个 | 这一次只加一项 `admin`：只有管理员能做的动作和它的说法。页面要用的那九样第 4 步加，见最后一节 | 105 |
| `server/core/registry.py` | 整个 | 包的名字 | 175 |
| `server/core/events.py` | 整个 | 不用改 | 51 |
| `server/core/switches.py` | 整个。对全部关、只对一个团队关、谁关的，小样里都有 | 判断用库里的 `core.is_on(模块, 团队)`。网页点一下是排一个任务，由后台调 `turn_off`、`turn_on`：改账号以后，网页账号就没有写 `core.switches` 的权限了 | 75 |
| `server/core/runtime.py` | 整个 | 加“5 分钟后再来一次”和按当地钟点定时，见最后一节 | 280 |
| `server/core/web.py` | `gate`、页面插槽、失败和重做的接口 | 和现在的 `server/api/deps.py` 合成一个文件 | 100 |
| `server/worker.py` | `run.py` | 开哪几条道由参数定 | 35 |
| `server/modules/{shops,orders,listings,collect}/card.py` | 写法 | 一张约 25 行 | 100 |
| `server/modules/{shops,orders,listings,collect}/jobs.py` | 写法 | 从 `jobs/tasks.py`、`jobs/schedule.py` 搬过来 | 110 |
| 迁移 `0001` | `core.switches`、`core.failures`、`core.done_jobs` 三张表和 `core.is_on` | 列和约束照 [schema/00-core.sql](./schema/00-core.sql)，不照小样的迁移。那里的隔离规则和授权都写给新的账号组，这一次先不抄，只授权给 `eqe_app`；改账号那一次再照它补齐 | 35 |

改：

| 文件 | 改什么 | 行 |
|---|---|---|
| `server/core/queue.py:28-41` | 留着 `enqueue`，加 `put`、`put_ids`、`put_once`。锁写在登记卡的 `locks` 上，排的时候自动带上 | +40 |
| `server/app.py:14,40-41` | 不再点名引用四个接口文件，照登记卡收。装不上就不启动，点名哪一块哪个文件 | -4 +8 |
| `server/core/permissions.py:8-18,28` | 名单从登记卡收。**没登记过的动作直接报错**，现在是默认放行 | -11 +12 |
| `server/modules/shops/service.py:146-152` | `active()` 收一个连接，返回一行一行的，给定时用 | 6 |
| `server/cli.py:134`、`tests/conftest.py:112,123` | 后台的入口换了地方 | 4 |

几条照着小样做、容易漏的：

- **只对一个团队关**：判断时带上团队。大家共用的事（比如报价变了）由“一个团队一个团队做”的那一层跳过关着的团队。同一块既对全部关着、又对乙关着，打开“全部”时不动乙那一行。
- **修好了**要同时写 `fixed_at` 和 `fixed_by`，自动修好的写“系统”；又失败了，两样一起清空。只写一样，库里会报错。
- **从头算一遍**的钟点写在登记卡的 `rebuild` 上，每晚一次，各块错开。写在同一个钟点的，装不上。
- **人点的任务**，登记卡写 `off="keep"`。关着时轮到，记进 `core.failures` 写明“关着，没做”，打开时重新排。

换位置，内容不动：`api/shops.py`、`api/rules.py`、`api/orders.py` 搬成各块的 `routes.py`。**网址一个都不改**，网页不用跟着动。新加的接口才统一用 `/api/<块名>/` 开头。

删掉：`jobs/tasks.py`（54）、`jobs/schedule.py`（78）、`jobs/worker.py`（44）、`api/` 这个文件夹。

验证：

- 85 条里，引用 `schedule.py` 的 3 条要改写法，见下面。其余 82 条不该动。这是推算：原型把第 3 次和第 4 次的 ④ 一起做的，合起来没过的只有 4 条。
- `test_core.py` 查“每张团队表都隔离了”的那一条，把新加的三张先列进不查的名单，改账号那一次再拿掉。试过：三张表加进去，只改测试这一行，85 条全过。
- 新加一条：登记卡上的任务名，和改之前 `tasks.py` 里那 6 个一模一样。名字变了，还排着的旧任务就没人认。
- 故意在一块里写坏一行，网页和后台都不启动，报的是那一块的名字。
- 只对乙关掉订单，甲的后台任务照跑，打开以后乙补齐。从小样的 `test_missed` 搬。

## 第 4 次：解开绕圈的

照小样的检查扫现在的代码，报 31 处（实测，表名已经按第 2 次改过）。都落在下面几件事里：

| 报了什么 | 几处 | 改法 |
|---|---|---|
| 规则那一块读写店铺的表 | 12 | 两块并成一块 |
| 店铺引用规则、订单、在线商品 | 3 | 同上；往上的改成喊一声 |
| 采集写商品和价格、读商品和价格 | 6 | 这几段搬到商品那一块 |
| 订单直接读店铺的内部表 | 2 | 读公开视图；另一处根本不用读 |
| 自己抄了一遍操作记录的查询 | 3 | 用现成的 `oplog.history()` |
| 表名是拼出来的 | 1 | 两张表各写一句 |
| 用了别的块、登记卡上没写 | 4 | 补在卡上 |

另外，引用别的块时没走 `public.py` 的有 14 行，由 import-linter 报。

按这个次序做，每件一个提交：

**① 团队并进地基。** `modules/teams/service.py`（26 行）搬到 `core/teams.py`，`api/auth.py`（64 行）搬到 `core/routes.py`。改引用 4 处。

**② 进度单搬出地基。** `core/runs.py` 搬到 `modules/work/`，加登记卡、`public.py`、一个按店查最近进度的接口，约 45 行。`RunFailed`、`RunStopped`、`TryAgain` 三个报错**留在 `core/`**：`shops/link.py:9` 要用，而店铺在进度单下面，不能往上引用。

**③ 规则并进店铺。** `modules/rules/` 三个文件（322 行）和它的接口（71 行）搬进 `modules/shops/`，改引用约 15 行，网址不变。

**④ 店铺不再认识订单和在线商品。**

| 文件 | 改什么 | 行 |
|---|---|---|
| `shops/operations.py:16-17,290-294` | 删掉引用和 `_start_pulls`。启用时喊 `shops.enabled` | -10 +2 |
| `shops/operations.py:252-260` `pull_now` | 删掉。“现在拉一次”改成订单和在线商品各自的接口，点了当场有进度单 | -9 |
| `shops/operations.py:266-271` `resume` | 改状态和喊一声放进同一个事务。现在是两个，中间断了就没人去拉 | 5 |
| `orders/jobs.py`、`listings/jobs.py` | 听 `shops.enabled`，走人在等的那条道：锁住这家店，建进度单，排拉单 | +24 |
| `orders/routes.py`、`listings/routes.py` | 各加“现在拉一次”和“这几家店各有几个、拉到几点”：`POST /api/orders/pull`、`GET /api/orders/pulls`，在线商品换成 `/api/listings/` | +40 |
| `shops/overview.py`（34 行） | 删掉 | -34 |
| `shops/service.py:78,103` | 不再读进度单，那是上面一块的 | -3 |
| `web/src/api/shops.ts:128-130` | `getShops`、`getShop` 一次问四个接口再拼起来，哪个没回来就空着，**空不许写成 0** | +35 |
| `web/src/views/shops/data.ts:59` | “启用了、没有进度单、也从没拉完过”也算正在拉。不改的话，刚启用那一刻页面看不到单子，就不再刷新了 | 2 |
| `web/src/views/shops/detail/index.vue:12` | 按钮改调那两个接口 | 6 |

**⑤ 采集和商品分开。** 新建 `modules/catalog/`：`collect/service.py` 的 `offers`、`images`，`collect/operations.py:154-184` 的 `_store` 搬过去，约 60 行。

- 商品在采集上面，采集不能直接调它。登记卡上写 `handles={"offer": "write_offer"}`，采集按种类去找，同一个事务里写完。
- 排采集的入口放在商品这一块：`catalog.public.want()`。它先看哪几个刚采过、能直接用，剩下的调 `collect.public.pack()` 去排。因为“刚采过没有”要看商品的报价，采集在商品下面，看不到。订单从现在起只调 `catalog.public.want()`。
- `collect/operations.py:68-76` 现在的 `want()` 改成 `pack()`，用途和先后由调用的人给，不再写死 `'review'`。
- “刚采过，直接用”这一段等改列那次再加，现在还没有用途那张表。直接用了的那几个，由采集自己开一个函数记下来，和装包在同一个事务里，商品不去写采集的表。
- `collect/operations.py:117-119`：不再替订单排任务，喊 `collect.batch_done`，订单自己听。现在还没有“批次”，先带采集记录的编号；改列那次有了批次，换成批次的编号，名字不变。那时有三处要喊：写入者写完最后一份、名单排完、停了以后接着采；少一处，全都刚采过的那一批就没人喊。
- `catalog.offers_changed` 要等改列那次才能喊：商品现在用 ASIN 当主键，没有数字编号，而喊一声只带编号。有了以后订单两件都听：价格变了听它，价格没变但是采完了听 `collect.batch_done`。

**⑥ 订单剩下的几处。**

| 文件 | 改什么 |
|---|---|
| `orders/service.py:195-197` | 店名连 `shops.pub_shops`。视图加在 `0002_shops_base.py` 里，必须写 `security_invoker = true` |
| `orders/service.py:339-347` | `counts` 从给的编号数起，不用连店铺 |
| `orders/service.py:299-303`、`orders/settings.py:19-23`、`shops/service.py:67-71` | 换成 `oplog.history()` |
| `orders/operations.py:243-259` | `_upsert` 拼表名，改成表名写死、只拼列名，约 6 行 |
| `orders/review.py:19-20`、`orders/operations.py:21,23`、`orders/service.py:15,17`、`listings/operations.py:11` | 从对方的 `public.py` 引用。每块一个 `public.py`，5 到 15 行 |

**⑦ 平台适配分成只看的和会改店铺的。** 现在店铺、订单、在线商品三块直接引用沃尔玛的文件，加第二个平台就得在每一块里写“如果是 eBay”。

| 文件 | 改什么 | 行 |
|---|---|---|
| `platforms/walmart/read.py`（新） | 三个起步的函数：`test_link`、`pull_listings`、`pull_orders`。里面转给现在的 `account.py`、`items.py`、`orders.py` | 35 |
| `platforms/walmart/limits.py`（新） | `client.py:43-51` 的 `RATE_LIMITS` 搬过来。每个接口先写现在这一个数，让路的和完整的两个数改列那次补齐。以后多一样本事，它的接口写在自己小文件夹的 `limits.py`，`client.py` 合起来用，重名就报。`items.py:98` 的接口名是算出来的，改成两句各写一个 | 25 |
| `platforms/walmart/form.py`（新） | 登记一家店要填哪几格、哪几格是密钥、要不要走网页授权。登记页照它画 | 15 |
| `platforms/read.py`、`find.py`、`limits.py`（新） | 照抄小样。按平台的代号去找，把那一家文件夹里的几份合起来找，所以以后多一样本事只加一个小文件夹。哪家没有这件事，回“这个平台不支持”，那是正常的回答，不算出错，定时也不去排它 | 60 |
| `shops/link.py:12-13`、`orders/operations.py:25-27`、`listings/operations.py:12-13` | 改成 `platforms.read.of(这家店的平台).pull_orders(…)`，几块里都不再出现沃尔玛的名字 | 约 20 |
| `Order`、`OrderLine`、`Item` | 拉回来长什么样，几家平台要一样。从沃尔玛的文件夹搬到 `platforms/shapes.py` | 约 10 |
| `walmart.HISTORY_DAYS`（最多往回拉几天） | 每家不一样，留在平台那边，开一个函数给订单问 | 5 |
| `shops/service.py:11`、`shops/operations.py:22` | “这家店怎么连”（`Access`）两家平台都要用，从沃尔玛的文件夹里搬到 `platforms/__init__.py` | 约 10 |

**`send.py`（总口和沃尔玛那份）、`read.py` 里“查一批”的 `check`，这一次都不写**，第 7 步建 submit 时一起加。现在没有 submit，写了反而过不了检查：动作是空的会报，`check` 没有哪一块问它也会报。没有这几样，要守的照样守着：在小样里把 submit 和它们都拿掉试过，检查全过；再在 `read.py` 里改店铺，照样拦住。

平台登记在 `shops.platforms` 这张表里，改列那次建。

限速现在写在沃尔玛的客户端里，每个进程各数各的。改列那次换成存在数据库里、合起来数的 `shops.take_call()`。`platforms/` 不碰数据库，也不引用店铺那一块：由调它的那一块从 `shops/public.py` 拿到领名额的函数，和“这家店怎么连”一起交进去。客户端每发一个请求问一次，领不到就按返回的时间等。

飞书、AI、问出口地址也要连外面，但它们不是能开店的平台，以后放 `server/outside/feishu/`、`outside/ai/`、`outside/ip/`。放进 `platforms/` 会被当成一家平台来查。

验证：

- 每件做完跑全部测试。④ 会动到测试：有一条要改写法（见下面）；另外 `/api/shops` 不再带进度、几单、几个，`test_shops.py` 里读这几样的十几行，改成先调 `conftest.py` 里一个小函数，和网页一样拼四个接口。**这一段没试过**，原型用的是另一种接法（由各块往店铺里塞函数），现在不许那样。
- 做完再扫一遍，31 处变成 0。

## 第 5 次：装检查

`sim/wiring/` 里的 `links.py`（580 行）、`checks.py`（566）、`impact.py`（92）、`map.py`（106）、`importlinter.toml`（58）搬到 `tools/wiring/`。要改的：

- 开头那几个路径和包名。
- 迁移：小样是 `.sql` 文件，正式的是 Alembic 的 `.py`。从字符串里找 SQL 的函数现成，换个入口，约 15 行。
- 认接口名的那一处：小样写 `client.get("名字")`，正式的写 `.get(网址, bucket="名字")`，约 5 行。
- `migrations/helpers.py` 的表名是拼的，这一次先不扫它。改账号那一次换成 `call core.team_table('…')`，它就没了。
- 合同第一次用 `--accept` 生成，一块一个文件，提交进仓库。

`./dev` 加四行：`check` 里跑检查，`accept` 把新的接口记进合同、重画接线图，`impact <名字>` 和 `map`。

`pyproject.toml` 里的 import-linter，小样有六条。**“连外面只有两处”那一条现在就开着**，已经照小样写好；它分不出 `urllib.request`，那一个由 ruff 拦。另外五条要等第 4 次做完才过得了，这一次一起打开，换掉现在那两条旧的：`core` 不认识任何块；用别的块只能引用 `public.py`；块和块不许绕成圈；规则和平台都不碰数据库；平台只从两个总口进。

最后一条是守出口的，照小样抄，要写 `allow_indirect_imports = true`，不然别的块经过 submit 间接用到也会被拦。`platforms/` 下面一样都不许点名，只放行这几个：

- `platforms.read`，哪一块都能用。
- `platforms.send`，只有 submit，和 `shops` 建仓。文件第 7 步才有，规矩这一次就写上，不影响检查。
- 几家共用的 `platforms.errors`、`platforms.shapes`。

再加第二道，这样就算有人绕过了引用检查，也发不出去。每家的 `client.py` 里，只看的走 `get`，会改店铺的只有 `change` 一个，必须带账本里的编号，没带当场报错；`change` 只有 `send.py` 能用，检查守着。别人用得到的函数只许有这两个，检查守着；换令牌、建仓、只是查东西却要用 POST 的接口，还有给测试用的那几个，在 `client.py` 的 `EXCEPT` 里一个一个写明为什么。下划线开头的算它自己的，别的文件用了会报。

测试从 `tests/test_sim_wiring.py` 搬：轮流弄坏、轮流关掉、关着时每一件事各漏一次、加一个要连平台的功能（站内广告）再拆掉、旧任务新代码能接、故意接错。约 1,000 行。有哪几块、几点跑什么、挂在哪几页，它都从登记卡上收，以后加一块不用改它。小样那份留着不删。`tests/test_schema_wiring.py` 拿同一套检查去扫目标表结构，改成引用新地方。

验证：检查全过，没有例外名单；[schema/](./schema/) 的文件扫一遍，0 处；再照“故意接错”那张表改坏几处，看它真的会拦。

## 第 6 次：人在等的单独一个进程

`server/cli.py:118-148`：开三个进程，网页、`worker urgent`、`worker normal slow`。

光分三条道不够。慢活只是等网络时，三条道在一个进程里没问题，点一下最久等 36 毫秒。慢活一直占着处理器时，实测点一下中间要等 5.6 到 8.4 秒；分成两个进程，中间 7 到 14 毫秒，最久 42 毫秒。

验证：灌满占处理器的慢活，点 10 次，每次 1 秒以内开始。量法在 `sim/wiring/measure.py`。

## 第 7 次：网页

小样没做这一半。故意让一块报错会怎样，在现在的网页上试过；下面的行数是推算。

| 文件 | 改什么 |
|---|---|
| `web/src/router/modules/index.ts` | 菜单改成每块自己的 `feature.ts`，用 `import.meta.glob` 收。一块写错，跳过它，页面上提醒；打包检查时照样报错。`feature.ts` 只写菜单和用哪个组件画，别的都登记在后台，分法见 [15](./15-architecture.md) 第七节 |
| `web/src/views/{orders,shops}/` | 搬到 `web/src/features/{orders,shops}/` |
| 新的插槽组件 | 问 `/api/core/page/<页>` 有哪几块，各调各的，坏了写“这块没打开” |
| `web/vite.config.ts:53` | 打包时留着报错那一句。现在全删了，网页崩了没有一点痕迹 |
| 网页的类型 | 从接口说明生成，后端改名当场编译不过。现在是手写的 |

验证：故意让一块的接口报错、让一块的登记写错，别的照常。

## 原型那 4 条没过的

重跑了一遍原型，还是 81 条过、4 条不过，都在 `tests/test_shops.py`。**没有一条是新接法做错了事**，是测试写的是旧样子。改完在原型上再跑，85 条全过，加减一共 28 行。

| 哪一条 | 为什么没过 | 怎么办 |
|---|---|---|
| `test_register_test_enable_and_pull` | 它要点“启用”的那一下，返回里就有两张进度单。现在单子是后台听到以后才建的，晚几毫秒 | 接口只回“已启用”。测试先让后台跑完，再查正好两张单。连点三次还是两张，这条比原来查得更严。网页跟着改一处，见第 4 次 ④ |
| `test_timetable` | 直接引用了 `jobs/schedule.py`，文件没了 | 改成按任务名叫醒。查的东西一样：在排的不重排、每天核对 45 天、一天四次隔 6 小时 |
| `test_shop_that_never_finished_gets_everything_at_night` | 同上 | 同上 |
| `test_interrupted_job_starts_over` | 同上 | 引用换地方。另外它把队列里全部任务都标成“正在做”，现在队列里多了两个“听到启用”的任务，要先让它们做完，再标两件拉单的 |

改最后一条时发现原型的一个毛病：两个听的人用了同一把锁，在线商品那边慢，订单也得等。小样里听的人各走各的，没有锁，只有自己登记了 `locks` 的任务才有。**照小样写，不要照原型写。**

## 小样里没有、正式的要补

| 补什么 | 为什么 | 怎么补 | 行 |
|---|---|---|---|
| “5 分钟后再来一次”，并且在进度单上写出来 | 现在拉单就是这样，有测试 | 小样统一是 30 秒后再试，最多两次。换一个自己的重试规则：碰到 `TryAgain` 隔 300 秒、只一次，别的照旧。任务里要知道“还有没有下一次”，由 `runtime` 给 | 15 |
| 按你那边的钟点定时 | 登记卡只有数据，读不了设置里的时区 | `Every` 加一项 `at="03:10"`，装的时候换成 UTC。现成的 `daily()` 搬过来 | 8 |
| 每小时轮到六分之一的店 | `each` 的函数现在只收连接，不知道几点 | 把那次的时间也给它，在线商品自己写一个“这个钟点轮到谁” | 6 |
| 谁发起的 | 喊一声只带编号，听的人建进度单时不知道是谁点的 | 第一次拉单写“系统”。谁点了启用，操作记录里有。网页现在没有显示“谁发起” | 0 |
| 同一次点击不重复建单 | 进度单要一个 `click_id` 认出是不是同一次 | 照 [03-database.md](./03-database.md) 最后一节：用自己这个任务的编号加种类来算。重做一遍是同一个号 | 4 |
| 登记卡上页面要用的九样：权限、动作、待办、时间线、标签、补充列、认什么编号、岗位、规则页和系统页的一栏 | 小样的登记卡在页面这一侧只有“块” | 第 4 步做共用外壳时加，写法照“块”：叫什么、调哪个接口、排第几。哪一样登记在哪，见 [15](./15-architecture.md) 第七节 | 100，没试过 |

操作记录、同一个请求只做一次、登录、来源检查，小样也没有。现在的写法照旧，不用动。
