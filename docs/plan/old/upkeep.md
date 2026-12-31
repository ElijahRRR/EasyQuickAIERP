# 旧系统盘点：维护和停用删除

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

这一份写：旧系统怎么往沃尔玛提交、怎么改价改库存、怎么清零、怎么停用和删除、怎么跟踪结果；每一样去新系统的哪里；每条业务规则在旧代码的哪一行。

做第 7 步时照着搬。第 5 步开始只读拉在线商品，看 3.5 节；第 8 步上架用同一套提交，看 3.1 到 3.3 节；第 10 步演练和第 11 步切换，看第 8 节。“第几步”都是 [README.md](../README.md) 里的步号；这一份自己内部的先后叫“小步”，在第 6 节。

出处写法：没写仓库名的都是旧仓库 `WalmartAPI-Contral`（main 52ac3d3）里的 `文件:行号`。写“新仓”的是 `EasyQuickAIERP`（4b4808b）。PR #164、PR #165 是旧仓库还没合并的两份改动。写“新系统”“新加的”的那几句，旧系统没有。表的准确样子看 [schema/](../schema/)，还没建的表名看 [03-database.md](../03-database.md) 第十节。

## 1. 做完能做什么

- 每家店每天一次，一天里错开，系统给它开一张“每日维护”单：先核对在线商品，收上一轮的结果，再重采亚马逊，重过一遍不花钱的审核，算出要改哪些价、哪些库存、哪些清零、哪些该删，归好类，最后才交。人在“运行记录”里看到每家店几条、为什么、改成了没有。
- 在卖页里勾几个或几千个商品，点改价、改库存、清零、停用、删除。先看预览，写明哪些会跳过、为什么，确认后才交。
- 在卖页“有问题”里看到沃尔玛为什么下架这个商品、系统打算删还是等；哪些系统拿不准要人看，在“要你处理”。沃尔玛换了说法、系统没认出来的原因，在规则页“公共规则”一栏的“看不懂的下架理由”，新出现一种进一次待办。
- 每家店有一组提交开关：改价、改库存、价和库存一起改、改资料、上架、跟卖、换 SKU、停用、删除各一个，第 7 步再加“恢复在卖”，默认全关。停用和删除必须先填每天最多几个，不填打不开。
- 每一次提交都分两栏：沃尔玛怎么说（接受、拒绝、没给结论），店里实际变了没有。两栏不一样的单独列出来给人看。

## 2. 旧系统的每一样去哪

“切换前”一列：**必须**是切换那天没有就会出事；**以后**是可以晚；**不要**写了为什么。

### 2.1 工作流

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `catalog_sync` | 每家店拉全在线商品和库存；没见到的标缺席；删掉的确认真没了并作废 SKU；判上次提交生效没有；重写飞书在线产品总表 | `modules/listings` 的 `pull`，任务 `listings.pull`（新仓已有基础版，要补 3.5 节的几条）；“确认真没了”和“生效没有”拆成任务 `submit.judge`，紧跟在拉完之后；飞书总表变成在卖页 | 必须 | `workflows/catalog_sync.py:99,175,322`；调度 `registry/schedule.py:143-155,196-207` |
| `sources_backfill` | 在架但没登记货源的，登记成“不知道”，只报数，不猜 | 不用单独任务。`listings.pull` 见到新 SKU 时插一行，`source_by` 空着就是不知道货源；在卖页“不知道货源”那个筛选显示个数 | 必须 | `workflows/sources_backfill.py:43-119` |
| `sources_reclassify` | 导出没货源的，人填 ASIN 和来源类型，再导回来；改完自动维护才管它 | 在卖页“认领”：一个一个填，或上传表格；先预览，写明“认领以后，下一次每日维护起会自动改价、改库存、断货删除”，和那是几点 | 必须 | `workflows/sources_reclassify.py:41-66,190-245` |
| `maintenance_scan` | 算改价、改库存、清零、断货删除、标题，只写建议不提交 | 任务 `maintain.compute`（一家店一个），写待交清单和待删清单，但只在这家店这个动作的开关打开以后才写；开关没开就是“只算不交”（代替 `preview=1`），结果写进 `work.runs`（kind 是 `maintain.preview`）和 `work.run_items`，不看 `want`，按“知道货源、没作废、没被换掉”来挑 | 必须 | `workflows/maintenance_scan.py:209-438` |
| `maintenance` | 领改价、改库存、标题建议去提交 | 任务 `submit.build` 装批、`submit.send` 提交 | 必须 | `workflows/maintenance.py:182-285,290-470` |
| `problem_scan` | 读沃尔玛下架原因，归类，该删的写建议；审核判不行还在架的也写；收黑名单；告警 | 任务 `problems.scan`，排在审核和 `maintain.compute` 之后，次序见第 5 节；归类表进 `modules/upkeep`；够格拉黑的交给审核那块收，见 [review.md](./review.md) | 必须 | `workflows/problem_scan.py:296-382,507-566,725-900` |
| `problem_product_cleanup` | 所有删除、停用的唯一出口：领建议、提交、记账 | 同一个 `submit.build`、`submit.send`，动作是停用、删除；全系统只有这一个出口 | 必须 | `workflows/problem_product_cleanup.py:133-380,393-474` |
| `product_clear` | 每天 15:00 读飞书“商品停用删除表”，按行停用或删除 | 在卖页勾选，或贴一列 SKU，点停用、删除。确认后马上排队，不等 15:00 | 必须 | `workflows/product_clear.py:53-300`；`registry/schedule.py:208` |
| `feed_poll` | 每 30 分钟问沃尔玛在途的批次有没有结果，逐个商品落定；提交结局不明的只查不补交；把结果写回各张飞书表 | 任务 `submit.poll`；写回飞书不需要了，页面直接读账本 | 必须 | `workflows/feed_poll.py:428-500`；`services/feed_track.py:388,625,739` |
| `sku_locked_heal` | 沃尔玛说 SKU 绑死旧 UPC 的：先停用，等 24 小时，旧码旧 UPC 作废，再换新码上架 | 待删清单里的一种来源“SKU 锁死”，动作是停用；满 24 小时由任务 `removals.unlock` 作废旧码并排重新上架，全系统只有这一个任务管到点。旧系统是手动跑，新系统自动 | 必须 | `workflows/sku_locked_heal.py:47-250`；`services/sku_codec.py:109` |
| `weight_fix` | 临时工具：按名单把运费重量统一改成 11 磅 | 不要。那批商品改完就用完了。以后要改重量，走“改内容”这个提交动作 | 不要 | `workflows/weight_fix.py:58-64` |
| `error_reclass` | 一次性：旧归类码换成新 16 码，重写历史 | 不要。码表搬过去，新库从第一天就是新码 | 不要 | `workflows/error_reclass.py` 文件头 |
| `error_reclass_report` | 只读：新旧归类对照，看报错归类的分布和认不出的措辞 | 规则页“公共规则”一栏的“看不懂的下架理由”：原文、几件、第一次见到是哪天。新出现一种进一次待办“看不懂的理由”，归了类就消失。存在 `upkeep.reason_words`，第 7 步建。对照报告本身不要 | 必须 | `workflows/error_reclass_report.py` 文件头 |
| `cleanup_history_import` | 一次性：把更老的系统的清理历史、出现过的问题类别、品牌缓存导进来 | 不要这个工具。导进来的历史在旧库里，搬法见 [move.md](./move.md) | 不要 | `workflows/cleanup_history_import.py:20,71,137` |
| `sku_normalize` | 给事件账本补 ASIN | 不要。新系统的事件挂在 `listing_id` 上，不靠 SKU 文字去认 | 不要 | `workflows/sku_normalize.py` 文件头 |

和这一块有关、归别的块管的，写清接口（表里的“我”是这一块）：

| 旧的 | 谁负责 | 我给它什么，要它什么 |
|---|---|---|
| `retire_push` | 本块做功能，选哪些商品由每周复盘定，见 [listing.md](./listing.md) | “整批校验、不过就整批不收”的停用删除入口，规则见 3.13。复盘的下架计划人确认以后写进 `submit.removals`，带 `week` |
| `list_new`、`match_listing`、`sku_migrate` | 上架，见 [listing.md](./listing.md) | 同一本提交账、同一套收口。上架拿到“沃尔玛拒绝”的报错明细；“没给结论”不算失败，不许回收 UPC。我调它的 `skus.retire_on_gone`：作废 SKU、烧掉 UPC，全系统只有这一处实现 |
| `node_clear`、`node_create`、`node_probe` | 店铺，见 [shops.md](./shops.md) | 同一本账的“改库存”动作，可以写明仓库。我要它给每家店的仓库 |
| `item_id_sync` | 店铺，见 [shops.md](./shops.md) | 我用它的商品编号和在线商品报表，不挡我 |
| `store_release` | 占用和解绑，见 [listing.md](./listing.md) | 解绑时我撤掉这家店所有没交的 |
| `product_refresh`、`product_audit` | 采集见 [collect.md](./collect.md)，审核见 [review.md](./review.md) | 我排“重采这家店在卖的”，它回“采完了”。审核的 `recheck_on_sale` 回这一轮判拒的名单 |
| `blacklist_push`、`risk_sync`、`feed_reject_backfill`（PR #165 新增） | 黑名单，见 [review.md](./review.md) | 我给它：下架原因归类、上架被拒的归类。沃尔玛因为政策或侵权拒掉、删掉的，ASIN 自动进黑名单，品牌进 `review.block_candidates` 等人过目。它给我：命中在卖商品的名单 |

### 2.2 飞书表

| 旧表 | 用途 | 新系统里 | 切换前 | 出处 |
|---|---|---|---|---|
| 商品停用删除表 | 人填店、SKU、动作、原因；程序写提交编号、日期、结果、报错 | 在卖页的停用、删除按钮和贴一列 SKU；`submit.removals` 加提交账本 | 必须 | `registry/resources.py:683-689` |
| 上下架限额表（和维护有关的 11 列） | 见下面第二张表 | 搬砖规则加店铺设置 | 必须 | `registry/resources.py:1590-1682` |
| 维护记录 | 每条维护做了什么，留 7 天 | 运行记录加商品详情的“平台记录” | 必须 | `services/maint_sheet.py:63-85,116-137`；`registry/resources.py:1581-1587` |
| 在线产品总表 | 全部在架商品，整表重写，17 列 | 在卖页，加导出表格。17 列逐列见下一张表 | 必须 | `workflows/catalog_sync.py:322-337`；`registry/resources.py:428-440` |

