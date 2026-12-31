# 旧系统盘点：上架和选品

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

这一份记旧系统怎么上架、发 SKU 和作废 SKU、管 UPC、拼同款、换 SKU、跟卖、占用品牌、把商品分到店、每周复盘、选品。每条流程写明在新系统里变成什么，每条规则写明在旧代码的哪一行。

主要给第 8 步用，做到那里照着搬。作废 SKU 和 SKU 锁死那几条，第 7 步就要用。第 8 节“搬什么”给第 10、11 步用。

先看第 1、2 节，知道有哪些东西、各去哪。写代码前逐条对第 3 节的规则。建表看第 4 节，验收照第 7 节。

出处和用词：
- 没写仓库名的 `文件:行号`，是旧仓库 `WalmartAPI-Contral`（main 52ac3d3）里的位置。`PR164 文件:行号` 是还没合并的 PR #164，`PR165` 同理。`采 文件:行号` 是采集器仓库 `amazon-scraper-v4`（main 8ee4bfb）。新仓库的代码只写文件名，不写行号。
- “技能”指 PR164 的 `.agents/skills/walmart-standard-selection/SKILL.md`。
- 四个词：“载荷”是交给沃尔玛的那份商品内容；“feed”是沃尔玛收的一批提交，有编号；“弃码”是一个 SKU 作废、以后不再用；“撞库”是要用的 UPC 已经被别人占了。
- PR #164 还在改。**切换前以它最后合并的版本为准，本文数字要重新核一遍。** PR #165 同理。
- schema/ 指 [../schema/](../schema/)，表名以 [../03-database.md](../03-database.md) 第十节为准。
- 页面的旧叫法对新名字：待上架页，现在叫“上新”；选品页，是“上新”里的“开这一周的选品”；店铺复盘页，在店铺页的“本周”；占用页，是规则页的“品牌和商品归哪家店”；店铺规则页，是规则页的“定价和维护”。
- “本块”指上架和选品这一块，在新系统里叫 `publish`。“规则那一块”已经并进店铺，写到“规则模块”的地方，就是 `shops`。归别的块的，看那一份：采集 [collect.md](./collect.md)；审核、黑名单、官方规范、大模型调用 [review.md](./review.md)；提交账、停用删除、在线商品同步 [upkeep.md](./upkeep.md)；店铺和店铺规则 [shops.md](./shops.md)；订单和退货 [orders.md](./orders.md)；搬数据和退回 [move.md](./move.md)。
- 第 6 节的“小步”是这一块自己的先后，和总方案的“第几步”不是一回事。

---

## 1. 做完能做什么

1. **待上架页**：看到每家店要上哪些货、走到哪一步、没上的一句话原因。顶上写 UPC 还剩几个、排队要几个。选一批点“上架”，先看预览（售价、数量、几个同款一组、哪些不上），确认后才交给沃尔玛。
2. **选品页**：每周填一次参数，上传卖家精灵导出的表格。系统自己采集、查供货、判能不能做、审核、分到店，最后给一份预览。你点确认，才写占用、排上架、排下架。
3. **店铺复盘页**：每周一次，每家店写清差在哪、本周先做什么、哪些在架的该下、每一款为什么。
4. **占用页**：查一个品牌或一个商品归哪家店、什么时候占的、怎么来的，能一处释放。
5. **改码、跟卖**这两件手动的事有自己的入口。改码做成能用，跟卖先留位置（见第 6 节末尾）。

---

## 2. 旧系统的每一样去哪

“切换前”一列和 [../12-coverage.md](../12-coverage.md) 的“换之前”是一个意思：**必须** = 切换那天没有它就漏事；**可以以后** = 切换后补也不伤店；**不要** = 不做，写了为什么。

这一块里面再分五小块，都在 `server/modules/publish/` 下面，后面写任务和函数都用它开头：

| 小块 | 管什么 |
|---|---|
| `skus` | SKU 登记、发码、弃码、UPC、同款组号、改码、停用后等 24 小时 |
| `upload` | 上架任务、闸、定价、载荷、交给提交账、收回执后的处置 |
| `placing` | 占用台账、分配引擎、释放 |
| `weekly` | 每周复盘、浏览量、过季、产出表、下架计划 |
| `selection` | 选品轮次、候选台账、供货检查、经营模式检查、预览、执行 |

平台那一层：报表、目录查询是另外的本事，在 `server/platforms/walmart/` 下面各放一个小文件夹（`reports/read.py`、`lookup/read.py`）；交上去放 `server/platforms/walmart/send.py`，只有提交那一块能引用。载荷和规范一致化是纯计算，放 `platforms/walmart/item_payload.py`。

### 2.1 工作流

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `list_new` | 每天 20:00 上架。领任务、过闸、定价、出载荷、领 UPC、按店打包提交 | `upload` 模块。后台任务 `upload.refresh`、`upload.prepare`、`upload.submit`。页面：待上架 | 必须 | `workflows/list_new.py:1-101`，`registry/schedule.py:239` |
| `match_listing` | 跟卖。拿 UPC 查沃尔玛目录，查到的挂上去 | `upload` 的另一种任务（`kind=match`）。页面：待上架里的“跟卖”筛选 | 可以以后。手动、对拍没做完、旧系统只许空跑 | `workflows/match_listing.py:109-114`，`registry/schedule.py:47-48`，`docs/plan.md:63` |
| `upc_sync` | 把飞书 UPC 池的新号收进库，状态写回去，报余量 | 不再要同步。待上架页顶上“加 UPC”，直接写 `listings.upcs` | 必须（换成页面） | `workflows/upc_sync.py:1-20` |
| `variant_probe` | 只读排查：一族同款为什么没拼成组 | 上架任务详情里的“为什么没成组”，三样都写：采到的维度、系统怎么对、这个类目允许什么 | 可以以后。预览里必须有退单品的原因，见规则 K8 | `workflows/variant_probe.py:1-26` |
| `sku_migrate` | 手动把旧 SKU 换成 12 位新码，一批一批看结果 | `skus.change_codes`。页面：店铺详情里的“换 SKU” | 过程和台账必须能接住，发新批可以以后 | `workflows/sku_migrate.py:222-259`，`registry/schedule.py:37-44` |
| `sku_locked_heal` | 手动。SKU 被旧 UPC 锁死的：停用旧的，等 24 小时，弃码，换新码新号重上 | 新系统自动做。写一条 `submit.removals`（来源 `sku_locked`，动作停用），满 24 小时由 [upkeep.md](./upkeep.md) 的 `removals.unlock` 调 `skus` 的换码函数，排重新上架。待上架页有“SKU 锁死”一组，看得到等到几点；停用没成、转给人的，有“换码重上”按钮 | 必须。它是四个弃码点之一 | `workflows/sku_locked_heal.py:1-45`，`registry/schedule.py:26` |
| `alloc_plan` 全库用法 | 从全部过审商品里挑，发给有缺口的店 | `placing.run`，范围选“全部过审的” | 必须（引擎只有一个，四种范围） | `PR164 workflows/alloc_plan.py:1-24` |
| `alloc_plan -p from_sheet=1` | 只分产品分配表上点名的商品 | 同一个引擎，范围选“点名的这一列”。商品库里多选也走它 | 必须 | `services/alloc_sheet.py:1-20` |
| `alloc_plan -p from_csv=` | 已经定好店的清单，只登记占用 | 同一个引擎，范围选“店和商品都定好了”。选品执行走它 | 必须 | `PR164 workflows/alloc_plan.py:1952` |
| `alloc_plan -p pool_csv=` | 只在给定的候选里分，带配额、已派工、保留、产出五份清单 | 同一个引擎，范围选“这一轮选品过审的”。五份清单改成直接读库 | 必须 | `PR164 workflows/alloc_plan.py:46-88` |
| `alloc_push` | 把分好的（店，商品）写进上架表 | 分配确认时，同一个事务里写占用、写上架任务。没有单独一步 | 必须（并进分配） | `workflows/alloc_push.py:22-45` |
| `alloc_audit` | 只读体检，六份清单：类目建议、渠道不符、店铺总览、同商品多店、同品牌多店、清库 | 占用页的“冲突”标签页，和复盘页的店铺总览 | 可以以后。只读，报告类 | `workflows/alloc_audit.py`，`docs/allocation_plan.md` |
| `alloc_products` | 只读：候选还剩多少、为什么少、分数分布 | 分配预览页顶上的“从多少减到多少” | 必须的只有预览里的漏斗。单独看分数分布可以以后 | `workflows/alloc_products.py` |
| `alloc_stores` | 只读：每店日均净额、单品日产出、缺口 | 店铺复盘里的几列 | 必须（分配配额要用这几个数） | `workflows/alloc_stores.py`，`services/store_perf.py:38-41` |
| `alloc_backfill` | 一次性：把在架商品回填成占用 | 搬家脚本的一步，不做成功能 | 不要。旧系统已回填过，占用台账从旧库搬一次就行 | `workflows/alloc_backfill.py:73-76` |
| `claim_audit` | 只读：哪些占用占着却已经卖不了，建议释放 | 占用页的“建议释放”标签页 | 可以以后 | `workflows/claim_audit.py` |
| `store_release` | 释放占用的唯一出口：整店、按品牌、按商品、按清单、已终止的店 | `placing.release`，占用页按钮，先预览再确认 | 必须。没有它占用只进不出 | `workflows/store_release.py:1-60` |
| `retire_push` | 把下架清单追加进停用删除表 | 下架计划确认时，直接写进待删清单 `submit.removals`，带上 `week`。没有单独一步 | 必须（并进下架计划） | `workflows/retire_push.py:20-40,70-98` |
| `store_review` | 每周：数据确认、逐店诊断、货位产出、下架计划、补货方向、找回清单 | `weekly.review`，页面：店铺复盘 | 必须（所有者每周在用） | `PR164 workflows/store_review.py:1-56` |
| `season_sync` | 每周：把亚马逊排名收成每款每周一行，统计哪些词在退潮 | `weekly.rank`，每周自动跑 | 必须。复盘和选品的“过季”都靠它 | `PR164 workflows/season_sync.py:1-24` |
| `traffic_sync` | 每周：向沃尔玛要每款近 60 天的浏览量 | `weekly.traffic`，每周自动跑 | 必须。没有它“流量不好”整类不判 | `PR164 workflows/traffic_sync.py:1-36` |

分配的几个手动参数都放在分配预览页，缺省值照旧代码：`days`，店铺经营水平看多少天，缺省 90；`sales_days`，商品销量看多少天，缺省 365；`as_of`，截止日；`cutoff`，淘汰线，全库分配固定 40，点名的和选品这一轮的缺省不设；`batch`，总量封顶，只在小步试跑时用（`workflows/alloc_plan.py:278-296,1279-1290`，`services/product_score.py:60,104`）。