在线产品总表 17 列，逐列（列名和次序在 `registry/resources.py:428-440`，从沃尔玛的字段取哪一个在 `api/items.py:255-270`）。导出表格就照这 17 列、照这个次序出：

| 旧列 | 新的放哪 |
|---|---|
| store | 店铺名，从 `shops.shops` 取 |
| sku | `listings.listings.sku` |
| itemId | `listings.listings.item_id` |
| upc、gtin | `listings.listings.upc`、`gtin` |
| productName | `listings.listings.title` |
| shelf | 沃尔玛的货架类目，放 `listings.listings.extra` |
| productType | `listings.listings.walmart_type` |
| variantGroupId | 平台说的同款组号，放 `listings.listings.extra`。`listings.variant_groups` 存的是我们自己发的组号，两样不能混 |
| variantGroupInfo | 平台说的同款属性，旧表存成一段 JSON 文字，放 `listings.listings.extra` |
| price | `listings.listings.price_cents`，导出时除以 100 |
| currency | 只有 USD，不存，导出时写死。拉到别的币种要报警，不许当美元存 |
| availToSellQty | 旧表是全部仓的合计（`refdata/schema.sql:1776`）。`listings.listings.stock` 只存维护仓那个数，导出时要从 `listings.listing_nodes` 加起来；有一个仓没读到，合计就空着，不写一个偏小的数 |
| publishedStatus | `listings.listings.published` |
| lifecycleStatus | `listings.listings.lifecycle` |
| unpublishedReasons | `listings.listings.reasons` |
| source_key | 这个 SKU 登记的商品：亚马逊的写 ASIN，跟卖和自建的写 `own_key`，不知道的空着 |

上下架限额表和这一块有关的列，逐列：

| 旧列 | 旧规则 | 新的放哪 |
|---|---|---|
| fba区间1、fba区间2、FBM区间1、FBM区间2 | 四个倍率，边界写死在代码里 | 搬砖规则的 `bands`，每段自己带边界和倍率 |
| 下架限制 | 人工停用删除每店每轮上限；没填按 300 | `submit.switches.daily_cap`，停用、删除各填一个。**不照旧表的数搬**，用新定的：每店每天删除 200、停用 100，换过去头一天各 50 |
| 库存特殊要求 | 写 0 就整店清零、不再补库存 | 店铺开关“整店停售”（`shops.shops.sell_off`，缺省关）。只有“0”算停售，别的字不起作用 |
| 配送限制 | fba 或 fbm，另一种渠道的货清零，满 15 天删 | `shops.shops.modes`（`haul_fba`、`haul_fbm`）。两个都有就是不限 |
| 配送时长限制 | 超了清零；没填按 7 天 | 搬砖规则 `days`。新系统必填，搬的时候空着的要写成 7 |
| 维护仓库 | 只读写这个仓的库存；没填写默认仓 | `shops.shops.ship_node`，新系统必填，见 3.7 的提醒 |
| 商品上限 | 沃尔玛给这家店的硬上限，没填按 5,000 | 在店铺上（`shops.shops.setup_limit`，缺省 5,000），和我们自己定的 `live_max` 分开。上架那块用 |
| 最大库存 | 单个商品最多写几件，空或 0 是不限 | 搬砖规则 `stock_max` |

其余列（上架限制、目标销售额、目标订单、单店最大在线数、类目1、类目2、类目3）归上架和选品，见 [listing.md](./listing.md)；整张表怎么搬见 [shops.md](./shops.md)。

### 2.3 接口

| 接口 | 用来做什么 | 新系统 | 切换前 | 旧实现 |
|---|---|---|---|---|
| `GET /v3/items` | 拉在线商品 | 新仓已有，补切片 | 必须 | `api/items.py:91-220` |
| `GET /v3/items/{sku}` | 报表里有而扫描没见到的，单查补上 | 要加 | 必须 | `workflows/catalog_sync.py:60` |
| `GET /v3/inventories` | 批量拉分仓库存 | 新仓已有 | 必须 | `api/inventory.py:91` |
| `GET /v3/inventories/{sku}` | 查一个商品的分仓库存 | 要加，单个改库存以后读回来核对用 | 必须 | `api/inventory.py:261` |
| `GET /v3/inventory` | 老的单个查库存，不分仓 | 不要。全部按仓库走 | 不要 | `api/_client.py:264` |
| `PUT /v3/price` | 单个改价 | 要加 | 必须 | `api/prices.py:18` |
| `PUT /v3/inventory` | 老的单个改库存，写默认仓 | 不要。写到哪个仓官方没定义，会写错仓 | 不要 | `api/inventory.py:226` |
| `PUT /v3/inventories/{sku}` | 单个改指定仓库存 | 要加 | 必须 | `api/inventory.py:194` |
| `POST /v3/feeds`，类型 `price` | 批量改价 | 要加 | 必须 | `api/feeds.py:75-187` |
| `POST /v3/feeds`，类型 `inventory` | 批量改库存，默认仓 | 不要。新系统每家店都有仓库 | 不要 | 同上 |
| `POST /v3/feeds`，类型 `MP_INVENTORY` | 批量改指定仓库存 | 要加 | 必须 | 同上 |
| `POST /v3/feeds`，类型 `MP_MAINTENANCE` | 改标题、改属性 | 地基支持，自动改标题照旧关着（旧系统 2026-09-05 停的） | 以后 | `services/maintenance_intents.py:439,1423` |
| `POST /v3/feeds`，类型 `RETIRE_ITEM` | 批量停用 | 要加 | 必须 | `api/feeds.py:75-187` |
| `POST /v3/feeds`，类型 `DELETE_ITEM` | 批量删除，不能恢复 | 要加 | 必须 | 同上 |
| `GET /v3/feeds` | 结局不明时去查到没到。换过去之前 14 天起，后台每天只读着问一遍，对一对旧系统交了哪些 | 要加 | 必须 | `api/feeds.py:612` |
| `GET /v3/feeds/{feedId}` | 问结果和逐个商品明细 | 要加 | 必须 | `api/feeds.py:803,824` |
| `GET /v3/settings/shipping/shipnodes` | 核对仓库编号沃尔玛认不认 | 新仓登记店铺时已用，本块只读结果 | 必须 | `services/store_limits.py:287-343` |

上架类型 `MP_ITEM`、`MP_ITEM_MATCH` 归上架那块组内容，见 [listing.md](./listing.md)；提交走这一块的地基。

### 2.4 旧的命令行动作和参数

| 旧动作 | 新系统里 | 切换前 |
|---|---|---|
| `feed_poll -p stuck=1`、`-p probe=1`（卡住的批次清单，再去问一次） | 运行记录筛“还没结果的”，每行有“现在去问” | 必须 |
| `feed_poll -p feed_id=`（看一批的逐个报错） | 点开那一批 | 必须 |
| `feed_poll -p review=1`（说成功但没生效的，近 7 天） | 在卖页的“要你处理” | 必须 |
| `feed_poll -p stats=1`（近 30 天报错排行） | 运行记录里的“常见报错” | 以后 |
| `maintenance_scan -p preview=1`、`-p oos_days=` | “只算不交”；断货天数在规则里改 | 必须 |
| `-p store=`（只跑一家店） | “现在维护”：在店铺页点是整家店，在在卖页点是选中的那几个 | 必须 |
| `maintenance -p only=`（只跑改价或改库存） | 提交开关本身就分开 | 必须 |
| `maintenance -p resync_sheet=1`、`-p prune_sheet=1` | 不要，没有飞书表了 | 不要 |
| `catalog_sync -p rounds=full`、`-p skip_inventory=1`、`-p workers=` | 不要。切片自动判断；并发写在设置里 | 不要 |
| `catalog_sync:strict=1`（缺店就不出日报） | 归日报那块，见 [shops.md](./shops.md)，它看 `shops.shops.items_checked_to` 判断 | 必须 |
| `product_clear -p limit=` | 每天上限在店铺页填，和提交开关放在一起 | 必须 |

### 2.5 旧系统里几条链共用的零件

| 旧的 | 它做什么 | 新系统里 | 切换前 |
|---|---|---|---|
| `api/feeds.py` | 组内容、切片、提交、查到没到、问结果 | `platforms/walmart/send.py` 只管调对接口；记账和补交归 `modules/submit` | 必须 |
| `api/prices.py`、`api/inventory.py` | 单个改价、改库存、读库存 | `platforms/walmart` | 必须 |
| `services/maintenance_intents.py` | 算价格、库存、清零、断货删除 | `modules/upkeep`，纯计算，不碰网络 | 必须 |
| `services/pricing.py`、`services/amz_source.py`（门槛 5、7 天） | 定价和门槛 | `modules/shops`（规则并进店铺那一块以后），上架和维护用同一份 | 必须 |
| `services/store_limits.py`、`services/store_targets.py` | 读限额表、判渠道 | 规则和店铺设置；渠道判断留一个函数，上架、分配、维护都用它 | 必须 |
| `services/dispositions.py` | 建议台账、谁让谁、上限、收上一轮 | `submit.removals`、`submit.pending_changes`、提交开关 | 必须 |
| `services/error_taxonomy.py` | 下架原因归类 | `modules/upkeep` | 必须 |
| `services/feed_track.py` | 期限、收口、报错明细、事后对账 | `submit.poll` | 必须 |
| `services/feed_effect.py`、`product_events.verify_deletions` | 生效没有、删掉没有 | `submit.judge` | 必须 |
| `services/store_retry.py`、`services/store_absence.py` | 补试、没核对到的店避开 | 任务自己的重试，加 `shops.shops.items_checked_to` | 必须 |
| `services/store_events.py` 里这三条链写的“这轮对这家店做了几样” | 店铺事件账本 | `work.runs` 的 `stats`，只记这一处，不另写店铺事件 | 必须 |
| `services/clear_sheet.py`、`services/maint_sheet.py` | 读写两张飞书表 | 不要，没有飞书表了 | 不要 |

## 3. 必须照搬的业务规则

### 3.1 提交

1. **先记账，再提交。** 先写“准备提交”并占住商品，再调接口（`api/feeds.py:215,273,356`）。
2. 同一家店、同一类、同样内容的一批还在路上，不许再交（`api/feeds.py:206-215`）。
3. 一批装多少，按个数和大小两样切，先到哪个算哪个（`api/feeds.py:75-86`）：

| 类型 | 最多几个 | 最大多少 |
|---|---|---|
| 改价 `price` | 8,000 | 9.5MB |
| 改指定仓库存 `MP_INVENTORY` | 1,000 | 950KB |
| 改默认仓库存 `inventory`（不再用） | 4,000 | 9.5MB |
| 停用 `RETIRE_ITEM` | 1,000 | 350KB |
| 删除 `DELETE_ITEM` | 2,500 | 350KB |
| 改内容 `MP_MAINTENANCE` | 1,000 | 24MB |
| 上架 `MP_ITEM` | 2,000 | 24MB |
| 跟卖 `MP_ITEM_MATCH` | 1,000 | 24MB |

4. 数量少走单个接口：改价 5 个以内、改库存 10 个以内（`services/maintenance_intents.py:40`）。走哪条先定好，**失败了不许换另一条再试**。
5. 提交等 120 秒（`api/feeds.py:417-439`）。之后分四种（`api/feeds.py:455-530`）：
   - 拿到编号：等结果。
   - 请求根本没发出去（换令牌或代理就断了）：可以重来。
   - 沃尔玛明确不收（4xx）：记“被拒”，不自动重试。
   - 断网或 5xx：不知道到没到。去 `GET /v3/feeds` 查；没有就隔 30 秒再查一遍；两遍都没有，才用一模一样的内容补交一次。查询自己也失败，就不补交，只等着对账。
6. 查“刚才那批到没到”的办法（`api/feeds.py:612-700`）：列表里没有类型可筛，只能按条数加时间窗找，再读明细核对 SKU 是不是完全一样。恰好一批对得上才算。已经记在账上的编号先排除，不然两批一样大的会认错。
7. 事后对账**只查不补交**（`services/feed_track.py:625-700`）。
8. 价格最多 2 位小数，多了沃尔玛不收（`api/feeds.py:89`）。
9. 各类内容的坑（`api/feeds.py:100-187`）：停用的日期要真正的标准时间；改价外面不许再包一层；`MP_INVENTORY` 字段全小写、必须带仓库；编号里有 `@`，拼网址时要整个转义（`api/feeds.py:784`）。版本号在 `registry/resources.py:162-176`。
10. 单个改库存返回 200 不等于成了，要看目标仓那一行的状态（`api/inventory.py:159-194`）。
11. 单个改价接口的老文档标了 2026 年下线。断了就改走批量改价，不另找接口（`docs/api_blueprint.md:159-161`）。

### 3.2 每小时能交几次

每家店每一类各算各的。右边是旧系统实际用的数，已经比官方少留了余量（`api/_client.py:254-310`）。

| 接口 | 官方 | 用的 |
|---|---|---|
| 删除 | 每小时 10 | **6** |
| 停用 | 官方现在没写 | **6** |
| 改价、改默认仓库存、改内容、上架 | 每小时 10 | **8** |
| 跟卖 | 每小时 20 | 15 |
| 改指定仓库存 | 每小时 50 | 40 |
| 单个改价 | 每小时 100 | 80 |
| 单个改库存 | 每分钟 200 | 160 |
| 查提交结果和列表 | 每分钟 5,000 | 3,000 |
| 在线商品带条件、不带条件 | 每分钟 60、300 | 55、250 |
| 单查商品 | 每分钟 900 | 800，最多 8 个同时 |
| 批量拉库存 | 每分钟 200 | 180，一家店只能一页接一页 |

- 没登记的接口一律不许调（`api/_client.py:254` 注释）。
- 窗口 10 分钟以上或上限 10 次以内的，几个进程合起来数，存库里；库连不上就不交（`api/_client.py:316-372`）。`shops.take_call` 已经做到，数字照上表填。表里的数是换过去以后用的（完整的），对照期用让路的，见 [13-cutover.md](../13-cutover.md) 第二节。每家店用哪一档看 `shops.shops.quota`。
- 建议每一类给人留 2 次（`p_keep = 2`），自动批次用剩下的。这是新加的，旧系统没有。

### 3.3 结果怎么落定

1. 期限从**拿到编号**算起（`services/feed_track.py:70-78`，官方原句在 `refdata/walmart_slas.tsv`）：

| 动作 | 期限 |
|---|---|
| 改价 | 15 分钟 |
| 改库存 | 4 小时 |
| 上架、改内容、跟卖 | 24 小时 |
| 停用 | 48 小时 |
| 删除 | 72 小时 |

2. 到期不管汇总怎么说，都去读逐个明细收口。汇总会停住不动：实际见过汇总 31 小时停在处理中，明细早就 71 个全成功（`services/feed_track.py:60-68,388-440`）。
3. 汇总说“处理完”，单个商品仍可能在审（合规最长 24 小时），这几个留着下次再读，最迟到期收口（同上）。
4. 结论六种，**只有前两种是平台给的明确答复**：成功；失败；明细里没有它；超期没完成；状态不认识；读不到。后三种不是失败，不许当失败重做，也不许拿去回收 UPC（`services/feed_track.py:93`）。
5. 到期读不到：404 当场算“读不到”，其他原因再等 24 小时（`services/feed_track.py:83`）。
6. 第一次落定就定稿，以后不改（`services/feed_track.py:388` 起）。
7. 整批被退（状态 ERROR、一个明细都没有）：每个商品都记失败，原因写整批那条。最常见是超过店铺商品上限（同上，`registry/resources.py:289-300`）。
8. 报错明细**全部存下来**，一条一行：类型、码、字段、说明。只看第一条会漏（`services/feed_track.py:134-166`；PR #165 的 `classify_feed_errors`）。
9. 没拿到编号、到期仍查不到的：记“提交未确认”。查询一直失败的再多等 24 小时（`services/feed_track.py:625-700`）。
10. 官方建议的问法：改价至少等 5 分钟；上架类 15 分钟、1 小时、2 小时、之后每 4 小时。报“系统错误、超时”的，至少等 1 小时再做（`refdata/walmart_slas.tsv`）。

### 3.4 店里实际变了没有

1. 平台说的和店里实际的分两栏，互不改写（`services/feed_effect.py:45-83`）。
2. 只在“期限过了以后的第一次在线商品核对”那次判，判一次不改（`services/feed_effect.py:100-171`）。
3. 核对之前同一个价格或标题又改过一次的，不判（同上）。
4. **库存不判**，因为一直在卖，数会变（`services/feed_effect.py:62`，所有者 2026-09-26 定）。平台说失败的也不判。
5. 删除、停用算生效：目录里没有、缺席、或状态是已停用（`services/product_events.py:294`）。改价允许差 0.005（`services/dispositions.py:801`）。
6. 删除回执成功、店里也没了，才能把 SKU 作废、UPC 标成烧掉，两步在同一个事务（`workflows/catalog_sync.py:264-290`）。只有回执成功不行。停用生效不作废 SKU，见 3.13。新系统由 `submit.judge` 判定“确认没了”，在同一个事务里调 `skus.retire_on_gone`，不许在别处再写一遍。
7. 删除回执成功但过了 72 小时还在架：记“没生效”，**不再自动删，交人看**（`services/product_events.py:320-368`；`workflows/problem_scan.py:368-378`，所有者 2026-09-25 定）。

### 3.5 在线商品怎么拉全

1. 一次查询最多翻 10,000 个。超了按生命周期分三段查，再超按发布状态分（`api/items.py:91-93,184-220`）。
2. 48 小时内的商品报表里在线、扫描没见到的，单查补上，最多 8 个同时；404 只计数（`workflows/catalog_sync.py:60-61`）。
3. 没见到的只标“从几点起没见到”，不删行。再出现就清掉。
4. 库存拉失败沿用上一次的数，不写 0（`workflows/catalog_sync.py:130-152,225-227`）。
5. 沃尔玛说 0 个而上次有货，不算数，报失败。新仓已有这条，保留（新仓 `server/modules/listings/operations.py`）。
6. 一家店分几个仓，每个仓单独存，合计另算（`api/inventory.py:33,91`）。认不出的格式当没读到，不当 0。

### 3.6 改价

1. 到手价 = 单价 + 运费。运费没采到就算不出来，**不改价**，不能当 0（`services/pricing.py` 的 `landed_price`）。
2. 新价 = 到手价 × 这一段的倍率，保留 2 位。FBA 分 0 到 30、30 到 1,000；FBM 分 15 到 80、80 到 1,000。正好在交界的算低的那段（`services/pricing.py:28-34`）。
3. 不在任何一段里的按 300%（`services/pricing.py:25`）。
4. 段有、倍率没填的，不改价（`services/pricing.py` 的 `walmart_price`）。
5. 不知道是 FBA 还是 FBM，不改价。猜错一档就拿错倍率（`services/maintenance_intents.py:842-930`）。
6. 二手、翻新的报价不改价，因为那是二手价（同上）。
7. 沃尔玛或亚马逊任一边没有价，不改。
8. 差额要**同时**到 0.01 美元和 1% 才改（`services/maintenance_intents.py:47-48,907`）。
9. 只碰货源是亚马逊、没缺席、已发布的商品（`services/maintenance_intents.py:212-251`）。
10. 每家店一轮最多 56,000 个改价、28,000 个改库存，超了留到下一轮。改价先做差得最多的（`services/maintenance_intents.py:78,89`）。
11. 要删的、清零店的，不改价（`services/maintenance_intents.py:1306-1400`）。新系统有一个例外，见 3.14 第 4 条。
12. **新商品满 24 小时才能批量改价**，这是沃尔玛的要求。旧系统没拦，晚上上架、第二天 13:00 改价只隔 17 小时（`refdata/walmart_slas.tsv:27,29`；`docs/api_blueprint.md:201-206`）。新系统加这一条。
13. 人在沃尔玛后台改过的价格、库存，下一次每日维护会改回去，旧系统不认“这是人改的”。新系统照旧改回去，预览里写明；另给一个“锁住”，锁住的自动维护不碰，页面上看得到锁了几个。
14. 取整照旧系统的浮点 `round`（`services/pricing.py`），和旧系统对照时 0 差。新仓的 `rules.py:156` 用的是十进制，要先改成一样。换成更准的算法，等切换稳定以后单独做。