### 2.2 旧代码里的积木

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `services/sku_codec.py` | 发码、弃码、组号、换码 | `skus` 模块，一个能力一个函数 | 必须 | `services/sku_codec.py:19-31` |
| `services/upc_pool.py` | 领号、标已用、回收、烧号 | `skus/upcs.py` | 必须 | `services/upc_pool.py:150-300` |
| `services/listing_sources.py` | 登记这个 SKU 是哪件货 | `listings.listings` 自己就是登记簿 | 必须 | `refdata/schema.sql:255` |
| `services/listing_sheet.py` | 上架表读写、回执归类、结果不明自愈 | `upload/results.py`。读写飞书的部分不要 | 必须 | `services/listing_sheet.py:577-870` |
| `services/amz_source.py` | 上架前取数、12 小时算新鲜、缺货怎么判 | `upload/gates.py`，数从 `catalog.offers` 取 | 必须 | `services/amz_source.py:31,34,71,240` |
| `services/pricing.py` | 定价 | 规则模块里的定价函数，维护和上架共用一个 | 必须 | `services/pricing.py:25-57` |
| `services/store_limits.py` | 每店上限、最大库存、发货仓 | 规则模块和店铺模块 | 必须 | `services/store_limits.py:50-201,210-487` |
| `services/store_targets.py` | 每店目标、类目准入、渠道、货期 | 规则模块 | 必须 | `services/store_targets.py:65-257` |
| `services/pt_spec.py` | 取某个商品类型的官方填写规范 | 归审核那一块。本块只读 | 必须 | `services/pt_spec.py:3,112` |
| `services/mp_mapper.py` | 载荷的硬约束 | `platforms/walmart/item_payload.py` | 必须 | `services/mp_mapper.py:1-58,829-925` |
| `services/mp_conform.py` | 按官方规范把载荷改对，十道工序 | 同上 | 必须 | `services/mp_conform.py:1-28` |
| `services/llm_cache.py` | 同样的输入不重复花钱问模型 | `review.ai_cache`，和审核共用一张 | 必须 | `workflows/list_new.py:607-658` |
| `services/variant_group.py` | 同款拼组 | `upload/variants.py` | 必须 | `services/variant_group.py:12-70,129,215` |
| `services/variant_remap.py` | 维度名对不上时换一个类目允许的 | `upload/variants.py` | 必须 | `services/variant_remap.py:71-72` |
| `services/variant_title.py` | 同组标题全一样时加上颜色尺码 | `upload/variants.py` | 必须 | `services/variant_title.py:29-75` |
| `services/risk_gate.py` | 禁售类型、黑名单品牌 | 归审核和黑名单那一块。本块调它 | 必须 | `workflows/list_new.py:1589-1827` |
| `services/match_feed.py` | 跟卖和改码共用的载荷 | `item_payload.py` 的第二个函数 | 改码要用，跟着改码走 | `services/match_feed.py:4,114` |
| `services/claims.py` | 占用台账 | `placing/claims.py` | 必须 | `services/claims.py:5-12` |
| `services/brand_key.py` | 品牌归一、占位词 | `placing/brand_key.py` | 必须 | `services/brand_key.py:29-62` |
| `services/alloc_survey.py` | 在架、销量、同商品多店归谁 | `placing/survey.py` | 必须 | `services/alloc_survey.py:23-30,566` |
| `services/alloc_groups.py` | 一个品牌捆成一组 | `placing/groups.py` | 必须 | `services/alloc_groups.py:47` |
| `services/alloc_engine.py` | 发牌 | `placing/engine.py`，纯函数 | 必须 | `services/alloc_engine.py:55-66` |
| `services/product_pool.py` | 哪些商品能进候选 | `placing/pool.py` | 必须 | `PR164 services/product_pool.py:29-52` |
| `services/product_score.py` | 打分和淘汰线 | `placing/score.py` | 必须 | `services/product_score.py:60-124` |
| `services/store_perf.py` | 店铺单品产出，小样本往中位数靠 | `placing/perf.py` | 必须 | `services/store_perf.py:38-41` |
| `services/alloc_sheet.py` | 产品分配表和几份清单的读写 | 不要。页面和库代替 | 不要 | `services/alloc_sheet.py:1-20` |
| `services/store_review.py` | 复盘的判定 | `weekly/judge.py` | 必须 | `PR164 services/store_review.py:77-86` |
| `services/season.py` | 过季 | `weekly/season.py` | 必须 | `PR164 services/season.py:58-93` |
| `services/item_traffic.py` | 两份浏览量报表接成 60 天 | `weekly/traffic.py` | 必须 | `PR164 services/item_traffic.py:32-109` |
| `services/listing_value.py` | 货位产出表和补货方向 | `weekly/yields.py` | 必须 | `PR164 services/listing_value.py:41-66` |
| `services/clear_sheet.py` | 停用删除表读写 | 归停用删除那一块。本块往 `submit.removals` 里写 | 必须 | `workflows/retire_push.py:20-40` |

### 2.3 飞书表

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 上架表 | 21 列。人贴店铺和 ASIN，机器回写结果 | `publish.list_tasks` 加待上架页 | 必须 | `registry/resources.py:715-745` |
| 跟卖表 | 11 列。人填 UPC、售价、重量、店铺 | 同一张 `publish.list_tasks`，`kind=match` | 跟着跟卖走 | `registry/resources.py:754` |
| 产品分配表 | 17 列。人只填 ASIN，机器写 16 列 | 分配预览页（贴一列 ASIN）加 `publish.alloc_lines` | 必须 | `registry/resources.py:778-808` |
| UPC池 | 6 列。人填号和放入日期 | `listings.upcs` 加“加 UPC” | 必须 | `registry/resources.py:1562` |
| 上下架限额表 | 每店一行，本块要读：四个倍率、上架限制、下架限制、目标销售额、目标订单、单店最大在线数、配送限制、类目 1/2/3、配送时长限制、维护仓库、商品上限、最大库存 | 规则页的“定价和维护”。规则归店铺那一块，缺的几项见第 4.9 节 | 必须 | `registry/resources.py:1590-1684` |
| 商品停用删除表 | 下架计划写进这里，15:00 执行 | 不再写表。写进 `submit.removals` | 必须（归停用删除那一块） | `registry/resources.py:683` |

### 2.4 接口

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 沃尔玛 `MP_ITEM` 提交 | 建新商品 | 提交账的 `action=list` | 必须 | `api/feeds.py:76-86`，`api/_client.py:287` |
| 沃尔玛 `MP_ITEM_MATCH` 提交 | 跟卖，和改码共用 | 提交账的 `action=match`（跟卖）和 `action=resku`（换码），schema/ 已补 | 跟着改码和跟卖走 | `api/feeds.py:84`，`api/_client.py:286` |
| 沃尔玛 `RETIRE_ITEM` 提交 | SKU 锁死时停用旧的 | 提交账的 `action=retire`，用停用删除那一块的 | 必须 | `api/_client.py:284` |
| 沃尔玛 `DELETE_ITEM` 提交 | 下架计划的执行 | 归停用删除那一块，本块只往待删清单里写 | 必须 | `api/_client.py:283` |
| 沃尔玛按 feed 编号查回执、按时间反查 | 收结果；没回音时去查到没到 | 归提交账那一块，本块要它的结果 | 必须 | `api/feeds.py:532-605,733` |
| 沃尔玛目录查询 `search_walmart_spec` | 跟卖前查目录有没有这件货 | `platforms/walmart/lookup/read.py` | 跟着跟卖走 | `api/items.py:305` |
| 沃尔玛单个 SKU 查询 | 改码定案时查旧码还在不在 | 同上 | 跟着改码走 | `workflows/sku_migrate.py:780` |
| 沃尔玛发货仓和 Partner ID 查询 | 上架写到哪个仓 | 归店铺那一块，本块读结果 | 必须 | `services/store_limits.py:343-487` |
| 沃尔玛 `LISTING_QUALITY` 报表 | 每款近 30 天浏览量 | `platforms/walmart/reports/read.py`。对照期自己不要报表，见 [move.md](./move.md) 第 4 节 | 必须 | `PR164 workflows/traffic_sync.py:10-20` |
| 采集器提交一批（`submit_batch`） | 上架前补采、选品采集 | `catalog.public.want()`，本系统内调用 | 必须 | `api/scraper.py:104-121` |
| 采集器插队（`prioritize`） | 上架前补采先采 | 同一个调用，用途写 `upload`，先后跟着用途走 | 必须 | `api/scraper.py:296-320` |
| 采集器问一批采完没有（`batch_status`） | 等采完 | 读 `collect.batches` 的状态 | 必须 | `api/scraper.py:334-339` |
| 采集器一批逐个结果（`export_batch_records`） | 选品逐款认账 | 读 `collect.batch_log` | 必须 | `api/scraper.py:441-470` |
| 采集器一批的失败原因（`batch_failures`） | 失败的每款重采一次 | 读 `collect.batch_log` 的原因 | 必须 | `api/scraper.py:352-369` |
| 采集器增量导出（`export_incremental`） | 商品资料入库，本块间接用 | 归采集那一块。采集结果直接写库以后不需要 | 不归本块 | `api/scraper.py:380-389` |
| 大模型接口 | 填类目字段、对维度、判经营模式 | 归审核那一块的模型调用层，本块按用途传参数 | 必须 | `workflows/list_new.py:607-658` |
| 卖家精灵网页 | 找新品。旧系统没接它的收费接口，在它的网页上导出表格 | 选品页“上传导出的表格”。去网页上导出那一步还是智能体或人做 | 必须（上传口） | 技能 `:637-742` |

### 2.5 人在表格上和电脑前做的事

| 旧的动作 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|
| 往上架表贴（店铺，ASIN） | 待上架页“加商品”：贴一列，选店，当场写哪些不在库、已在架、已排队 | 必须 | `services/listing_sheet.py:311` |
| 清掉「上架结果」让内容被拒的行重来 | 那一行的“改好了，再上一次” | 必须 | `workflows/list_new.py:95-98` |
| 删掉上架表里旧的行 | 不用删。做完的自动移出待上架页 | 不要 | `refdata/schema.sql:803-812` |
| 上架前看 `--dry-run` | 点“上架”先出预览，和真发走同一套判断 | 必须 | `workflows/list_new.py:4` |
| 只试 1 个（`limit=1`）、只上一家店（`store=X`） | 预览里勾哪几个就上哪几个 | 必须 | `workflows/list_new.py:1847,1863` |
| 缺数据时不等采集（`gap_wait=0`） | 预览页“不等，用现有的数” | 可以以后 | `workflows/list_new.py:1851` |
| “不是有效字段”的失败行再给一轮（`requeue_invalid_field=1`） | 不要。那是一次性善后。以后用“改好了，再上一次” | 不要 | `workflows/list_new.py:862-889` |
| 检查规范对不对得上（`check_spec=1`） | 归审核那一块的规范更新页 | 不归本块 | `workflows/list_new.py:1433` |
| 往 UPC 池贴号 | 待上架页“加 UPC” | 必须 | [../06-products.md](../06-products.md) 的 UPC 一节 |
| 改限额表一格 | 店铺规则页 | 必须 | `registry/resources.py:1590-1684` |
| 整店停止分货（单店最大在线数填 0） | 店铺规则“这家店不接新货” | 必须 | `services/store_targets.py:237-254` |
| 释放一个品牌、一个商品、一家店 | 占用页“释放” | 必须 | `workflows/store_release.py:135-141` |
| 每周回答选品参数 | 选品页开新一周时的一张表，默认填上次的 | 必须 | 技能 `:609-636` |
| 看 Excel 预览，说“执行这一份” | 上架名单和下架计划各一份预览，各自确认。也能下载 Excel | 必须 | 技能 `:1030-1092` |
| 对某几行说不要 | 预览里去掉勾选，只执行勾上的 | 必须 | 技能 `:1058-1092` |
| 回答“待核”的款能不能做 | 选品页“待核”标签页：能做、不能做、写原因 | 必须 | 技能 `:813-858` |

### 2.6 选品技能十一段