### 3.7 改库存

按这个次序，命中就停（`services/maintenance_intents.py:541-610,947-1073`）：

| 次序 | 情况 | 怎么办 |
|---|---|---|
| 1 | 亚马逊没有这个商品了 | 删除，见 3.9 |
| 2 | 是二手或翻新 | 写 0 |
| 3 | 店只做一种渠道，货是另一种 | 写 0 |
| 4 | 在架但不可售、没有推荐报价、缺货 | 写 0 |
| 5 | 配送天数超过本店上限（没填按 7 天） | 写 0 |
| 6a | 有货，几件不知道（数量空，`stock_state = 'in_stock'`） | 写本店“最大库存”；没设就写 10 |
| 6b | 有没有货也没采到（数量空，`stock_state` 也空） | 写 0 |
| 7 | 不到 5 件 | 写 0 |
| 8 | 超过本店“最大库存” | 写最大库存 |
| 9 | 其他 | 照亚马逊的数写 |

补充：
- 6a 是新系统才会遇到的。旧采集器遇到“有货但不写几件”，填的是 999（`amazon-scraper-v4` 的 `worker/engine.py:1217`），所以旧系统写的是 999 或“最大库存”。新采集器改成数量空、写明有货（见 [collect.md](./collect.md)）。旧的换算函数遇到空一律返回 0（`services/store_limits.py:127-153`），原样搬会把这批有货的全部清零。缺省 10 沿用旧上架的数（`services/amz_source.py:71`，读环境变量 `AMZ_IN_STOCK_QTY`）。和旧系统对照时，6a 单列一类，不算差错。
- **一家店大面积没采到，不许照 6b 清零。** 旧系统采集断一轮，就会整店写 0；旧代码自己也写着，每店每轮的上限挡不住这种清零（`services/maintenance_intents.py:982-986`）。新系统定的：一家店当天有两成以上在卖的没采到，这一轮按采集结果来的清零和删除先停，记进 `upkeep.holds`，进待办，人点“补采”或“照常做”；不到两成，照 6b 写 0。见 3.16 第 8 条。
- 配送天数没采到，不算超（`services/store_limits.py:201-207`）。渠道没采到、店没标渠道，不算不符（`services/store_targets.py:128`）。品相没采到，不算二手（`services/maintenance_intents.py:514`）。
- 已经是这个数的不再写。
- 门槛 5、最大库存、6a、6b，上架和维护用同一个函数（旧的在 `services/store_limits.py:127-153`），放在 `modules/shops`，不许各写一份。
- 只比、只写“维护仓库”那一个仓。别的仓不碰（`services/maintenance_intents.py:160`）。
- 仓库编号沃尔玛明确不认：整店不动，点名，不许退回默认仓。查不到但 30 天内认过：沿用。24 小时内核过的不重复核（`services/store_limits.py:258-343`）。
- **提醒**：旧系统没填“维护仓库”的店，库存写在默认仓。新系统每家店必须选一个仓。切换前要逐店确认现在有货的是哪个仓，选错会两个仓都有货或者卖空。

### 3.8 整店清零和跟卖铺货

1. “库存特殊要求”写 0 的店：把确实大于 0 的全写 0，这家店不改价、不跟亚马逊库存（`services/maintenance_intents.py:748-775`；`services/store_limits.py:156-176`）。0 要当真的 0，别当成空。
2. 跟卖的商品库存是 0 或不知道，写 10。不要求已发布，因为没库存本身会导致不发布；已停用、已归档的不碰（`services/maintenance_intents.py:788-840`）。10 是代码里的缺省，真正用的数来自环境变量 `MATCH_INVENTORY_QTY`（`services/maintenance_intents.py:788`），生产上可能改过。T 前 14 天抄下真值核对，见 [13-cutover.md](../13-cutover.md) 第一节。
3. 旧系统里手工把跟卖商品清零，第二天会被写回 10。新系统用 `want = 'stop'` 挡住。

### 3.9 按采集结果删除

三种来源，都只删货源是亚马逊的（`services/maintenance_intents.py:1159-1300`）：

1. **亚马逊没有了**：采集说找不到，或标题是占位文字。当天就删。
2. **采到的是别的款**：1 次就删；之后又正常采到过一次，就不删（`services/maintenance_intents.py:100,262-288`）。
3. **连续 15 天卖不了**（天数 `services/maintenance_intents.py:101`），四条都要满足（`services/maintenance_intents.py:317-395`）：
   - 15 天里没有一次“这家店卖得了”。
   - 至少一次明确卖不了：缺货、二手、或另一种渠道。
   - 第一次记录在 15 天前那个点往后 36 小时以内，最近一次在 3 天以内。中间断采的不算连续。
   - 只看采成功的记录。渠道、品相没采到，算“卖得了”，挡住删除。
   - 原因按二手、渠道不符、断货的次序只写一个。
4. 第 2、3 种只删沃尔玛说在营的店，没查过状态的当在营（`services/maintenance_intents.py:262-288,330-345`）；沃尔玛说暂停（SUSPENDED）的不做。第 1 种不看这个。
5. 店铺刚改“配送限制”，会马上把过去 15 天另一种渠道的都算成卖不了，可能成批删。改之前页面必须写明会删几个。
6. 标题像不像低于 70% 的删除，和标题自动更新，**都关着**（自动改标题 2026-09-05 停的），切换时照旧关（`services/maintenance_intents.py:398,416,439`）。要恢复，先满足旧代码里写着的两个条件（`services/maintenance_intents.py:434-437`）。改内容只有人能一件一件点。

### 3.10 按沃尔玛的下架原因删除

次序（`workflows/problem_scan.py:296-382`）：

1. 没有原因的：不动，哪怕它没发布。有原因的，不看发布状态，照下面走。
2. 这个商品有任何提交还在路上，或刚成功还没重新核对到：这轮不动（`workflows/problem_scan.py:139-163`）。
3. 把原因归类。原因**只由**“结束日期已过”和“店还没上线”组成：不删，等它恢复。混进任何别的原因就删（`services/error_taxonomy.py:229-242`）。
   **新系统加一种：正在审核。** 沃尔玛说“正在审核”的，不删、不拉黑，等 7 天再看；满 7 天还在审，交人看。7 天从 `listings.listing_changes` 里第一次见到这个原因算起。旧系统会当天删，写着“要预审批，我们正在审核”的还会永久拉黑，有商品这样没了（PR #165 的 `docs/backlog.md:567-571`）。做法：归类表里新加一个码“正在审核”，排在序号 7“要预审批或资质”前面，接住两种写法：上面那一句，和现在第 16 条里的 `currently under review`。这个码放进“不删”和“不拉黑”两份名单。第 16 条的 OTHER 不能整个放进去，业务决定、信任与安全也用它；只归成“审查中”而不改次序，也挡不住（PR #165 的 `docs/backlog.md:838-842`）。混进别的原因的照删。那些放出来重审，见 [review.md](./review.md)。
4. 最近一次停用或删除的回执，说这个商品早就不在了（5 个码）：不再删（`registry/resources.py:262-279`）。
5. 最近一次回执说不许删（2 个码，例如沃尔玛代发的商品）：不再删，交人（`registry/resources.py:280-290`）。
6. 上次删除没生效：不再自动删，交人。
7. 其余全删，不看发布状态，不看货源。不知道货源的商品照旧删，改价、改库存、按采集结果删除都不碰它们。不认识的原因也删，但要逐条报出来，进“看不懂的下架理由”。

第 4、5 条按“最近一次”的回执判，没有时间窗，也要算改码以前的旧码（`services/feed_track.py:331-357`）。

审核判不行但还在架的，一样删，过同样几道闸（`workflows/problem_scan.py:725-762`）。判拒的同一轮就删，不等第二天。审核那一步失败，这一轮不收判拒，不用昨天的结论。

正在换码的旧码不进这一步：沃尔玛改码生效要 15 分钟到 4 小时，这段时间旧码看起来像被下架，删掉就把刚换成功的码删了（`workflows/problem_scan.py:93-111`）。新系统看 `listings.listings.replaced_at`，写了的跳过。

### 3.11 归类表

18 条规则（序号 0 到 17）按次序匹配，命中第一条就停，原文照搬 `services/error_taxonomy.py:127-204`，不许改字。先去掉网页标记，再按“; ”拆开；含 `generated by ai` 的不拆。

| 次序 | 码 | 意思 | 自动删 | 永久拉黑 |
|---|---|---|---|---|
| 0 | CONTENT | AI 写的内容审查 | 删 | 否 |
| 1 | PT_WRONG | 类目选错 | 删 | 否 |
| 2 | PROHIBITED_FINAL | 禁售、不可申诉 | 删 | 是 |
| 3 | RECALL | 召回、安全警告 | 删 | 是 |
| 4 | FLAGGED | 沃尔玛内部标记，不给理由 | 删 | 是 |
| 5 | IP | 知识产权 | 删 | 是 |
| 6 | BRAND | 品牌未授权 | 删 | 是 |
| 7 | GATED | 要预审批或资质 | 删 | 是 |
| 8 | PRICE | 价格规则 | 删 | 否 |
| 9 | CONTENT | 内容、图片不合标准 | 删 | 否 |
| 10 | SPECIAL | 二手、预售等特殊计划 | 删 | 否 |
| 11 | INFO | 缺价格、缺运费设置 | 删 | 否 |
| 12 | SYSTEM | 沃尔玛系统错误 | 删 | 否 |
| 13 | STAGE | 店还没上线 | **不删** | 否 |
| 14 | EXPIRED | 结束日期已过 | **不删** | 否 |
| 15 | POLICY | 违反禁售政策 | 删 | 是 |
| 16 | OTHER | 业务决定、信任与安全、审查中 | 删。新系统把审查中拿出来，等 7 天 | 前两种是，审查中否 |
| 17 | OTHER | 不认识 | 删，并报警 | 否 |

- 一个商品几个原因时，主码按 `registry/resources.py` 的 `ERROR_CATEGORY_SEVERITY` 排；但删不删看**全部原因**，不看主码。
- “永久拉黑”写“是”的：ASIN 自动进黑名单；品牌只收知识产权、品牌未授权这两类的，进 `review.block_candidates`，人点了才拦（`services/blacklist.py:101-102、228`）。怎么收见 [review.md](./review.md)。
- 新系统在序号 7 前面加“正在审核”一条，并把第 16 条里的审查中挪过来，见 3.10 第 3 条。其余的字和次序不动。
- 同一家店“沃尔玛内部标记”满 20 个，当店铺风险报警（`workflows/problem_scan.py:569`）。
- 上架被拒的回执用同一套归类，错误码不能当判据：同一条政策散在 35 个码里。要看报错的字段和处罚句（PR #165，`services/feed_track.py` 的 `record_rejects`）。这条跟着 PR #165 合并后的版本搬。

### 3.12 错误码，各自怎么办

| 码 | 意思 | 怎么办 |
|---|---|---|
| `ERR_EXT_DATA_0101211` | SKU 绑死旧 UPC | 停用，等 24 小时，换新码新 UPC |
| `ERR_EXT_DATA_0101119` | UPC 被占用 | 归上架，码和 UPC 一起换 |
| `EXT_DATA_ERROR_56026862530206`、`EXT_DATA_ERROR_66547201695750` | 还在审核 | 等，不当失败重发 |
| `EXT_DATA_ERROR_71666506605865`、`EXT_DATA_ERROR_61696573580701`、`EXT_DATA_ERROR_61020366035308` | 政策禁止 | 永不再上 |
| `EXT_DATA_ERROR_07705958490105` | 内容不合格 | 人改文案，不自动重发 |
| `EXT_DATA_ERROR_01716105515970`、`EXT_DATA_ERROR_56516760015174`、`EXT_DATA_ERROR_60706056565050`、`EXT_DATA_ERROR_61685350666762`、`EXT_DATA_ERROR_60745664660159` | 商品早就不在了 | 不再删。最后一个**回执写成功也带着它**，所以要看码，不能只看成败 |
| `ERR_EXT_DATA_0101218`、`ERR_PDI_0004` | 不许删；停用报通用异常 | 不再自动做，交人 |
| `EXT_DATA_ERROR_50575703577001` | 超过店铺商品上限，整批退回 | 点名，等人改上限或腾位子 |

出处 `registry/resources.py:226-300`。不在表里的失败一律当临时的，下一轮重新算，不另建“临时错误”清单。

### 3.13 人工停用和删除

1. 停用能恢复，删除不能恢复，而且只能删自发货的（`workflows/product_clear.py:58-59` 和文件头）。
2. **旧表“动作”空着就是删除**（同上）。新系统必须明确选，空着不收。
3. 停用不作废 SKU，UPC 还占着（`workflows/product_clear.py` 文件头）。这一块里只有两种情况才作废：删除确认没了，和 SKU 锁死的停用满 24 小时。另外两种（UPC 撞库、换码）归上架，见 [listing.md](./listing.md)。
4. 旧系统每店每轮最多“下架限制”个，没填 300；超的留到下一轮（`workflows/product_clear.py:104-190,293`）。
5. 失败的不自动重试，人看过原因再点一次。
6. 一批一批记账。中间一批出错，不能丢掉前面已经交出去的（`workflows/product_clear.py:104-290`）。
7. 按清单批量的，有一条不对就整批不收：店没启用、商品不在、已经有没落定的停用或删除、清单里重复（`workflows/retire_push.py:59-140`）。
8. 成员做到预览，管理员点头才交。成员把商品定“不能上”、加进团队黑名单，命中在卖的，库存当场写 0；要不要从沃尔玛删掉，也等管理员点头，点头记在 `review.blocklist` 那一条上。没点头之前不写待删清单，每天的维护只保持库存是 0。
9. 停用过的能点“恢复在卖”，是单独一种动作，第 7 步加进 `submit.actions`。在店铺上改的是结束日期，同时把 `want` 改回要卖，不然当天的维护又把它停掉。旧系统没做过，小店里先真的试一个。

### 3.14 谁让谁

1. 次序固定：删除 > 停用 > 改库存 > 改标题 > 改价（`services/dispositions.py:105`）。
2. 同一轮里要删的，不再改价、改库存。
3. 旧系统只要有删除、停用建议没落定，不管交没交，改价改库存全停（`services/dispositions.py:465-471`）。
4. 新系统改一点：**已经发出去的删除、停用**，停改价和补库存，清零照放。**还在排队等名额的，和删除开关还没放行的**，先清零，改价照做。理由：新系统重新有每天上限，排队可能要几天。旧规则是，只要删除建议挂着，别的来源的改价改库存就领不走（`services/dispositions.py:460-471`），要删的商品连清零都不算（`services/maintenance_intents.py:1306-1370`），一个亚马逊已经没有的商品会带着旧价旧库存一直卖。切换那几天也靠这一条：先开改库存，删除晚几天才开，该删的先写成 0。
5. 这轮不再建议的，要撤掉旧建议并写真实原因。没核对到的店，旧建议不许撤成“商品恢复正常”（`services/dispositions.py:387-430`；`workflows/maintenance_scan.py:392-401`）。
6. 收上一轮的结论，必须在写这一轮之前。不然每天都要改的商品变成隔一天才改一次（`workflows/maintenance_scan.py:363-385`）。
7. 刚交过的同一个值，20 小时内不重交；仓库不同算不同的事（`services/maintenance_intents.py:652-672`）。
8. 维护建议超过 3 天没等到核对，放开（`services/dispositions.py:881-884`）。删除、停用卡住只点名，不放开（`services/dispositions.py:913`）。

### 3.15 每天最多删几个

1. 自动删除旧上限：删除和停用合计，每店 20 小时内 300 个，填了“下架限制”按它（`services/dispositions.py:118,606-656`）。
2. **这个上限从 2026-08-28 起关着，现在自动删除不封顶**（`workflows/problem_product_cleanup.py:70`）。
3. 人工停用删除那条还在用上限，和自动的各算各的。
4. 填 0 不是“一个都不删”，是当没填，按 300（`services/store_limits.py:24-47`）。
5. **新系统**：每家店每天删除最多 200、停用最多 100，换过去头一天各 50。人点的和自动的合在一起算。没填数，这两个动作开不了。按标准时间那天算，发出去那一刻扣。轮不到的先把库存写 0，第二天接着交。

### 3.16 哪些店不动

1. 没启用的、沃尔玛说已终止的，整店不动，没交的撤掉并写原因。暂停（SUSPENDED）的店：改价、改库存照做，按沃尔玛下架原因和审核判拒来的停用删除照做（`services/stores.py:166`；`services/kpi.py:98`）；按采集结果来的删除，采到别的款和连续 15 天卖不了两种不做，见 3.9 第 4 条。
2. 这家店这次没核对到，或比别的店落后 4 小时以上，整店不动，旧建议留着；落后 72 小时以上的照样不动，只是不再自动重跑，每天点名让人去修（`services/store_absence.py:38,45`）。
3. 判断不了新不新时：删除、停用全停；改价、改库存照做（`workflows/problem_product_cleanup.py:156-166`；`workflows/maintenance.py:320-335`）。新系统的“几点核对过”就在库里，不会出现判断不了。
4. 一家店出错不影响别的店；全部跑完再补一次；凭证失效的不补；失败超过 3 家且超过五分之一，当系统故障，不补（`services/store_retry.py:25-60`）。
5. 出错写成六类：凭证失效、代理无效、代理波动、沃尔玛返回的状态码、网络没通、其他（`services/store_retry.py:75`）。
6. 没成的店，整轮跑完再单独跑一遍；当天没成的超过 5 家就不跑，只点名（`cli.py:453-500`）。新系统一家店一条线，自己重试，不用等整轮。
7. 改价、改库存、停用、删除同时最多 24 家店（`services/stores.py:36`）；上架同时 8 家，见 [09-batches.md](../09-batches.md)。
8. **新系统**：一家店当天有两成以上在卖的没采到，这一轮按采集结果来的清零和删除先停，并提醒。停着的这一轮记在 `upkeep.holds`（第 7 步建）：没采到几个、一共几个、谁几点点了“照常做”。“没采到”是这一轮没有采成功的；采成功、确实没货的不算没采到。两成是新定的数，旧系统没有。这里说的是自动的，人点的不受影响，预览里提醒一句。和采集无关的自动动作（整店停售的清零、按沃尔玛下架原因和审核判拒的删除）这一轮照做，和采没采到无关。

## 4. 表

### 4.1 schema/ 里已有、直接用的

`listings.listings`、`listings.listing_changes`、`work.runs`、`work.run_items`、`submit.gate`、`submit.switches`、`submit.submissions`、`submit.submission_items`、`submit.submission_events`、`submit.pending_changes`、`submit.destroy_days`。后来补进去的：`submit.removals`、`submit.submission_errors`、`listings.listing_nodes`，见 4.4 节。平台的次数归店铺那一块：`shops.calls`、`shops.holds`，领次数用 `shops.take_call`。

### 4.2 旧规则里，schema/ 接得住的

| 旧规则 | schema/ 里靠什么 |
|---|---|
| 先记账再提交 | 批次只能从“准备提交”开始；离开时清单要齐、每个都占住 |
| 同样内容不重复交 | `submissions_same` 唯一 |
| 断网先查两遍、隔 30 秒、只补交一次、只许当场 | `submissions_guard` 里写死 |
| 没到期不能算“确认不了” | 同上 |
| 明确答复只写一次 | `receipt_once` |
| 每天上限 | `submit.destroy_days`，按标准时间那天，发出去那一刻扣 |
| 切换前没确认旧系统停了不能开 | `handed_over_at` |
| 恢复备份或切换以后，没核对完的店不能交 | `submit.gate.epoch` 和 `submit.switches.cleared_epoch`，后一个只有 `erp shop allow` 能填 |
| 最近一次停用、删除的回执是什么码 | `submission_items.error_code`、`raw_status` |
| “没给结论”不当失败 | `receipt` 里分开写：`accepted` 成功、`refused` 失败、`absent` 明细里没有它、`overdue` 超期没完成、`unrecognized` 状态不认识、`unreadable` 读不到；没拿到编号的写 `unconfirmed` |
| 一个商品只有一条没了结的停用或删除，“要人看”的不再自动删 | `removals_one_open` 唯一，“要人看”也占着位子 |