| 旧的 | 它做什么 | 新系统里是什么 | 谁跑 | 切换前 |
|---|---|---|---|---|
| A 盘点 | 上周没做完的、哪些店参与、各店空位 | `selection.open_week` | 系统 | 必须 |
| B 经营分析和三分类 | 每周只做一次，出下架计划 | `weekly.review` | 系统 | 必须 |
| C 缺口和初选量 | 本周每店要补几个，这一轮要找多少 | `selection.open_round` | 系统 | 必须 |
| D1 数据库里现成的候选 | 180 天卖过的、高产又过审的 | `selection.pick_known` | 系统 | 必须 |
| D2 卖家精灵导出 | 按类目组和评论阶梯一层一层导 | 页面给出“下一层导什么条件、多少行”，人或智能体去导，回来上传 | 智能体或人 | 必须（上传和分层计划） |
| D3 采集前去掉已有的 | 已在架、已排队、流量不好刚下的 | `selection.pick_known` 同一步 | 系统 | 必须 |
| E 采集入库 | 2,000 个一批，逐款认账，失败重采一次 | `selection.collect` 调采集那一块，建的批次 `purpose` 写 `selection` | 系统 | 必须 |
| F1 供货检查 | 价格、库存、货期这些硬条件 | `selection.check_supply` | 系统 | 必须 |
| F2 经营模式检查 | 类目标准先查表，再由模型逐款看 | `selection.check_fit`，拿不准的进“待核” | 系统调模型，人看待核 | 必须 |
| G 审核 | 只在低谷跑，大块切开 | 归审核那一块，本块把这一轮的商品排进 `review.review_queue` | 系统 | 必须 |
| H 预览分配 | 用分配引擎空跑一遍 | `selection.preview` | 系统 | 必须 |
| I 交付 | Excel 预览 | 选品预览页，另给下载 | 系统 | 必须 |
| J 执行 | 占用、上架、下架三样写进去 | `selection.execute`。上架和下架是两份预览，上架成员就能确认，下架只给管理员确认 | 人点确认，系统做 | 必须 |
| K 回报 | 执行后上了几个、没上的为什么 | 选品页“上周结果” | 系统 | 必须 |

出处：技能 `:272-287`（环节总表）、`:235-270`（台账状态和对账）、`:374-1109`（各段细则）。

### 2.7 和别的块的接口

| 旧的 | 归谁 | 本块给它什么，本块要它什么 |
|---|---|---|
| `feed_poll` 里回写上架结果、结果不明自愈、撞库处置三段 | 收回执归提交账那一块；处置归本块 | 要：每个 SKU 的平台原话、错误码、正文、落定时间。给：处置函数 `upload.on_receipt()` |
| `audit_sheet`（18:10 审核上架表） | 商品库审核 | 给：要审的商品清单。要：结论、类目（PT）、规则版本，和“现在能不能上”那一个函数（见 A2） |
| `product_clear`、`problem_product_cleanup` | 停用删除 | 给：下架计划确认后，写进 `submit.removals` 的（店，SKU，动作，原因）。要：`submit.judge` 判定“确认没了”时，在同一个事务里调本块的 `skus.retire_on_gone` |
| `catalog_sync` | 在线商品同步 | 要：在架、消失、状态。弃码和改码定案都看它 |
| `spec_split`、`pt_spec_sync`、`pt_census` | 商品库审核 | 要：`review.walmart_specs`。上架第三道闸靠它 |
| `risk_sync`、`blacklist_push` | 黑名单 | 要：`review.blocklist` 里商品、品牌、商品类型三种。给：平台因政策或侵权拒掉的，ASIN 自动加，品牌进“待过目”（见 H8） |

---

## 3. 必须照搬的业务规则

### A. 领任务和重试

| 编号 | 规则 | 出处 |
|---|---|---|
| A1 | 每天先后不能乱：商品线 13:00，黑名单 15:00，审核 18:10，上架 20:00。谁提前谁就拿昨天的数据判今天。新系统不靠钟点：前一件做完就喊一声，后一件听到才做 | `registry/schedule.py:50-51` |
| A2 | 三样都满足才上：审核通过；规则版本是现在这版；审核以后资料没变过。只调审核那一块给的那个函数，不自己判。没过的写“审核没过”，版本旧或资料变了的写“等重审”，以后过了自动续上，不当成结束 | `workflows/list_new.py:1874-1910`。旧系统只看“通过”两个字，后两条是新定的，见 [review.md](./review.md) 第 3 节 |
| A3 | “已上架”和“结果不明”的都不再交。沃尔玛可能已经收下，重交就是同店两份 | `workflows/list_new.py:20-22` |
| A4 | 平台明确说失败的，最多自动上 3 次。按（店，商品）数，只数最近一次弃码以后的 | `workflows/list_new.py:823-859` |
| A5 | 政策违禁：永远不再上，不进重试。内容被拒：不自动重试，等人改好文案 | `services/listing_sheet.py:588-599` |
| A6 | SKU 锁死的，上架这条不碰，走“停用、冷却、换码”那条 | `workflows/list_new.py:23-26` |
| A7 | 超过当天额度的，不写成结束，明天自动续上 | `workflows/list_new.py:30-33` |

### B. 逐店的闸，照这个顺序

| 编号 | 规则 | 出处 |
|---|---|---|
| B1 | 店铺凭证不全，整店跳过 | `workflows/list_new.py:1613-1616` |
| B2 | 店铺状态不是在营，整店暂停，逐个写原因。没有状态记录的当在营 | `workflows/list_new.py:29,1617-1625` |
| B3 | 沃尔玛商品类型没有官方规范，不上 | `workflows/list_new.py:34` |
| B4 | 类型在禁售名单里，不上 | `workflows/list_new.py:34,1589-1678` |
| B5 | 本店已经在架，不上。**只看同一家店**，别的店在卖不拦 | `workflows/list_new.py:35-38` |
| B6 | 本店刚停用过的，冷却满 24 小时才上 | `workflows/list_new.py:1589-1678`，`services/sku_codec.py:109` |
| B7 | 商品在黑名单里，不上。只看黑名单，**不看以前删过没有** | `workflows/list_new.py:38-42` |
| B8 | 以前不明原因消失过的，只在摘要里提醒，不拦 | `workflows/list_new.py:43` |
| B9 | **上架时不再查产品占用和品牌占用**（所有者 2026-11-25 定）。归属只在分配那一步把关 | `workflows/list_new.py:44-47`，`docs/plan.md:82-98` |

### C. 逐款的闸，照这个顺序

| 编号 | 规则 | 出处 |
|---|---|---|
| C1 | 上架前先刷新：12 小时内没采过的，插队去采，最多等 20 分钟。到点用现有的数上，采集失败不挡上架 | `workflows/list_new.py:48-56,526-583,1851`，`services/amz_source.py:240` |
| C2 | 库里完全没有这件货的数据：不上，明天再看，不写成结束 | `workflows/list_new.py:1681-1827` |
| C3 | 定制品不上 | 同上 |
| C4 | 库存三种情况：有数字用数字；没数字但写着有货，写本店“最大库存”，没设写 10；有没有货也不知道的不上。旧代码这一格写 10（环境变量 `AMZ_IN_STOCK_QTY` 能改，生产上改没改没核实），可是旧采集器遇到这种情况填的是 999，所以这条路基本走不到 | `services/amz_source.py:71`，`workflows/list_new.py:1723-1737`，采 `worker/parser.py:1207,1224` |
| C5 | 亚马逊库存少于 5 件不上 | `services/amz_source.py:31` |
| C6 | 上架数量 = 亚马逊库存和本店“最大库存”里小的那个。没填就用亚马逊的数。上架和改库存只用一个换算函数，放店铺那一块 | `services/store_limits.py:127` |
| C7 | 品牌和制造商两个字段都查黑名单 | `workflows/list_new.py:60-61` |
| C8 | 不知道是 FBA 还是 FBM，不定价，不上 | `workflows/list_new.py:1681-1827` |
| C9 | 店铺标了只做一种渠道，就只上那一种。没标等于不限 | `workflows/list_new.py:62-64` |
| C10 | 运费没采到，不定价，不上。不当成免运费 | `workflows/list_new.py:1681-1827` |
| C11 | 配送天数超过本店上限，不上。没填按 7 天。天数没采到不算超 | `services/amz_source.py:34`，`services/store_limits.py:50-72,201` |
| C12 | 图片、标题、描述不够，不上 | `services/mp_mapper.py:281` |
| C13 | PR165：文案里写了“不含 PFAS”这类说法的不上；载荷改完再整份扫一遍 | `PR165 workflows/list_new.py:61-62,676-679,1750-1756` |
| C14 | 每日上架上限在所有闸**之后**才切。没填或读不到按 999。已用数按团队设的时区的一天算 | `workflows/list_new.py:30-33,471,1990-1999` |

### D. 定价

| 编号 | 规则 | 出处 |
|---|---|---|
| D1 | 到手成本 = 单价 + 运费 | `services/pricing.py:25-57` |
| D2 | 四段：FBA 0 到 30、30 到 1000；FBM 15 到 80、80 到 1000 | `services/pricing.py:25-37` |
| D3 | 每店每段一个倍率。段外一律 300%。段内没填倍率的不上 | `services/pricing.py:25`，`workflows/list_new.py:65-66` |
| D4 | 正好在交界上的，算前一段 | `services/pricing.py:40-57`，新系统同口径，见新仓 `rules.py` 的 `check` |

### E. 载荷里固定的东西

| 编号 | 规则 | 出处 |
|---|---|---|
| E1 | 品牌一律写 Unbranded | `services/mp_mapper.py:33` |
| E2 | 原产国写死一个，照旧仓库；备货 1 天；不必单独发货写 No | `services/mp_mapper.py:34-36` |
| E3 | 结束日期 2028-12-31T00:00:00Z。只写日期会被拒 | `services/mp_mapper.py:32` |
| E4 | 证书类一律答“没有”：认证类型、NRTL、加州 65、书面保修、需要组装。同时删掉证书编号和保修文字。填了会要文件，必拒 | `services/mp_mapper.py:39-57` |
| E5 | 标题最多 199 字，少于 10 字不上；描述截到 3,997 字；卖点最多 7 条，每条 497 字；制造商 60 字 | `services/mp_mapper.py:18-19`，`workflows/list_new.py:756` |
| E6 | 第 1 张是主图，第 2 到 9 张是副图。副图不够这个类型的最低张数，整个字段不写 | `services/mp_mapper.py:22,101` |
| E7 | 重量只认磅、盎司、克、公斤。读不出或超过 11 磅的写 1 磅，照上，单独计数 | `services/mp_mapper.py:667-679,765-811` |
| E8 | 所有数字最多 2 位小数 | `api/feeds.py:89` |
| E9 | 库存数量是一个整数，不带单位；商品编号是一个对象，不是数组；价格是一个数 | `services/mp_mapper.py:8-12,863-880` |
| E10 | 发货仓：店里填了仓就写那个仓，仓号查不出来就整店跳过，**不许改用默认仓**。没填的店写默认仓 | `workflows/list_new.py:2085-2105`，`services/store_limits.py:258-261,364,487` |
| E11 | 永远不发亚马逊编号。模型把它填进“外部商品编号”也要丢掉 | `services/mp_mapper.py:839-845` |
| E12 | 载荷里永远不许出现 `SkuUpdate`。出现一次，普通上架就变成改码，而且不报错 | `services/mp_mapper.py:829-836,880-889` |
| E13 | PR165：文案清洗（材质冒充词、叫买家去亚马逊的话、PFAS 披露字段填 None） | `PR165 services/listing_copy.py:58-199`，`PR165 workflows/list_new.py:628,666` |

### F. 按官方规范改对，和模型填字段