### 4.3 原来接不住的，现在补到哪

| 缺什么 | 不补会怎样 | 补法 | 现在 |
|---|---|---|---|
| 待删名单：来源、原因、人工待看、为什么撤 | `pending_changes` 落定就删行，查不到“为什么删它”，也存不下“别再自动删它” | 新表 `submit.removals` | schema/ 已补 |
| 逐条报错 | `receipt_note` 只有一句话，上架被拒归类要看全部字段 | 新表 `submit.submission_errors` | 已补 |
| 主错误码 | 3.10 节第 4、5 条要按码查最近一次停用、删除的回执 | `submit.submission_items` 加 `error_code`、`raw_status` | 已补 |
| “状态不认识”这一种结论 | 会被塞进别的结论里 | `receipt` 的取值加 `unrecognized` | 已补 |
| 分仓库存 | `listings.listings.stock` 只有一个数 | 新表 `listings.listing_nodes` | 已补 |
| 沃尔玛给的发布状态、生命周期、下架原因原文、归类、类目和编号 | 只有 `seen_state` 三种和一个 `problem`，删不删要看全部原因 | `listings.listings` 加 `source_kind`、`published`、`lifecycle`、`reasons`（原文）、`problem_codes`（全部归类）、`walmart_type`、`upc`、`gtin`、`wpid` | 已补 |
| 谁让交的 | 占位删掉以后，`submission_items` 上看不出 | 加 `set_by`、`run_id` | 已补 |
| 每轮“没改的原因各几个” | 旧系统靠日志。没有它，“运费没采到，3,000 个没改价”没人知道 | `work.runs` 加 `stats`（jsonb，几个数字） | 已补，叫 `stats` |
| 整店停售、沃尔玛商品上限 | 见 2.2 节 | `shops.shops` 加 `sell_off`（布尔，缺省关）、`setup_limit`（缺省 5,000） | 已补。[shops.md](./shops.md) 也这么定：两样都是一家店自己的事，放进几家店共用的规则里，改一次会停掉好几家 |
| 沃尔玛的货架类目、平台说的同款组号和同款属性 | 2.2 节那 17 列里这三列没处放 | 放进 `listings.listings.extra`（jsonb），只存、只在导出和详情页看，不拿来筛 | 已补 |
| “锁住”：人改过的价和库存，自动维护不碰 | `want` 只有“只看、在卖、停”三种，写成“只看”就分不出是谁、为什么锁的，断货删除也会跟着停 | `listings.listings` 加 `locked_at`、`locked_by`，两样一起填 | 已补 |
| 改库存的仓库 | 同一个数写到不同仓是两件事 | `want` 里带 `node`，算 `content_hash` 时带上 | 写在程序里，配测试 |
| 单个接口结局不明 | 单个改价没有编号，查列表查不到 | 隔 30 秒读回现在的值两遍。和要改的一样就记接受；到期还不一样就记“确认不了”，下一轮重算。不补交 | 写在程序里，配测试 |
| 401、403、408、429 | schema/ 不许记“被拒”，旧系统全当被拒 | 401 换一次令牌；429 当场退回“准备提交”，把“几点再来”写进 `shops.holds`；403 停这家店并点名；408 和 5xx 算不明 | 写在程序里，配测试 |

`pending_changes` 不改表，但装批时要多做一件事：同一个商品有删除或停用在路上，就不装改价和补库存。schema/ 允许两个动作各占一条，数据库不会拦，要写在装批那一处并配测试。

### 4.4 新表

前三张 schema/ 里已经有了，列名照它。这里写怎么用。

**`submit.removals` 待删清单**
- 一行：一个商品一次“该删”或“该停用”。
- 主要的列：
  - `team_id`、`shop_id`、`listing_id`；`action`：`retire` 停用，`delete` 删除。
  - `sources`（数组，几个来源累加）：`out_of_stock` 断货，`gone` 亚马逊没有了，`wrong_item` 采到别的款，`used` 二手，`channel` 渠道不符，`walmart_off` 沃尔玛下架，`review` 审核不过，`blocklist` 黑名单，`sku_locked` SKU 锁死，`returns` 高退货，`season` 过季，`low_traffic` 流量不好，`person` 人点的。每周下架计划确认后也进这张，来源写断货、高退货、过季、流量不好里的一种，`week` 写哪一周。
  - `reason`（给人看的一句）；`detail`（全部依据：原因代码、沃尔玛的全部原话、15 天观察的头尾和次数，了结时再写是凭店里核对还是凭平台回执）。
  - `state`：`planned` 计划，`ready` 等提交，`sent` 在路上，`gone` 确认没了，`no_effect` 没生效，`dropped` 撤了，`look` 要人看。`state_why` 写为什么。
  - `submission_id`、`month`、`sent_at`：在路上的必须三样都有，数据库会拦。`wait_until`：SKU 锁死等到几点。`made_by`、`made_at`、`settled_at`。
- 唯一：一个商品最多一条没了结的，“要人看”也算没了结。几个来源合成一条，来源累加。停用还没交时又要删除，改成删除。
- 删除没生效的怎么记（建议）：直接写 `look`，`state_why` 写“上次没删掉”。它占着位子，自动的不会再删一遍，人也看得到。人看过以后才写成 `no_effect` 了结，要再删就另起一条。3.10 第 6 条查的是最近一条是不是 `look` 或 `no_effect`。
- SKU 锁死的怎么走（建议）：停用已经生效、还没等满 24 小时的，状态留在 `sent`，`submit.judge` 不了结它，到点由 `removals.unlock` 了结。
- 谁写：`problems.scan`、`maintain.compute`、审核的黑名单动作、每周复盘确认、网页（人点的、撤销的）、`submit.*`。在路上的和它的结果只有后台能写。
- 多久清：不清。过季、流量不好的 90 天内不选回，跨季拦截，都要查它（见 [listing.md](./listing.md)）。
- 相连：`listing_id` 连 `listings.listings`；交的时候在 `submit.pending_changes` 占位，那一行要写对着什么（`about`，写法是 `listing:` 加编号），`submission_id` 加 `month` 连 `submit.submissions`；删除确认没了，同一个事务里调 `skus.retire_on_gone`，写 `listings.listings.dead_at`。

**`submit.submission_errors` 平台报错明细**
- 一行：一个商品的一条报错。整批退回的，`seq` 空着。
- 主要的列：`month`、`submission_id`、`seq`、`team_id`、`kind`、`code`、`field`、`note`。
- 谁写：`submit.poll`，只加不改。多久清：留 24 个月，和 `submission_items` 一起按月拿掉。建分区、拿分区的两个函数里都已经有它。
- 相连：`submission_id` 加 `month` 连 `submit.submissions`。

**`listings.listing_nodes` 分仓库存**
- 一行：一个商品在一个仓的可售数。
- 主要的列：`team_id`、`listing_id`、`node`、`stock`（空是没读到）、`changed_at`。哪家店从 `listing_id` 找。没变不写，几点读过看 `shops.shops.stock_checked_from`。
- 谁写：`listings.pull`。多久清：跟着商品，不清；仓没了就删那几行。
- 相连：`listing_id` 连 `listings.listings`；`node` 对应新仓现有的 `shops.ship_nodes`。`listings.listings.stock` 存维护仓那个数。

**还要的列**：`shops.ship_nodes` 归店铺那块（[shops.md](./shops.md)），要多存一列 `confirmed_at`，“沃尔玛最近一次认它是几点”，对应旧的 `ops.node_validations`。3.7 节的 24 小时和 30 天要用它。

## 5. 后台任务和触发

一家店一条线，不等别的店。每家店每天一次，一天里错开；轮到这家店，开一张“每日维护”单，按这个次序走：

1. `listings.pull`：核对在线商品和库存。
2. `submit.judge`：收上一轮，删掉的确认真没了，改的看生效没有。
3. 请采集重采这家店在卖的。采集那块做，采完回来叫我（[collect.md](./collect.md)）。
4. `recheck_on_sale`：审核重过一遍不花钱的关，记下判拒的（[review.md](./review.md)）。
5. `maintain.compute`：算价格、库存、清零、断货删除。
6. `problems.scan`：归类下架原因，收这一轮审核判拒的，写待删清单。
7. `submit.build`：装批。
8. `submit.send`：提交。
9. `submit.poll`：问结果。

第 4 步必须在第 6 步前面。旧系统也是这个次序，2026-08-22 专门定过：判拒的删除是第 6 步写进去的，排反了，当天判拒的要到第二天才删（`registry/schedule.py:175-178,196-207`；`workflows/problem_scan.py:725-762`）。哪一步没成怎么办：

- 第 1 步没成：这家店今天不删不改，旧系统也是前一步不成就不往下走（`registry/schedule.py:200-207`）。
- 第 3 步没采全：照样往下走，没采到的按 3.7 节 6b 和 3.16 第 8 条办。
- 第 4 步没成：照样往下走，只是第 6 步这一轮不收判拒。

旧系统一步等一步、全部店一起走，整条约 2 小时（`registry/schedule.py:196-207`）。