| 编号 | 规则 | 出处 |
|---|---|---|
| F1 | 十道工序，次序不能换：补条件必填，补必填，改类型，改枚举，再补一次条件必填和变体三件套，删规范外的字段，修数组元素，清州限制，删空的，删太短的数组，两位小数，最后检查必填。**检查不过就不交**，不花 UPC，不花额度 | `services/mp_conform.py:7-21` |
| F2 | 模型只管“把采到的属性填到哪个字段”，不改写文案 | `services/mp_mapper.py:220-229` |
| F3 | 问模型分三级省钱：输入完全一样的用旧答案；同一商品同一类型、字段签名一样、标题规格一致的用旧答案；都没有才问 | `workflows/list_new.py:607-658` |
| F4 | 同时最多问 128 个 | `workflows/list_new.py:1852` |

### G. 提交

| 编号 | 规则 | 出处 |
|---|---|---|
| G1 | 三段：先把载荷全部做好（用假 UPC 000000000000），通过的才领真 UPC，领完按店打成一包交 | `workflows/list_new.py:67-75,663` |
| G2 | 一包最多 2,000 个、24 MB。跟卖和停用一包 1,000 个 | `api/feeds.py:76-86` |
| G3 | 每家店每小时：上架 8 次（官方 10），跟卖和改码 15 次（官方 20），停用 6 次，删除 6 次 | `api/_client.py:283-287` |
| G4 | 旧系统同时交的店最多 24 家，起跑错开 0 到 800 毫秒。遇到限流或服务器错误，降成 16、12、8、4，只降不升。新系统上架同时只传 8 家（[../09-batches.md](../09-batches.md)），起跑照样错开，遇到限流降成 4 | `workflows/list_new.py:145-158` |
| G5 | 三种结局。交上去了：UPC 记已用。明确拒收：UPC 退回来。没回音：**不重交，UPC 不退** | `workflows/list_new.py:88-94,267` |
| G6 | 没回音的先反查，查不到隔 30 秒再查一次，两次都没有才算没到 | `api/feeds.py:51,733` |
| G7 | 一家店出错不影响别的店。失败的店最后再试一遍 | `workflows/list_new.py:2262-2304`，`CLAUDE.md` 店维失败标准 |
| G8 | 店里商品数加这一包超过沃尔玛给这家店的商品上限，**整包被拒，一个都进不去** | `registry/resources.py:1660-1670` |

### H. 收回执

| 编号 | 规则 | 出处 |
|---|---|---|
| H1 | 建品 24 小时、停用 48 小时、删除 72 小时没给结论的，写“超期没结论”。不算失败，不重试，UPC 不退 | `workflows/feed_poll.py:41-48`，`services/listing_sheet.py:604-608` |
| H2 | “成功”也可能带错误码，先看码再看状态 | `services/listing_sheet.py:583-584` |
| H3 | 次序（PR165 之后）：政策拒，SKU 锁死，还在审，内容拒，成功，失败。政策拒靠读正文判，不靠码 | `services/listing_sheet.py:586-603`，`PR165 services/listing_sheet.py:577-616` |
| H4 | “还在审核”的两个码看着像错误，不是失败，接着等 | `registry/resources.py:228-248` |
| H5 | UPC 被别人占用（`ERR_EXT_DATA_0101119`）：码和 UPC 一起换。不能推断“沃尔玛已经有这件货” | `services/listing_sheet.py:614-645` |
| H6 | SKU 锁死（`ERR_EXT_DATA_0101211`）：不先停用就换 UPC 重发，还是失败 | `workflows/sku_locked_heal.py:11-13` |
| H7 | 结果不明的行，只认两样证据：系统自己上架那次的回执，或在线商品里看到了它。“没看到”永远不能推出“没上架” | `services/listing_sheet.py:693-722` |
| H8 | 平台因政策或侵权拒掉的，ASIN 自动进黑名单；品牌只收知识产权、品牌未授权这两类的，写进 `review.block_candidates` 等人过目，人点了才拦。整包被拒、改码失败的都不进。旧系统是品牌也直接拦 | `PR165 services/feed_track.py:602-620` |
| H9 | 平台的原话要存下来给人看，光有数字码没法修 | `workflows/feed_poll.py:22-26` |

### I. 发码和弃码

| 编号 | 规则 | 出处 |
|---|---|---|
| I1 | 12 位：第 1 位是来源字母，后 11 位随机。字母表 30 个：数字 2 到 9，加去掉 I、L、O、U 的大写字母 | `services/sku_codec.py:80-82` |
| I2 | 哪种货源用哪个字母、变体组号用哪个，照旧仓库逐个搬，这里不抄 | `registry/resources.py:141-150` |
| I3 | 撞码就重新随机，连撞 5 次报错 | `services/sku_codec.py:83` |
| I4 | 同店同货源已经有活着的码，就用那个，不发新的 | `services/sku_codec.py:291-340` |
| I5 | **弃码点一**：删除，而且在线商品同步**亲眼看到**没了。只有回执成功不算 | `services/sku_codec.py:19-31` |
| I6 | **弃码点二**：SKU 锁死，停用回执成功，再等满 24 小时 | `services/sku_codec.py:19-31,109` |
| I7 | **弃码点三**：UPC 撞库，码和 UPC 一起换 | 同上 |
| I8 | **弃码点四**：改码，看到新码在架、旧码没了，旧码作废 | 同上 |
| I9 | 另有一种不算弃码点：改码失败时，那个从没上过平台的新码作废 | `services/sku_codec.py:122-128` |
| I10 | 除了这四点，停用、暂停、下架都不弃码 | `services/sku_codec.py:19-31` |
| I11 | 弃了的码，订单、回执、事件照样认得它是哪件货 | `services/sku_codec.py:33-37` |
| I12 | 出身不明的 SKU：凡是靠采集数据做的自动动作（采不到了、断货满天数、采到别的款、改价、改库存）都不碰它。沃尔玛给了下架原因的、审核判拒的、人点的，照常处理 | `refdata/schema.sql:245-248,255-259`，`workflows/problem_scan.py:104-111`，`docs/conventions.md` 第九节 |

### J. UPC

| 编号 | 规则 | 出处 |
|---|---|---|
| J1 | 12 位数字，不足的前面补 0。第一位只许 0、1、6、7、8、9。2、3、4、5 开头的沃尔玛不收 | `services/upc_pool.py:30,51-60` |
| J2 | 先进先用。同店同货已经领过的号，接着用那个 | `services/upc_pool.py:150-205` |
| J3 | 领号和占住要在一个事务里，两个后台同时领不会领到同一个 | `services/upc_pool.py:150-205` |
| J4 | 只有三种情况退回池里：提交前就没做成、反查两次确认没到、明确拒收。结果不明的永远不退 | `services/upc_pool.py:288-306` |
| J5 | 弃码时号也作废，原因分三种：删除（`deleted`）、锁死（`locked`）、撞库（`conflict`）。改码不作废号 | `services/sku_codec.py:145-149` |
| J6 | 号不够时，有几个号上几个，剩下的写“UPC 不够”，明天续 | `workflows/list_new.py:2213` |

### K. 同款拼组

| 编号 | 规则 | 出处 |
|---|---|---|
| K1 | 能上几个拼几个，只看本店；店里已有这一族的组号就沿用；一族最多 20 个，超过的按单品上 | `services/variant_group.py:12-21,39` |
| K2 | 一族多大，按亚马逊上真实的个数算，不按这次上几个算 | `services/variant_group.py:12-21` |
| K3 | 组号是 G 开头的 12 位随机码，一家店一族一个，**发出去永远不变，永远不删** | `services/sku_codec.py:350-435` |
| K4 | 用来认“是不是一族”的键只在库里查，**永远不发出去**（它是亚马逊编号） | `services/variant_group.py:129` |
| K5 | 旧系统早年 `vg_` 开头的组号原样保留，不改成新格式 | `CLAUDE.md` 变体组号，`refdata/schema.sql:382` |
| K6 | 单品也占一个组号 | `services/variant_group.py:12-21` |
| K7 | 同组标题全一样时，尾巴加“ - 颜色, 尺码”，总长 199 以内 | `services/variant_title.py:29-75` |
| K8 | 拼不成组的按单品上，写明原因，六种：没有变体属性、太多、维度对不上、没有组号、大家都一样、两个完全相同 | `services/variant_group.py:215`，`workflows/list_new.py:1106,1305,1369` |
| K9 | 变体三样要么都给要么都不给，给一半会被拒；每组只有一个主款 | `services/mp_conform.py:13`，`workflows/list_new.py:1369` |

### L. 改码（换 SKU）

| 编号 | 规则 | 出处 |
|---|---|---|
| L1 | 走 `MP_ITEM_MATCH`，同一个 GTIN、新 SKU、替换模式。没带的字段会被清空，所以价格、库存、重量都要带 | `registry/schedule.py:42-43`，`services/match_feed.py:114` |
| L2 | 只改亚马逊来源的 | `workflows/sku_migrate.py:222` |
| L3 | 节奏：全公司还没成过一次，只发 1 个；成过不到 10 个，发 10 个；成过 10 个以上，默认 10，可调 | `workflows/sku_migrate.py:246,1104-1160` |
| L4 | 一家店上一批没定案，不发下一批 | 同上 |
| L5 | 发之前五样都要满足：店在营、在线商品是新的、没有在途的删除停用、没有在走锁死冷却的、没有自己在途的批 | `workflows/sku_migrate.py:617-635` |
| L6 | 新旧两行同时在店里会占两个名额，所以余量 = 商品上限（没填 5,000）减在架数 | `workflows/sku_migrate.py:1104-1160`，`services/store_limits.py:88-105` |
| L7 | 定案看在线商品：新码在架、旧码没了，算成；两个码都在架，但沃尔玛内部编号（wpid）一样、旧码单独查是 404 的，也算成；新码没出现、回执是失败，算没成，新码作废（I9）；两个都真的在架，记双挂（L8）。在线商品是新的、过了 24 小时还没看到新码的，或者 72 小时还定不下来的，转人工，**不自动退回** | `workflows/sku_migrate.py:223-229,716-726` |
| L8 | 两个码都真的在卖（双挂）的，挂着等人处理，不挡后面的，不重交 | `refdata/schema.sql:803-812` |

### M. 跟卖

| 编号 | 规则 | 出处 |
|---|---|---|
| M1 | 查目录三种结果：能跟卖、要完整建品、目录里没有 | `workflows/match_listing.py` |
| M2 | 人填了 SKU 就用人的，没填才由系统发码，开头用哪个字母照旧仓库，键是 GTIN | 同上 |
| M3 | 全新品，重量没填按 1 磅，不带库存，库存由维护那条补 | `services/match_feed.py:4,114` |
| M4 | 商品黑名单和类目风控两道闸照过 | `workflows/match_listing.py` |

### N. 占用

| 编号 | 规则 | 出处 |
|---|---|---|
| N1 | 两种占用：一个品牌归一家店，一个商品归一家店。同一个键同时只有一条有效 | `refdata/schema.sql:596-610` |
| N2 | 释放只有人来做。店暂停、商品下架、店终止，**都不自动释放** | `services/claims.py:5-12` |
| N3 | 释放过的行永远不删 | 同上 |
| N4 | 占位的品牌名（generic、无品牌这一类）不占品牌；品牌是占位词就用制造商；两个都是占位词就不占 | `services/brand_key.py:29-62` |
| N5 | 占位词表不能和黑名单共用。黑名单里 generic、oem 要照样命中 | `services/brand_key.py:29-62` |
| N6 | 有几家规划外的店不参加占用，也不接分货（环境变量 `ALLOC_EXCLUDE_STORES` 可改），但渠道、价格、库存规则照样管 | `services/alloc_survey.py:23-30`，`registry/resources.py:51-63` |
| N7 | 整店释放时，默认顺手把那家店的在线商品标成不在架，可以关掉 | `workflows/store_release.py:140` |