| 任务 | 什么时候 | 做什么 | 失败怎么办 |
|---|---|---|---|
| `listings.pull` | 每店 6 小时一次（新仓已有），加每天 06:00 一次、这家店每日维护开头一次，都是整店核对。06:00 那次一家店完整成功，接着叫日报的 `stats.pull`（[shops.md](./shops.md)）。旧系统是 06:40 先核对再出日报（`registry/schedule.py:143-155`） | 拉在线商品和分仓库存 | 隔几分钟补一次；还不行这家店今天不删不改，页面标红 |
| `submit.judge` | 每次 `listings.pull` 完整成功以后 | 判生效；确认没了的，同一个事务里调上架那块的 `skus.retire_on_gone`，作废 SKU、烧 UPC | 重做不会多写：判过的跳过 |
| `maintain.compute` | 这家店每日维护那一轮，采完、审核重过完；或人点“现在维护” | 3.6 到 3.9 | 重做会覆盖没交的，不会多 |
| `problems.scan` | `recheck_on_sale` 和 `maintain.compute` 都结束以后 | 3.10、3.11。审核那一步失败，这一轮不收判拒，不用昨天的结论 | 重做结果一样 |
| `submit.build` | 待交清单有新的；每分钟补看一次 | 先查总闸、开关、规则、在不在路上，再装批占位 | 整个事务退回，没占住的不算 |
| `submit.send` | 装好就叫；同店同接口一次一批 | 先过闸再领次数，再提交 | 见 3.1。**后台被杀后不许直接重发**，只能去查 |
| `submit.poll` | 每分钟看到点的。第一次：改价 5 分钟，其他 15 分钟；之后 1 小时、2 小时、每 4 小时；到期那一刻必问 | 收回执、写报错明细、放占位 | 读不到按 3.3 第 5 条 |
| `removals.unlock` | 每小时 | SKU 锁死满 24 小时的，作废旧码旧 UPC，请上架换新码重上。全系统只有这一个任务做，上架那块不另排 | 停用回执失败的不重试，交人 |
| `submit.watch` | 每 10 分钟 | 过期没结论的、删除卡住的、开关关着却堆着的，发通知 | 通知归 [shops.md](./shops.md) |

几条必须写死的：

1. 人点的排在自动的前面，且留了 2 次给人。
2. 价格和库存批次的 `good_until` 是装批后 4 小时；停用、删除是这家店在线商品核对完成后 4 小时。过了就作废重算。数字来自旧系统“落后 4 小时就不动”（`services/store_absence.py:38`）。
3. 新仓现在的 `schedule.rescue` 会把 60 秒没动静的任务重新排，写着“重做一遍不会多出数据”（新仓 `server/jobs/schedule.py`）。这对拉数据成立，对提交不成立。`submit.send` 被重新叫醒时，看到“正在发”只能改成“不明”再去查。
4. 每张维护单写清楚：改价几个、改库存几个、其中清零几个、要删几个、没改的按原因各几个。旧系统把清零数放在通知第一行，因为它是整店误清零唯一的人眼防线（`workflows/maintenance_scan.py:300-330`）。
5. 用采集结果有新旧要求（新加的，建议 36 小时，等所有者点头，见 [../20-decide.md](../20-decide.md)）：36 小时以前采的不拿来改价、不拿来补库存、不拿来清零，只点名。说的是这一轮没去采的；这一轮去采了却没采成的，照 3.7 节：不到两成写 0，到了两成先停。旧系统没有这个限制，最新一条不管多旧都用（`services/maintenance_intents.py:212-251`）。

## 6. 怎么做

小步 1 到 7 在第 7 步做，小步 8 在第 10 步做。

| 小步 | 做什么 | 靠什么 | 单独怎么看 |
|---|---|---|---|
| 1 | 把 4.3 节的表和列建进新仓；假沃尔玛会收提交、会回结果、会出 3.1 到 3.3 的各种错 | schema/ 的表先进新仓 | 跑测试 |
| 2 | 在线商品拉全：切片、报表补漏、分仓库存、缺席、归类原文 | 小步 1；店铺那块的仓库和在线商品报表 | 对真店只读拉，个数和旧系统比 |
| 3 | 维护只算不交：3.6 到 3.9，写进 `work.runs` 和 `work.run_items`，不写待交清单和待删清单。小步 4a 也一样 | 小步 2；采集块给报价和 15 天记录；规则块 | 和旧系统当天的建议逐条比 |
| 4a | 问题商品：归类、待删清单、要人看，只算不交。来源只有沃尔玛下架原因 | 小步 2 | 和旧系统当天的建议逐条比 |
| 4b | 待删清单接上审核判拒和黑名单 | 小步 4a；[review.md](./review.md) 第 6 节小步 6 的清单 | 同上 |
| 5 | 提交地基：装批、过闸、领次数、提交、查到没到、补交、收口 | 小步 1 | 只对假沃尔玛 |
| 6 | 收结果：问结果、报错明细、生效没有、作废 SKU、锁死换码 | 小步 5；`skus.retire_on_gone` 先写好；重新上架等第 8 步接上 | 只对假沃尔玛 |
| 7 | 页面：预览、五个批量按钮、有问题、要人看、提交开关、看不懂的下架理由、只算不交、现在维护 | 小步 3 到 6 | 所有者自己点一遍 |
| 8 | 搬状态的脚本和切换演练 | 全部 | 用旧库副本演练两次，个数全对。和全部数据一起练，见 [move.md](./move.md) |

小步 3 和 4a 可以同时做，小步 5 不用等它们。拆成 4a 和 4b，是因为审核收黑名单要用 4a 的归类，4b 又要用审核的名单，不拆就互相等。

## 7. 怎么算过关

这里写的是这一块写完时自己怎么验。切换前的正式对照是 28 天、最后 14 天连续全过，标准看 [13-cutover.md](../13-cutover.md) 第三节；几点能读真店看 [move.md](./move.md) 第 4 节。

**对真店（只读）**

1. 在线商品：每家店新旧两边的在架 SKU 逐个比，连续 7 天，差的都能说出是哪边几点拉的造成的。
2. 分仓库存：随机 200 个 SKU 两边同一小时内的数一样，或单查证明是卖掉了。

**新旧算出来的清单逐条比**

3. 输入用同一份：把旧库当天 13:00 那轮用的在线商品、采集结果、限额表搬一份到测试库，新算法算一遍。要用那条链一跑完（约 15:30）另补的那一轮差量，不能用凌晨那一轮：旧库的商品资料是原地改的，13:00 以后采集、审核、上架都会动它。
4. 旧的一边取 `ops.dispositions` 当天写的建议（店、SKU、动作、新值、原因码）。
5. 连续 7 天，全部店，改价、改库存、清零、断货删除、问题商品删除五类，**对不上且说不出原因的为 0**。
6. 新系统多出来的删除，**一条都不许有**。其余只许有这几种差别，每种单独计数：
   - 新商品不满 24 小时不改价；
   - 因为有删除在排队，旧系统没改、新系统改了的；
   - 有货但几件不知道的，旧系统写 999 或“最大库存”，新系统写“最大库存”或 10；
   - 36 小时以前采的不用（定了才算）；
   - 两成以上没采到，新系统停手、旧系统照清零照删的；
   - 沃尔玛说“正在审核”，旧系统当天删、新系统等 7 天的；
   - 每天上限造成的。对照时先把新系统的上限拿掉再比，这一种就不会出现；
   - 所有者后来改了主意、写进 [../20-decide.md](../20-decide.md) 的。

   售价不在里面：对照时新系统先用旧系统的浮点取整算，售价 0 差（旧的 `services/pricing.py` 用 `round`，新仓的 `rules.py:156` 用十进制，先统一成旧的）。
7. 归类：旧库近 90 天出现过的全部下架原因原文，新旧归类码、删不删，100% 一样，“正在审核”那一种除外。18 条规则每条至少配一句原文。

**假沃尔玛演练，每条都要自动测试**

8. 提交时断网，其实到了：不补交，账上只有一批。
9. 提交时断网，真没到：30 秒查两遍后补交一次，假平台只收到一批有效的。
10. 列表里有两批一样大的：不认错。查询也失败：不补交。
11. 提交到一半杀掉后台再启动：不重复交。
12. 汇总一直停在处理中、明细全成功：到期能收口。
13. 整批退回、明细缺一个、状态不认识、404：各落各的结论，后三种没有被当失败重做。
14. 回执成功、店里没变：进“要人看”，第二天不再自动删。
15. 回执写成功但带“早就不在了”的码：不再删。
16. 每天上限删除 200，待删 1,000：当天只交 200，其余 800 库存先写 0，第二天接着交。人点的 50 个和自动的合在一起算，不会超过 200。
17. 开关关着、总闸关着、没填上限、没确认旧系统已停：一个都发不出去，也不占次数。
18. 改价批次放 4 小时才轮到：作废重算，没有把旧价发出去。
19. 仓库编号沃尔玛不认：整店不动，没有写到别的仓。
20. 采集全挂一轮：没有因为没采到的清零和删除，有一条提醒；按沃尔玛下架原因和审核判拒的删除照做。没采到的正好不到两成：没采到的写 0，其余照常。
21. 数量空、写着有货的：写“最大库存”，没设写 10，没有一个被写成 0。
22. 审核判拒的，同一轮进待删清单；审核那一步失败，这一轮没有收判拒，也没有用昨天的结论。
23. “正在审核”的：第 1 天到第 7 天不删、不拉黑，满 7 天进“要人看”。
24. 正在换码的旧码：被沃尔玛报下架，没有进待删清单。
25. 一家店的一个动作没填 `handed_over_at`，或 `cleared_epoch` 不是现在的代次：交不出去。

**页面**

26. 勾 5,000 个改价，预览 2 秒内出来，写明会改几个、跳过几个、各是什么原因。没核实过这个速度，要在百万商品的测试库上量。

**规则不缺**

27. 第 2 节每一行、第 3 节每一条，都有对应的测试名或页面位置，列成一张表交给所有者。

## 8. 切换当天这一块要搬什么状态

停旧、搬、开新的时刻只看 [move.md](./move.md) 第 6 节和 [13-cutover.md](../13-cutover.md) 第六节。这里写这一块搬哪些状态、怎么对数。

**删除和停用不提前停**，照跑到切换前最后一次 13:00 那一轮。旧系统里只要有一条删除或停用的建议挂着，这个商品别的来源的改价、改库存就领不走（`services/dispositions.py:460-471`）；维护链判了要删的，连清零都不算（`services/maintenance_intents.py:1306-1370`）。先停删除，亚马逊已经没有的商品会带着旧库存一直卖。所以切换那天一定有没落定的停用（最长 48 小时）和删除（最长 72 小时），都要补记进新账本，不能丢，也不能重交。