### O. 分配

| 编号 | 规则 | 出处 |
|---|---|---|
| O1 | 候选要同时满足：美国站、审核通过、有标题、类型已知、能归到大类、有一次有效采集且邮编没错 | `PR164 services/product_pool.py:29-52` |
| O2 | 硬闸：价格或运费空、库存不知道、库存少于 5，不进 | `services/product_score.py:305` |
| O3 | 分数 = 口碑（最多 60）+ 销量（最多 40）- 罚分。口碑里评分占六成（3.0 到 4.8），评论占四成（1,000 条满） | `services/product_score.py:79-110` |
| O4 | 罚分：7 天到 30 天的配送最多扣 15；退货 30% 扣满 20；不明消失 3 次以上扣到 15 | `services/product_score.py:89-124` |
| O5 | 低于 40 分不分。人点名的和选品这一轮的不看这条线 | `services/product_score.py:60` |
| O6 | 同一品牌捆成一组，整组给一家店。组分 = 七成平均 + 三成最高 | `services/alloc_groups.py:47` |
| O7 | 四道店铺闸，照次序：品牌已归别家、类目不准入、货期超、渠道不符 | `services/alloc_engine.py:66` |
| O8 | 类目三列都空等于不限。商品归不到大类的，有限制的店不收 | `services/store_targets.py:152-204` |
| O9 | 货期没填按 7 天；商品货期没采到，**分配不收**（上架放行，两边方向不同，都对） | `services/store_targets.py:206-234` |
| O10 | 渠道没填：分配不给它自由流的货；上架和维护当不限 | `registry/resources.py:1615-1620` |
| O11 | 单店最大在线数：0 是不接货；空是没填，点名，不当 0 | `services/store_targets.py:237-254` |
| O12 | 每店配额 = 剩余容量和（缺口除以单品日产出，向上取整）里小的那个 | `PR164 workflows/alloc_plan.py:279` |
| O13 | 单品日产出：在售不满 14 天的店用全公司中位数；满 14 天按 天数 ÷（天数 + 14）逐渐相信自己 | `services/store_perf.py:38-41` |
| O14 | 分 10 片轮着发，最多 20 轮，让好货摊开。同样的输入一定同样的结果，不用随机，不用模型 | `services/alloc_engine.py:55-59` |
| O15 | 已经排队没上的、在途的，要先从容量里扣掉 | `PR164 workflows/alloc_plan.py:219,265` |
| O16 | 第二份预览要带上第一份的分法，已经分好的不乱换店 | `PR164 services/alloc_engine.py:293-304` |
| O17 | 每一款必须有结果：分到哪家店，或者没分到的原因（固定词表 17 种，另有“原因待查”）。原因不许空 | `PR164 workflows/alloc_plan.py:154-161`，技能 `:268,:993-1013` |
| O18 | 同一商品多店在卖要定归属时，次序：这件货谁卖得多、这家店这个大类谁卖得多、谁整体卖得多、谁在线多、店名 | `services/alloc_survey.py:566` |
| O19 | 清单里只要有一个不在库或没审过的，整份拒绝 | `PR164 workflows/alloc_plan.py:194` |

### P. 每周复盘和下架计划

| 编号 | 规则 | 出处 |
|---|---|---|
| P1 | 参与的店：启用、不是规划外、店铺状态和支付状态都在营、有效目标大于 0。没算的店要点名写原因 | `PR164 workflows/store_review.py:83-109` |
| P2 | 有效目标 = 单店最大在线数和商品上限里小的那个。有一个是 0 或空，本周不参与 | `PR164 workflows/store_review.py:88-106` |
| P3 | 判定从上往下，第一条命中就停：已排队，断货，高退货，过季，流量不好，近 180 天卖过的留，不满 60 天的再看，其余留 | `PR164 docs/store_review.md:29-43`，`PR164 services/store_review.py:82-86` |
| P4 | 断货：至少 3 个采集日没货，头尾跨 7 天，最新一次还没货，而且最新一次在近 3 天内 | `PR164 services/store_review.py:74-77` |
| P5 | 高退货：成熟销量满 10 件，实物退货率超过 30% | `PR164 services/store_review.py:78-79` |
| P6 | 流量不好：真正能卖满 60 天，近 180 天没有一家店卖过，近 60 天浏览 0 次（次数可调）。旧系统库存是 0 的也照判；新系统先按不判做，让断货那一条管，见 [../14-defaults.md](../14-defaults.md) | `PR164 docs/store_review.md:29-43,237-238`，`PR164 workflows/store_review.py:9` |
| P7 | 一周最多下 = 每日上限 × 7。旧系统是“下架限制”那一格，没填按每天 300，填 0 也会变成 300。新系统删除每天 200、停用每天 100，分开算，人点的和自动的合在一起。一个都不想下，就把这家店这个动作的开关关掉，上限那一列不收 0 | `PR164 workflows/store_review.py:107`，`services/dispositions.py:118` |
| P8 | 额度不够时的先后：已排队、断货、高退货先，过季第二（排名掉得多的先），流量不好最后（没人看的先，能卖得久的先）。轮不到的写“排到下周” | `PR164 docs/store_review.md:56-83` |
| P9 | **流量不好判出来的全下，不管补不补得上**（所有者 2026-12-30 定） | `PR164 workflows/store_review.py:13-15` |
| P10 | “60 天没单”“货位产出低”不能单独当下架理由。预计月销售额只排先后，不许加起来当钱 | `PR164 docs/store_review.md:56-83`，`PR164 workflows/store_review.py:72-74` |
| P11 | 因“流量不好”要下的，执行前再查一次订单：近 180 天有一家店卖出过，就撤销，不下 | 技能 `:1058-1085` J5 |
| P12 | 停用腾不出商品上限的名额，只有删除才腾 | `PR164 docs/store_review.md:291-294` |
| P13 | 空位 = 两个数里小的：单店最大在线数减在线减排队在途；商品上限减目录总数减还没进目录的 | `PR164 docs/store_review.md:291-294`，技能 `:526-546` |
| P14 | 数据先过关再判：目录和订单 36 小时内同步过；近 30 天至少 25 天有日报；丢了离开日期的不超过 20%；近 14 天采过的至少 80%；三样齐的至少 85%；上两周有排名的至少 50% | `PR164 services/store_review.py:699-705` |
| P15 | 突然没单：照别的店的走势该有 5 单而一单没有，排在最前面 | `PR164 services/store_review.py:68-69` |
| P16 | 计划一周只定一次，后面几轮不重排。自动撤销只有两种：断货的款这周又被选到，保留在原店；P11 那种又卖出去的。别的要撤由人点 | 技能 `:500,:519` |

### Q. 过季

| 编号 | 规则 | 出处 |
|---|---|---|
| Q1 | 只看亚马逊排名，不认节日名字。一周是周一到周日，按团队设的时区，只算过完的整周 | `PR164 workflows/season_sync.py:14-17` |
| Q2 | 大跌：排名变成守住过 4 周的最好水平的 3 倍 | `PR164 services/season.py:58-61` |
| Q3 | 退潮词：带这个词的货至少 30 款，大跌占比的 95% 下限到 50%，而且是全部货平均的 3 倍。记 26 周 | `PR164 services/season.py:62-75` |
| Q4 | 还在本大类前 10% 的、近 14 天还有店卖出的，不算过季 | `PR164 services/season.py:76-79` |
| Q5 | 还没上的货，五种情况先不上：这一类刚过季、自己也掉了、以前有排名现在没有、排名是退潮前采的、当过季下掉还没到下一季开卖前 8 周 | `PR164 services/season.py:84-88` |
| Q6 | 当过季下掉的，最短拦 13 周，到下一季开卖前 8 周才放 | `PR164 services/season.py:80-81` |
| Q7 | 只认完整、邮编对、当时有货的采集。没货时排名自己会掉 | `PR164 services/season.py:97-109` |
| Q8 | 上周和上上周没收到排名，整类不判过季，写明 | `PR164 workflows/season_sync.py:19-24` |
| Q9 | 所有者 2026-12-30 又定了季节日历：收尾前 4 周起不上，到下一季开卖前 8 周；下架从严。**PR164 的代码里还没有。** 日历是数据，不进公开仓库 | 没核实，以 PR164 最后合并为准 |

### R. 浏览量

| 编号 | 规则 | 出处 |
|---|---|---|
| R1 | 每店两份报表，最近一天的和往前 30 天的，接成 60 天。先要远的那份 | `PR164 workflows/traffic_sync.py:10-14` |
| R2 | 两份缺一份，这家店这周不判流量。**空白不当 0** | `PR164 services/item_traffic.py:58-78` |
| R3 | 8 天以前的不用。近 60 天能卖不到 45 天的店不判。开店不满 60 天的不取 | `PR164 services/item_traffic.py:32`，`PR164 docs/store_review.md:239-240` |
| R4 | 两份之间隔多久没证实。按一小时等过，第二份仍被限流。照沃尔玛回的恢复时间再来，不硬试 | `PR164 docs/store_review.md:233-236` |
| R5 | 03:00 到 05:00 不开跑，会抢走 05:00 商品编号那份报表的额度 | `PR164 workflows/traffic_sync.py:21-22` |
| R6 | 因流量不好下掉的，90 天内不再选回来 | 技能 `:743-760` |

### S. 产出表和补货方向

| 编号 | 规则 | 出处 |
|---|---|---|
| S1 | 格子 = 亚马逊类目 × 采购价带。价带 7 段，断点 5、10、15、20、30、40 | `PR164 services/listing_value.py:41-43` |
| S2 | 在架少于 800 款的类目并进“其他”；上架不满 14 天的不算；少于 100 款或 5 单的格子不给方向 | `PR164 services/listing_value.py:46-66` |
| S3 | 方向四档：相当于全公司平均的 0.6 倍以下不再补，1.0 以下少补，1.5 以下照常，以上多补 | `PR164 services/listing_value.py:59-61` |
| S4 | 每周拿 30、60、90 天前的数据回测。没过，这周方向全写“本周不用” | `PR164 services/listing_value.py:62-65` |

### T. 选品

| 编号 | 规则 | 出处 |
|---|---|---|
| T1 | 只有两种结束：缺口补到 0，或准许的查询范围全部走完。每一轮都交一份累计预览，不等确认就接着下一轮 | 技能 `:298-303,:1017-1030` |
| T2 | 每周从头开始。基线和下架计划每周只做一次 | 技能 `:272-287` |
| T3 | 这一轮要找多少 = 剩余缺口 × max(3, 本周累计找到 ÷ 本周累计能分)。缺口店 3 家以内或缺口不到 5% 时，改用（缺口 ÷ 命中率 × 1.2） | 技能 `:547-588` |
| T4 | 参数每周问一次，默认：价格 0 到 40，FBA，月销量至少 20，评分至少 4，上架近 1 年，变体数 1 | 技能 `:209,:609-636` |
| T5 | 一次最多导 2,000 行，19:00 到次日 08:00 是 3,000 行，一天 50 次。**超过前 N 行网页不报错，只丢掉后面的**，所以文件行数要等于页面写的结果数 | 技能 `:626,:722-723` |
| T6 | 按类目组 × 评论阶段分层，从月销量高的往低导，一层装到上限的九成到满。两次查询隔 3 秒以上 | 技能 `:637-742` |
| T7 | 先采完、对完账，才开审。没有审核结论的不进预览 | 技能 `:288-296,:861` |
| T8 | 采集 2,000 个一批，每款最多重采 1 次。一批 3 小时或 60 分钟没动静算卡住 | 技能 `:761-798` |
| T9 | 供货硬条件：单价大于 0 且不超过 40，FBA，库存至少 5 且有确切数字，运费知道，7 天内到，邮编对，不高退货，不过季 | 技能 `:803-811` |
| T10 | 经营模式先查类目标准（最长路径前缀匹配）：不选、有条件、可选。没有规则的归待核 | 技能 `:834` |
| T11 | 有一份“不做”的清单，照旧技能逐条搬，这里不抄。**拿不准归待核，不许猜** | 技能 `:836-858` |
| T12 | 结论缓存的键 = 商品 + 内容指纹 + 规则版本。待核的不沿用 | 技能 `:825` |
| T13 | 审核只在低谷跑。高峰是工作日 9 到 12 点、14 到 18 点。一块最多 8,000，第一块 300 测速，避开 12:40 和 17:50 前后 | 技能 `:878-898` |
| T14 | 审核没结论的，满 24 小时只重审 1 次 | 技能 `:247,:933` |
| T15 | 预览用的采集数据要在 24 小时内 | 技能 `:949-959` |
| T16 | 六条对账恒等式，一条不成立就停下来查 | 技能 `:261-270` |
| T17 | 只有所有者确认的那一份预览才写。选品不释放任何占用 | 技能 `:1058-1092` |
| T18 | 同一（店，SKU）的下架只写一次，只算一次空位。还没真删掉的，不预支它的空位 | 技能 `:270,:1070` |
| T19 | 点了确认，执行前再核一遍：在架、待上架、在途、占用、黑名单、有效目标都按此刻的数；审核不是现在这版规则的拿掉；采集超过 24 小时的重采重查。拿掉的逐行写原因。空位不够时，排在前面的先放，超出的留给下一份预览 | 技能 `:1064-1072` |

---

## 4. 表

schema/ 里已经有、本块直接用的：`listings.listings`、`listings.variant_groups`、`listings.upcs`、`submit.removals`、`submit.pending_changes`、`submit.submissions`、`submit.submission_items`、`submit.submission_errors`、`work.runs`、`work.run_items`、`catalog.products`、`catalog.offers`、`catalog.offer_obs`、`collect.batches`、`collect.batch_log`。往后两张账本表里写一行，都要写对着什么（`about`，写法是 `listing:` 加编号）。下面这些表 schema/ 里还没有，做到第 8 步再建。

### 4.1 `publish.list_tasks` 上架任务（代替上架表和跟卖表）

- 一行：一家店要上的一件货。
- 主要的列：`id`、`team_id`、`shop_id`、`kind`（haul 搬砖，match 跟卖）、`product_id` 或 `own_key`（跟卖填 GTIN）、`from_kind` 和 `from_id`（人贴的、分配单、换码重上）、`stage`、`reason_code`、`reason`、`tries`、`next_try_at`、`listing_id`、`upc`、`review_version`、`price_cents`、`cost_cents`、`stock`、`node`、`payload_hash`、`by_whom`、`created_at`、`closed_at`。
- `stage` 九种：等审核（没审过的、版本旧要重审的都在这里，靠 `reason_code` 分）、能上、被拦（写原因，明天再看）、准备中、在路上、结果不明、已在架、失败可再试、停下等人。
- 唯一：同店同货只能有一条没结束的。
- 谁写：人加、分配确认时加；`upload` 后台改。
- 连到：`listings.listings`（发了码才有 `listing_id`），`catalog.products`。
- 多久清：结束以后留 12 个月。

**为什么不直接用 `listings.listings` 当待上架**：登记簿永不删，而且发了码才有行。等审核、被拦的货一天可能有很多，有些永远上不了。先占一行会把永不删的表撑大，还会白发码。旧系统也是过了全部闸才发码（`workflows/list_new.py:666-820`）。[../06-products.md](../06-products.md) 已照这样写。

### 4.2 占用和分配

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `publish.claims` | 一个品牌或一个商品归一家店 | `team_id`、`kind`（brand、product）、`claim_key`、`shop_id`、当时的类型和审核版本、`source`、`claimed_at`、`released_at`、`released_by`、`released_reason` | 分配确认、人释放 | 永不删 | `shops.shops`；分配行 |
| `publish.alloc_plans` | 一次分配（一份预览或一次执行） | `team_id`、`run_id`、`scope`（全部、点名、定店、选品轮）、`previous_id`、`input_hash`、看多少天销量、截止日、淘汰线、`state`（预览、已执行、被替代、作废）、`stats` | `placing.run` | 12 个月 | `work.runs`、`publish.selection_rounds` |
| `publish.alloc_shops` | 一次分配里一家店当时的条件 | 配额、容量、在线、排队在途、目标、单品产出、渠道、类目、货期、这次分到几个 | `placing.run` | 跟着上一张 | `publish.alloc_plans` |
| `publish.alloc_lines` | 一次分配里一件货的结果，每件恰好一行 | `product_id`、`shop_id`（没分到为空）、`score`、`penalty`、`penalty_why`（罚分原因）、`flow`（流别：自由流、定向流、未分配）、`why_code` 和 `why`（未分配原因）、`super_category`（五大类）、`category`（26 类）、`gross_cents`（窗口销售额，毛额，算的那一刻记下）、`was_online`（当时在不在线）、`brand_key`、`picked`（人勾没勾） | `placing.run`，人改 `picked` | 6 个月 | `catalog.products`、`publish.list_tasks` |

旧的产品分配表有 17 列（`registry/resources.py:778-808`），人就是看着这些列决定要不要改分配。评分、评论数、配送方式、配送天数、落地价这五列不存，页面从 `catalog.product_signals` 和 `catalog.offers` 现读，页面上写明是“现在的数”。

`publish.claims` 的唯一约束：同一团队、同一 `kind`、同一 `claim_key`，没释放的只能有一条。占位品牌词由数据库挡住写不进去。

### 4.3 每周复盘

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `publish.weekly_reviews` | 一个团队一周一次复盘 | `week`、`as_of`、每项数据检查的结果、方向回测过没过、`state` | `weekly.review` | 24 个月 | `work.runs` |
| `publish.weekly_shops` | 一周里一家店的诊断 | 达成率拆开的五个数、短板、走势、停售几天、空位、要补几个、没参与的原因 | 同上 | 24 个月 | 上一张 |
| `publish.weekly_yields` | 一周里一个（类目，价带）格子 | 款数、单数、系数、方向 | 同上 | 24 个月 | 上一张 |
| `publish.weekly_items` | 一周里一个在架商品的判定 | `listing_id`、处置、计划走到哪（计划、排到下周、撤了、已确认）、撤的原因、依据、浏览量两段、断货几天、退货率、过季依据、排先后的数 | 同上，人改撤不撤 | 按月分区，留 7 个月 | `listings.listings`、`submit.removals` |
| `listings.listing_traffic` | 一个在架商品在某一天看到的近 30 天浏览量 | `listing_id`、`seen_day`、`views`（空就是空，不是 0） | `weekly.traffic` | 6 个月 | `listings.listings` |
| `catalog.rank_weekly` | 一个商品一周的亚马逊排名 | `product_id`、`week`、`rank`、`category`、`days`、`family_key` | `weekly.rank` | 104 周 | `catalog.products` |
| `publish.season_terms` | 一个词一周的统计 | `week`、`term`、款数、大跌几款 | `weekly.rank` | 永久留，很小 | 无 |
| `publish.season_dates` | 一个季节词哪天收尾 | `term`、`year`、`ends_on`、来源 | 人上传 | 永久留 | 无。做不做，看 PR #164 最后合并什么 |

下架计划不另建表。还没确认的，就是 `publish.weekly_items` 里处置为“下架”的行。人确认以后写进 `submit.removals`（schema/ 已有，怎么走到底见 [upkeep.md](./upkeep.md)），填 `week`，`sources` 用 `out_of_stock`（断货）、`returns`（高退货）、`season`（过季）、`low_traffic`（流量不好）。已经在 `submit.removals` 里没了结的，就是 P3 说的“已排队”，只算空位，不再写。

`submit.removals` 用代码写原因，不再像旧系统那样靠“过季”“流量不好”这几个字回头认（`PR164 services/store_review.py:80-83`）。这张表不清：过季的跨季拦截（Q6）、流量不好 90 天内不选回（R6），都要查它。

### 4.4 选品

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `publish.selection_weeks` | 一个团队一周的选品 | `week`、参数、参数是谁几点定的、基线缺口、怎么结束的 | 人开，系统写 | 24 个月 | `publish.weekly_reviews` |
| `publish.selection_rounds` | 一周里的一轮 | `n`、要找多少、找到多少、走到哪一段、预览是哪一份 | 系统 | 24 个月 | 上一张、`publish.alloc_plans` |
| `publish.selection_layers` | 卖家精灵一层查询 | 类目组、阶段、条件、页面写的结果数、文件行数、文件存哪、`state`（待导、已上传、行数不对） | 系统给计划，人或智能体上传 | 24 个月 | 上一张。文件放数据文件夹，按编号存，和 `collect.files` 一样 |
| `publish.selection_items` | 一周里一件候选，每件恰好一行 | `product_id`、`source`（库里、卖家精灵）、`layer_id`、`state`（照旧 16 种）、`why`、`batch_id`、`alloc_line_id`、`updated_at` | 系统；待核由人改 | 26 周 | `catalog.products`、`collect.batches` |
| `publish.fit_checks` | 一件货按一版规则判出来的经营模式结论 | `product_id`、`content_hash`、`rules_version`、`verdict`（能做、不能做、待核）、`why`、`model`、`at` | `selection.check_fit` | 12 个月没用到就清 | `catalog.products` |
| `publish.category_rules` | 类目标准的一个节点 | `node_path`、`verdict`、`condition`、`version` | 人上传 | 留全部版本 | 无。数据不进公开仓库 |

量：留 26 周，一行 150 字节左右，切换前按真数量再算一次。`publish.selection_items` 要有（团队，周，状态）索引，页面数字走 `core.put_counts` 写进 `core.list_counts` 那种单独取的办法。

### 4.5 改码和冷却

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `publish.sku_moves` | 一次换码 | `old_listing_id`、`new_listing_id`、`submission_id`、`state`（在途、已定案、已退回、转人工、双挂）、`detail` | `skus.change_codes` | 永不删 | `listings.listings` 的 `replaces_id` |

SKU 锁死以后等 24 小时，不另建表，用 `submit.removals`：`action` 是停用，`sources` 是 `sku_locked`，`wait_until` 写停用成功那一刻加 24 小时。到点只有 [upkeep.md](./upkeep.md) 的 `removals.unlock` 一个任务动它，由它调 `skus` 的换码函数，免得同一个商品换两次码。

### 4.6 模型缓存

`review.ai_cache`：一行是一次问答，和审核共用一张，第 6 步由审核那一块建。旧库的 `catalog.llm_cache` 本来就是上架和审核共用的，整张搬过来。

列：`input_hash`、`purpose`（填字段、对维度、判经营、审核）、`product_id`、`category`、`fields_hash`、`source_title`、`answer`、`model`、`at`、`used_at`。上架后台和审核后台写。12 个月没用到就清。`fields_hash` 和 `source_title` 是 F3 第二级复用要比的两样，旧库叫 `reuse_sig`、`src_title`（`refdata/schema.sql:427-443`）。