补记有一个硬次序：先关总闸、代次加一，再补记，核对完一家店才填它的 `handed_over_at` 和 `cleared_epoch`。**一家店的一个动作一旦放行，这个动作就再也不能补记**，数据库会拦。

| 旧的 | 旧字段 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| 还没落定的批次 `ops.feed_log` | `status` 是 `pending`、`submitted` 的；`feed_id`、`post_started_at`、`updated_at`、`item_count`、`skus` | `submit.submissions` 加 `submission_items`、`pending_changes`。schema/ 只许走“恢复备份”那条路补记：用代次加一以前的那个数插“准备提交”，占住商品，改成“不明”、发送次数写 1，**同时写到期时间**；有编号的再改成“已发”，填编号。到期时间怎么算见表下 | 按店、按类型的批数、商品数两边一样；每一批都有到期时间；没有一批在补记时就已经过期超过 24 小时，有就逐条看，多半是起点取错了列 |
| 停用、删除已发、还没核对 `ops.dispositions` | `status = 'executing'`，`feed_id`、`executed_at` | `submit.removals`。**不能只看这一列状态**，逐条看三样再定，见表下 | 三类加起来等于 `executing` 的行数；“在路上”的个数等于补记的停用、删除个数 |
| 没交的建议 `ops.dispositions` | `status = 'suggested'` | **不搬**。新系统第一轮自己算。T 日核对时，从旧库最后一份副本导出一份旧系统没删成的名单（动作是删除、状态是“建议”），单独给人看，不进新库，也不拿它筛第一批删除 | 名单的行数和旧库数的一样；第一轮算出的和旧的比一遍 |
| 回执成功、还没确认真没了 `catalog.product_events` | `delete_feed_success` 之后没有 `delete_verified`、`delete_not_effective` | `submit.removals`，状态“在路上”，等下一次 `submit.judge` 核对。数据库要求“在路上”必须挂着一批提交，所以这几批也要补记：走到“已发”，照旧库的回执写结论，再收口。漏了这些，SKU 永远不会作废，UPC 永远占着 | 个数一样 |
| 删了没生效的 `catalog.product_events` | 最近一条是 `delete_not_effective`，之后没有重新出现 | `submit.removals`，状态“要人看” | 个数一样 |
| 最近一次停用、删除回执的码 `ops.feed_items` | 每个店加 SKU 最近一条 `error_code`，属于 3.12 那 7 个码的 | `submit.removals`：5 个“早就不在了”的记“确认没了”，2 个“不许删”的记“要人看”。漏了会每天重复删 | 按码、按店个数一样 |
| SKU 锁死等 24 小时 `listing.retire_cooldown` | `status` 是 `pending`、`failed`；`retired_at` | `submit.removals`，`wait_until = retired_at + 24 小时`；失败的“要人看”。停用已经有回执的，也照上一行补记一批 | 个数一样，在途应为 0 |
| 改码中途 `listing.sku_migrations` | `status` 是 `pending`、`stalled`、`double` | `publish.sku_moves`，归上架（[listing.md](./listing.md)）。我要求旧码的 `listings.listings.replaced_at` 写好，否则会删掉正在换码的旧码 | 上架那块核；在途应为 0 |
| 20 小时内交过的值 `ops.dedupe` | `scope = 'maintenance:submitted'` | `listings.listings.set_price_cents`、`set_stock`、`set_at` | 20 小时内的行数一样 |
| 今天已经删了几个 | `ops.dispositions.executed_at`，加人工那条当天提交的 | **不搬**。旧系统最后一次停用、删除在切换前一天，新系统换过去隔天以后才开这两样，不会算到一起。`submit.destroy_days` 只有触发器能写；补记在途的停用、删除时，数据库会自己把它们算进**切换当天**的名额，不影响后面几天 | 不用 |
| 在线商品 `catalog.walmart_items`、`catalog.item_node_inventory` | 全部，包括缺席的 | `listings.listings`、`listings.listing_nodes` | 按店、按状态个数一样 |
| 货源登记 `catalog.listing_sources` | `source_type`、`source_key`、`abandoned_*`、`replaced_by`、`replaces` | `listings.listings`（归上架那块搬，见 [listing.md](./listing.md)） | 按来源类型个数一样 |
| 卖还是不卖 | 旧系统没有这一栏 | `listings.listings.want` 缺省是“只看”，自动维护不会动它。补记完在途以后写：知道货源的写“在卖”，人工停用过的写“停”，不知道货源的留“只看”。漏了这一步，开了闸也什么都不动，断货的还在卖 | 每家店“在卖”里面货源是亚马逊、已发布、没缺席的个数，等于旧系统自动维护选得出来的个数（3.6 第 9 条）。小店不比。对不上的那家店不放行 |
| 归类记录 | 每个商品最近一次 `problem_categorized` | `listings.listings.problem_codes` | 有原因的商品都有归类 |
| 15 天观察 `catalog.snapshots` | 近 16 天，在卖商品 | `catalog.offer_obs`（归采集那块，见 [collect.md](./collect.md)）。没有它，断货删除要等 15 天才起作用，方向是安全的 | 近 16 天行数一样 |
| 上下架限额表 | 2.2 那 11 列 | 搬砖规则、店铺设置、提交开关。“下架限制”那一列不搬旧数，填新定的 | 每店每格对一遍，空格写清按几算 |
| 仓库核对记录 `ops.node_validations` | `store`、`node`、`validated_at` | `shops.ship_nodes.confirmed_at` | 每家店都有一个沃尔玛认的仓 |
| 商品停用删除表 | 没有提交编号的行 | `submit.removals`，来源“人点的”。空着动作的，先让人写清楚，不能替他当成删除 | 行数一样 |
| 按小时算的次数 `ops.rate_events` | 近 1 小时 | 不搬。停旧到开新隔 1 小时以上 | 不用 |
| 游标 `ops.cursors` 的 `maint_sheet`、`feed_effect:observed` | | 不搬 | 不用 |
| 旧的结果账 `ops.feed_items`、`ops.feed_effects`、`ops.feed_item_errors` | 历史 | `board.old_feeds`，只读，只为查得到。搬哪一段见 [move.md](./move.md) 第 2 节。旧库留 90 天，最后一次备份留 2 年 | 按月、按结论的个数一样 |
| 旧的报错归类 `audit.walmart_error_records`，和 `catalog.product_events` 里其余的 | 历史，整张报错表和全部旧事件 | `board.old_problems`、`board.old_events`，只读 | 总数一样 |

**到期时间从哪一刻算**：从旧系统真正交出去的那一刻，取 `coalesce(post_started_at, updated_at)`，**不许用 `created_at`**。同一份内容再交一次时，旧库重用原来那一行，`created_at` 可能是几个月前（`api/feeds.py:290-294`；`services/feed_track.py:228-229`）。用错了，期限早就过了，新系统第一次检查就收成“确认不了”、放开商品、再交一遍。起点加上 3.3 节那张期限表（`services/feed_track.py:70-78`）。没有编号的那几批也要写期限，不写数据库不收；按条数和 SKU 清单去平台反查，查到的写上编号，到期还查不到的收成“确认不了”。

**“正在做”的停用、删除分三类**：旧系统只有真跑一次 `problem_product_cleanup`，才回头把上一轮的结论写进这张表（`workflows/problem_product_cleanup.py:134-140`；`services/dispositions.py:697-716`）。它停了以后，状态就不准了。所以逐条看：

1. `ops.feed_items` 里这一条还没有结论的：在路上。跟着批次补记。
2. 回执已经有了，`catalog.product_events` 里还没有 `delete_verified` 或 `delete_not_effective` 的：等核对。也写“在路上”，按表里“回执成功、还没确认真没了”那一行办。
3. 已经有 `delete_verified` 的：确认没了。有 `delete_not_effective` 的：要人看。

**开的次序**：改库存先开，因为它包含清零，不开会超卖。该删、但删除还没放行的，也在这一步先写成 0（3.14 第 4 条）；只因为新规则才判“不能卖”、所有者又没看过的，不动。先用 13:30 接手以后新采的数，没赶上的才用切换前一晚 23:00 以后的，更早的一律不交，列出来。看一轮没问题，再开改价，然后停用，最后删除。停用和删除头一天每家店最多 50 个。没有“改文案”这一样：自动改标题旧系统就关着，新系统照样关着。每家店的每个动作单独放行：`handed_over_at` 写时间，`handed_over_by` 写人，`cleared_epoch` 写现在的代次，三样都要填。没写时间的打不开，代次不是现在这一代的交不出去，数据库会拦。

**退回去**：关总闸就全停。怎么退、带什么回去，看 [13-cutover.md](../13-cutover.md) 第七节和 [move.md](./move.md) 第 7 节。改价、改库存能退，旧系统下一轮按现在的值重算。**删掉的退不回来**，所以删除开得晚、头一天上限小。

这一块要带回去的，是旧系统防重复靠的三样，少一样都挡不住：

1. 在途的停用、删除，写回 `ops.dispositions`，状态“正在做”，带编号和真实的提交时刻。旧系统靠“同店同 SKU 同动作只能有一条没落定”挡重复删除（`refdata/schema.sql:1772-1774`）。维护链建议断货删除时不看在途，漏了这一样就会再删一遍。
2. 20 小时内交过的价格和库存，写回 `ops.dedupe`，范围 `maintenance:submitted`，指定了仓的键里带仓（`services/maintenance_intents.py:648-697`）。
3. 交过的批次，写回 `ops.feed_log` 和 `ops.feed_items`，时间写真实的提交时刻，不写灌回去的时刻。旧系统按整批内容的指纹认重复（`api/feeds.py:206-215`），换一批组合就认不出，所以不能只带这一样。

## 9. 要所有者定的

要所有者定的事在 [../20-decide.md](../20-decide.md) 的“到那一步再问你”和“想改你原来规则的”两张表里，先按一种做法往下做的小事在 [../14-defaults.md](../14-defaults.md)。本文里这三条在“想改你原来规则的”那张表里，到第 7 步之前所有者没说可以，就照旧系统做：两成没采到先停手（3.7、3.16 第 8 条）；36 小时以前采的不用（第 5 节）；“正在审核”的等 7 天（3.10 第 3 条）。