### 4.7 官方规范

`review.walmart_specs`：一行是一个商品类型一个版本的填写规范。**归审核那一块建和更新。** 本块要三样：字段签名、枚举、必填。没有规范的类型不上。

### 4.8 schema/ 要改的地方

1. `listings.upcs`：**已补** `why`（撞库 `conflict`、删除 `deleted`、锁死 `locked`、首位不收 `bad_prefix`）、`put_on`（放入日期，先进先用要它）、`shop_id` 和 `product_id`（领给哪家店的哪个商品，领号先查这两列）。首位不是 0、1、6、7、8、9 的只能是 `burned`，这条检查也有了。占用和用掉的时间没有单列，只有 `at` 一列。
2. `submit.switches` 和 `submit.submissions` 的 `action`：**已补** `match`（跟卖）、`resku`（换码）。
3. `submit.submission_items.receipt`：“还在审核”那两个码**不能**写成 `refused`。写了就改不回来（schema/ 的触发器）。收着不写，等有结论或到期。
4. `collect.batches.purpose`：上架前补采用 `upload`，选品采集用 `selection`。**已补**。
5. `catalog.offer_obs`：**已补** `rank` 和 `rank_root`，对到 `catalog.rank_roots`。过季要每天的排名，**没有它，过季、季节、补货方向的过季闸全部判不了。** 第 3 步采集一搬进来就要开始存，过后补不回来。没有排名就空着，不写 0。
6. `listings.listings` 上“自己发的码”那条检查：原来的正则允许字母 U，旧字母表没有 U。**已改成**不含 U，和发码、和搬旧登记簿时的判断一个口径。
7. **还没做**：第 8 步建 `publish.weekly_items` 时，`core.add_part` 那一句开头的数组和 `core.drop_part` 的名单都要加上它，留 7 个月。漏了的话，到新的一个月写入会报错，整个每周复盘停掉。

### 4.9 店铺规则要补的几项

新规则表单（新仓 `rules.py` 的 `HaulRule`）已有：定价、货期、最大库存、产品数上限、每日上架和下架上限、日目标、日单量。准入大类在店铺上，最多 3 个（`server/modules/shops/rules.py`）。本块还要这几样：
- 沃尔玛给的商品上限（和自己定的产品数上限是两回事，`registry/resources.py:1660-1670`）。**已补**，是 `shops.shops.setup_limit`。
- 参不参加占用和分配（代替按店名里的字判断）。**已补**，是 `shops.shops.in_plan`。
- 整店停售（限额表“库存特殊要求”填 0），归维护那一块。**已补**，是 `shops.shops.sell_off`。
- 产品数上限要能填 0（不接新货，见 O11），某个价格区间要能写“这一段不做”（见 D3）。**还没补**，做规则时补，见 [../03-database.md](../03-database.md) 第二节。
- 每天最多停用、删除几个，真正拦发的是 `submit.switches.daily_cap`，两个动作分开。P7 算一周最多下几个，也读它，不读表单里的“每日下架上限”。

---

## 5. 后台任务和触发

时间都按团队设的时区。每个任务一家店一个，几家店同时跑，互不影响。对照期里各种拉取排在几点，只看 [move.md](./move.md) 第 4 节。

| 任务 | 什么事触发 | 多久一次 | 失败怎么办 |
|---|---|---|---|
| `upload.refresh` | 上架开始前，挑出 12 小时没采过的 | 每天 20:00，或人点“上架” | 等 20 分钟就往下走，用现有的数。没数的留到明天 |
| `upload.prepare` | 上一步完了 | 同上，一家店一个 | 每件单独记错。模型连不上的那几件留到明天，不影响别的 |
| `upload.submit` | 一家店准备好了 | 同上 | 结果不明的只查不重交。查两次都没有，补交一次，仍不行写“没到”，明天再来。旧系统最多补交 3 次（`api/feeds.py:63`）。新系统故意只补 1 次，因为数据库限定一批最多提交 2 次；剩下的第二天重新装批，不会丢 |
| `upload.on_receipt` | 提交账收到一批的结果 | 由 [upkeep.md](./upkeep.md) 的 `submit.poll` 收到结果后叫，不自己查 | 撞库的换码换号；锁死的写一条 `submit.removals`（停用，来源 `sku_locked`）；政策拒的 ASIN 进黑名单、品牌进待过目；失败的次数加一 |
| `upload.recheck_unknown` | 在线商品同步完 | 每天一次 | 还是不明就留着，超过 7 天在总览里点名 |
| `skus.retire_on_gone`（函数，不单独排任务） | `submit.judge` 判定“确认没了”时，在同一个事务里调 | 随 `submit.judge` | 弃码、作废 UPC，只此一处 |
| `skus.settle_moves` | 在线商品同步完 | 每天一次 | 72 小时没定案转人工 |
| `placing.run` | 人点“分配”，或选品到了预览那段 | 按需 | 读不到店铺规则就整个停，不用旧的数 |
| `weekly.rank` | 每周一 06:00 | 每周 | 上周一条排名都没有就算失败，这周不判过季 |
| `weekly.traffic` | 每周一 08:00，一店一个 | 每周 | 被限流的记下恢复时间，到点再来一次。两份没拿齐的店这周不判流量 |
| `weekly.review` | 上面两个都完了，或到周一 14:00 | 每周 | 数据检查没过的那一类不判，其余照出，页面写明 |
| `selection.open_week` | 复盘出来以后，人填参数 | 每周 | 没人填就停在这里，不用默认值自己开跑 |
| `selection.import_file` | 人或智能体上传一份表 | 随时 | 行数和页面写的不一样，整份不收 |
| `selection.collect`、`check_supply`、`check_fit` | 台账里有对应状态的候选 | 每 5 分钟看一次 | 每件最多重采 1 次；模型判不出的归待核 |
| `selection.preview` | 本轮采完、查完、审完 | 每轮一次 | 对账不平就不出预览，写差在哪 |
| `selection.execute` | 人确认了上架名单，或管理员确认了下架计划 | 按需 | 占用和上架任务一个事务，下架计划另一个。各自记做到哪，断了从断的地方接着做 |

SKU 锁死满 24 小时以后换码重上，只有 `removals.unlock` 一个任务做（[upkeep.md](./upkeep.md)），本块不另排。

上架任务每天 20:00 自动跑，但**只碰已经确认过的**（人加的、分配确认过的）。没确认的不会自己上。

卡住怎么发现：每个任务写心跳，超过 30 分钟没动静的在总览点名。旧系统漏过的就是“该跑没跑”。

---

## 6. 怎么做

| 小步 | 做什么 | 要先有什么 | 单独验收 |
|---|---|---|---|
| 小步 1 码、号、组 | 登记簿、发码、四个弃码点、UPC、组号。用旧库的只读账号，每小时同步登记簿、同款组号、UPC 这三张表 | schema/ 的表；旧库只读账号。登记簿的同步，第 5 步接真店之前就要有 | 7.1、7.2 |
| 小步 2 占用和分配 | 占用台账、释放、分配引擎四种范围、分配预览页 | 小步 1；商品审核结论；店铺规则补齐 | 7.3、7.4 |
| 小步 3 上架的闸和定价 | 上架任务、待上架页、所有闸、预览。**只出预览，不提交** | 小步 1；采集；黑名单 | 7.5 |
| 小步 4 载荷和同款拼组 | 填字段、按规范改对、拼组、标题。产出和真发一样的文件 | 小步 3；官方规范；模型调用层 | 7.6 |
| 小步 5 提交和回执 | 交给提交账，收回执后的六种处置，SKU 锁死写进待删清单，换码过程 | 小步 4；提交账；**假沃尔玛** | 7.7 |
| 小步 6 每周复盘和下架计划 | 排名、浏览量、产出表、诊断、下架计划、复盘页 | 采集带排名；在线商品；订单和退货；日报 | 7.8 |
| 小步 7 选品 | 周、轮、候选台账、上传卖家精灵表、供货和经营模式检查、预览、确认执行 | 小步 2、3、6；批量审核 | 7.9 |
| 小步 8 搬家和退回演练 | 第 8 节的脚本，在恢复出来的旧库上整套跑两遍，再演练一次退回。并进第 10 步的完整演练里做 | 小步 1 到 7 | 7.10 |

能同时做的：小步 6 不等小步 2 到 5，可以另一个人做。小步 1 必须最先。

跟卖不排进这八个小步。`publish.list_tasks` 留好 `kind=match` 就行。

---

## 7. 怎么算过关

切换前新系统对真店只读，所以真发只对假沃尔玛演练，再加第 10 步那一家小店；其余拿旧系统的结果逐条比。旧系统那边的结果有两个来源：上架表每天 20:00 跑完以后写的每一行；把生产备份恢复到测试机上，用同一份数据喂旧代码的规则函数。旧的 `list_new --dry-run` 要联网读飞书（`workflows/list_new.py:1855`），不能整条拿来空跑。

比的时候，新系统先照旧系统的浮点取整算（`services/pricing.py:105,109`），售价和数量都要 0 差。换成更准的算法，是切换稳定以后单独做、单独比的事。

有四种不一样是故意的，单列出来，不算差错：A2 多出来的两条拦下的；有货但不知道几件的（C4），旧系统按 999 算；一天能停用、删除几个（P7）；库存是 0 的不判“流量不好”（P6）。

下面写“连续 7 天”的，是这一块自己写完时的过关线。正式对照照 [../13-cutover.md](../13-cutover.md) 第三节：28 天，最后 14 天连续全过。

| 编号 | 怎么验 | 过关线 |
|---|---|---|
| 7.1 登记簿 | 旧登记簿和 `listings.listings` 按（店，SKU）逐行比：货源、活着没有、作废原因、谁接替谁 | 连续 7 天，每天 0 处不同 |
| 7.2 发码弃码 | 四个弃码点各演练一遍；两个后台同时给同一件货发码 1,000 次；两个后台同时领 UPC 1,000 次 | 每件货只有 1 个活码；没有一个 UPC 领两次；“只有删除回执成功”时不弃码 |
| 7.3 占用 | 和旧台账逐条比 | 有效和已释放的条数、键、店，0 处不同。占位品牌词写不进去 |
| 7.4 分配 | 同一份数据，新旧引擎各跑一遍，四种范围都跑 | 每件货的店或没分到的原因类别，0 处不同。同样输入连跑两次一字不差 |
| 7.5 闸和价格 | 连续 7 天，拿旧系统当天 20:00 的上架表逐行比：上还是不上、不上的原因类别、售价、数量、类型 | 价格和数量 0 处不同。原因类别不同的逐条说明，没说清的 0 条 |
| 7.6 载荷 | 从旧系统取 2,000 件、至少 50 个商品类型，喂同样的采集数据和同样的模型回答，两边的 JSON 逐字段比 | 除了开始时间、SKU、UPC，0 处不同。拼组的成员和主款 0 处不同。已有组号的族 0 个换号 |
| 7.7 提交 | 假沃尔玛演练 12 种：正常；4xx 拒收；5xx；发出后断线、其实收到了；发出后断线、没收到；限流；部分失败；还在审核；锁死；撞库；整包因商品上限被拒；24 小时没结论。每种都在“存了还没发、正在发、发完还没记”三个时刻各杀一次进程 | 同一件货在假沃尔玛那边从不出现 2 份。每件都有结果或“不明”。UPC 只在三种情况退回 |
| 7.8 复盘 | 用旧系统同一个截止日（它能钉住日期），新旧各出一遍 | 逐款处置、下架计划的（店，SKU）、方向表，0 处不同。没采到的格子两边都是空，不是 0 |
| 7.9 选品 | 拿一周真实的候选台账重放；故意传一份少了几行的表；故意让一件没审过 | 六条对账全平；少行的表整份不收；有没审过的不出预览；没点确认时占用、上架任务、下架排队都是 0 条 |
| 7.10 搬家和退回 | 第 8 节整套在备份上跑两遍，再把新系统写的 100 件退回旧库格式 | 每样数量对上；第二遍不多不少；退回以后，旧代码的规则函数认得这 100 件 |
| 7.11 快 | 300 万商品、待上架 20 万行、候选 300 万行时 | 列表、筛选、翻页 0.5 秒内；2,000 件的预览 5 秒内先出数字，明细后台出 |

---

## 8. 切换当天这一块要搬什么状态

### 8.1 先后

**上架是最能停的一件事：停几天只是少上几件新货，不伤店。所以它停得早、最后开。**

停旧、搬、开新的时刻，只看 [../13-cutover.md](../13-cutover.md) 第六节和 [move.md](./move.md) 第 6 节，这里不另写一份。这里只写这一块为什么这样排，怎样算可以往下走。

1. **改码最先停。** 旧系统不再发新的改码批次。一批改码最长 72 小时才定案，要留够时间走完。
2. **上架、跟卖、锁死停用、分配、选品执行一起停**：`list_new`、`match_listing`、`sku_locked_heal`、`alloc_plan`、`alloc_push` 都不跑，`feed_poll` 接着跑。停在搬之前几天，是按最长的期限定的：建品 24 小时、停用 48 小时、删除 72 小时。
3. **普通的停用和删除不跟着提前停。** 旧系统里一个商品只要被判了“要删”，它的改价、改库存、清零就全部停下；先停删除，它会带着旧库存一直卖。
4. **搬之前查在途。** 上架、跟卖、改码、锁死停用这四样都是 0 才往下走。不是 0 就等，不带着在途的批次搬。
5. **旧系统全停以后**，做最后一次备份（只归档），用搬家工具补最后一轮差量，按下表核对。有一样对不上就不开。
6. **开新系统**：先开改库存、改价、停用、删除（别的块）。这几样稳 3 天以后开上架：1 家店 1 件，等到在线商品里看到它；再 10 件；再整店；再全部。每一级都看过结果才开下一级。
7. 改码等上架稳了 2 周再开。

### 8.2 搬什么

| 状态 | 旧表和旧字段 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| SKU 登记簿 | `catalog.listing_sources`：`store, sku, source_type, source_key, abandoned_at, abandoned_reason, replaced_by, replaces, replaced_at` | `listings.listings`，分两遍。第一遍先搬作废的，再搬在换的，最后搬活的，`replaces_id` 一律空着；第二遍按同店加 SKU 找到编号，补上 `replaces_id`。一遍做完会被外键拒绝：改码失败过的，作废的是新码，它还指着活着的旧码（`refdata/schema.sql:322-327`）。来源是亚马逊、但 `catalog.products` 里没有的，先补一行只有 ASIN 的商品。出身不明的：货源留空，`want='watch'` | 总行数；按来源 × 活着、在换、作废分别数；每店行数。全等。旧库 `replaces` 不空的行数，等于新库 `replaces_id` 不空的行数 |
| 在线状态 | `catalog.walmart_items`：`published_status, missing_since, item_id, price, avail_qty` | `listings.listings` 的平台那几列（归在线商品那一块） | 每店在架数全等 |
| 同款组号 | `catalog.variant_groups`：`store, family_key, group_code` | `listings.variant_groups`，一个字不改，`vg_` 开头的也照搬 | 行数全等；抽 200 个在架的，和在线商品里的组号一样 |
| UPC 池 | `catalog.upc_pool`：`upc, status, asin, store, sku, put_date, claimed_at, used_at` | `listings.upcs`。空的是 free，claimed 是 held，used 是 used，conflict、bad_prefix、burned_delete、burned_lock 都是 burned，`why` 依次写 `conflict`、`bad_prefix`、`deleted`、`locked`。有店有 ASIN 的，都写上 `shop_id`、`product_id` | 七种状态分别数，全等；free 的个数和飞书上的余量一样 |
| 领了没用的 UPC | 上面 `status='claimed'` 的 | `shop_id`、`product_id` 一律写上；找得到活着的登记的，另外再写 `listing_id`。同店同货有多个的，留最早领的（`services/upc_pool.py:150-170`），其余先不放回，列出来给人看 | 列出几条、留下几条、挂起几条，加起来等于 claimed 总数。拿全部 held 的，用新的领号程序按同店同商品再要一次，给回来的必须是原来那个号 |
| 超过 12 位的旧号 | `catalog.upc_pool` 里 13、14 位的（`services/upc_pool.py:51-56`） | 先去掉前面的 0。正好 12 位的和池里比：池里已有同一个号，合成一行，有一边用过就算用过；池里没有，按 12 位搬进来。还是超过 12 位的，单独列一份，不搬 | 合并几条、搬进几条、没搬几条，写进核对单 |
| 占用 | `catalog.claims`：全部字段，含已释放的 | `publish.claims` | 按种类 × 有效、已释放分别数，全等；每店有效数全等 |
| 没做完的上架行 | 上架表里没结束的：等审核、能上、被拦、失败可再试 | `publish.list_tasks`，要用新规则先审过。先让人清一遍：表上写着“产品占用”“品牌占用”的旧行会在撤闸后直接上（`docs/plan.md:92-98`），搬之前要过目 | 按“是否上架 × 上架结果”分组数，和飞书导出全等 |
| 结果不明的行 | 上架表「是否上架」= Unknown | 切换前自愈完。剩下的搬成“结果不明”，绑住那个 UPC | 条数全等，逐条看过 |
| 还在平台审核的 | 上架表「上架结果」= ASYNC_PENDING | `publish.list_tasks` 的“在路上”。靠在线商品同步收尾，满 5 天还没出现的转人工（5 天的口径在技能 `:394`） | 条数全等 |
| 试过几次 | `ops.feed_items`：`feed_type='MP_ITEM'`、`workflow='list_new'`、`status='failed'`，只数最近一次弃码以后的 | `publish.list_tasks.tries` | 抽 200 件人工数 |
| 政策拒、内容拒、锁死 | 上架表「上架结果」= PROHIBITED、CONTENT_REJECTED、SKU_LOCKED | `publish.list_tasks` 的“停下等人”。锁死的，另写一条 `submit.removals`（停用，来源 `sku_locked`） | 三种分别数，全等 |
| 冷却 | `listing.retire_cooldown`：`store, sku, feed_id, retired_at, status` | `submit.removals`，来源 `sku_locked`，`wait_until` = `retired_at` 加 24 小时；停用失败的写成“要人看”。写法和 [upkeep.md](./upkeep.md) 第 8 节同一条 | 按状态数，全等。在途应为 0 |
| 改码台账 | `listing.sku_migrations`：全部字段 | `publish.sku_moves`，双挂的照样挂着 | 五种状态分别数，全等。在途应为 0 |
| 在途的提交 | `ops.feed_log`、`ops.feed_items` | 上架、跟卖、改码、锁死停用这四样**不搬在途的**，等到 0。普通的停用、删除没落定的，补记进新账本，照 [../13-cutover.md](../13-cutover.md) 第六节做。已落定的归提交账那一块当历史 | 四样在途 = 0 |
| 今天已上几件 | `ops.feed_items` 今天的 `MP_ITEM` | 不用搬。上架早就停了，当天是 0 | 0 |
| 每店规则 | 上下架限额表每一格 | 店铺规则（归店铺那一块） | 每列有值的格子数全等，逐店逐格比 |
| 模型回答 | `catalog.llm_cache` | `review.ai_cache`，整张搬。指纹算法照旧，否则第一天要重新花钱问一遍 | 行数全等；拿 200 件试，命中 200 件 |
| 排名周表 | PR164 `catalog.rank_weekly`、`catalog.season_terms` | `catalog.rank_weekly`、`publish.season_terms`。过季要看半年，不搬就要等半年 | 每周行数全等 |
| 浏览量 | PR164 `catalog.item_traffic` | `listings.listing_traffic` | 每店每天行数全等，空白个数也全等 |
| 因过季或流量不好下掉的 | `catalog.product_events` 和删除表里原因是“过季”“流量不好”的 | `submit.removals`，状态 `gone`，来源 `season`、`low_traffic`，`settled_at` 写当时下掉的时间。不搬的话，刚下掉的会被选回来 | 两种原因分别数，全等 |
| 下架计划里还没做的 | 选品目录的 `retire_plan.csv`，状态“计划” | 不搬。切换后第一周重新出 | 旧的标作废 |
| 选品当周的台账 | 选品目录的 `ledger.csv`、`state.json`、`exports/` | 不搬。切换前那一周收尾，切换后从新的一周开始。文件存档 | 没有已交付没处理的预览 |
| 经营模式结论 | 选品目录的 `_tools/f2_cache.csv` | `publish.fit_checks`。丢了要从头重看 | 行数全等 |
| 类目标准 | `<DATA_ROOT>/reference/category_standard/` | `publish.category_rules`，页面上传 | 节点数全等 |
| 产品分配表 | 没填店铺的行 | 不搬，导出存一份 | 无 |
| 跟卖表 | 全部 | 不搬，导出存一份 | 无 |

### 8.3 退不退得回去

切换后要退回旧系统，这一块的难点是：**新系统期间新发的码、新用的 UPC、上过架的结果，旧系统不知道。** 没带回去的话：

- 旧系统把新码当成出身不明，不改价、不改库存。
- 被沃尔玛下架了，照样会删（`workflows/problem_scan.py:100-114`）。
- 它认不出“这家店已经有这个商品”，晚上 20:00 会给同一个商品再发一个新码、新 UPC 上一遍，同一家店两条（`workflows/list_new.py:346-352`）。

所以新系统从第一天起每晚出一份“退回包”，只用来试装，不放进收件处。真退的时候关了总闸再现做一份，只认这一份，装的时候要输入它的编号。这一块要放进去的：新发的码和货源、新作废的码和换码、用掉和作废的 UPC、新的组号、新的和释放的占用、改了的规则、上过架的结果（旧上架表那一行写成已上，还在路上的写 `Unknown`）、还在等 24 小时的 SKU 锁死。整份清单在 [../13-cutover.md](../13-cutover.md) 第七节，逐样写到哪张旧表在 [move.md](./move.md) 第 7 节。

两条不能错：

1. 退回包必须在旧系统任何一条定时打开之前灌完。
2. 登记簿写成“有这一行就改成新系统的货源”，不许写成“有了就跳过”。旧系统 13:00 那条链里的 `sources_backfill` 会先把不认得的码登记成“不知道”（`registry/schedule.py:196-207`），跳过就再也改不过来。

旧系统那边备好装它的脚本，在备份上先演练过（7.10）。上架没开以前，除了小店没有新发的码，退回最容易。但包不是空的：停用、删除开了以后，核实没了的码和烧掉的 UPC、人释放的占用、人改过的规则，照样要带回去。这也是上架最后开的原因。

---

## 9. 要所有者定的

要所有者定的事在 [../20-decide.md](../20-decide.md) 的“到那一步再问你”和“想改你原来规则的”两张表里，先按一种做法往下做的小事在 [../14-defaults.md](../14-defaults.md)。
