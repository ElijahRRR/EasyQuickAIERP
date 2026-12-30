# 旧系统盘点：搬数据、对照、切换、退回

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

这一份管一件事：旧系统照常跑的时候，怎么证明新系统算得一样；换过去那天，怎么一步一步换；换错了，怎么退回来。第 3 步改表先看第 2 节，第 5 步（每天对照）、第 10 步（演练）、第 11 步（切换）照着做。给人看的日程在 [../13-cutover.md](../13-cutover.md)，这里是细节。

怎么读出处：不带前缀的是旧仓库 `WalmartAPI-Contral`（main 52ac3d3），`采集器/` 是 `amazon-scraper-v4`（main 8ee4bfb），`新/` 是本仓库（行号按 4b4808b）。`schema/` 是 [../schema/](../schema/)。行数取自旧仓库文档，没有连库数过；凡是没连库的都写“没核实”，第一次演练时量一遍。

时间一律按团队设的时区，T 是切换那天。“第 5 步”是 [../README.md](../README.md) 里的开发步骤，“小步 5”是这一份自己的编号。新表的名字以 [../03-database.md](../03-database.md) 第十节为准，每张表有哪些列看负责那一块的：[shops.md](./shops.md) 店铺、[collect.md](./collect.md) 采集、[orders.md](./orders.md) 订单、[review.md](./review.md) 审核、[upkeep.md](./upkeep.md) 维护、[listing.md](./listing.md) 上架。

---

## 0. 一页说完

换的那天每一步的钟点、怎么算过、怎么退，以 [../13-cutover.md](../13-cutover.md) 为准。这一份补的是照着写程序要用的细节：动哪张旧表、查哪个旧文件。

| 时间 | 做什么 | 过关标准 |
|---|---|---|
| 第 5 步起 | 旧机器上的搬家工具先全部导一遍，以后每天 03:00 补一轮差量，装进新机器上的副本 `old_copy`，新系统写完一块就拿副本比一块 | 同样的输入，结论逐条一样 |
| 第 5 步起 | 新系统接真店，只读。先 1 家店 3 天，再全部 | 旧系统“缺席”的店没有变多 |
| T-60 天 | 拿第一份副本给旧数据做体检，见 1.3 节 | 每一类脏数据都有写死的处理办法 |
| T-49 到 T-21 天 | 全部功能写完，正式对照 28 天，之后不停，一直跑到 T 日 | 最后连续 14 天全部过 |
| T-21 天 | 拿 1 家小店整店交给新系统，做最后一道考试（要所有者点头，见 [../20-decide.md](../20-decide.md)） | 21 天里改库存、改价、停用、删除、上架 5 类动作都真做过，没有说不清的错 |
| T-14 天 | 旧仓库冻结，不再合并；用新规则把排队要上架的和近 90 天卖出过的先审一遍；在卖的全部用新规则过一遍不花钱的关，比旧规则多判“不能卖”的，列成一张单子给所有者看；抄下旧系统正在用的业务数；从这天起每天问一遍平台，有没有两边都不认得的提交 | 登记表没有“没看”的行；T 日前审完，单子所有者看过；业务数逐个对过；不认得的提交 0 个 |
| T-12 天夜里 | 新采集器满负荷采一遍全部在售商品，采完把采集机换回去。多快、几点收回看 [../18-deploy.md](../18-deploy.md) 第六节“三次放开”的表，T-1 天夜里和 T 日 13:30 也看它 | 2 小时以内采完，量出一个跑稳的快慢，怎么量、怎么存看同一张表下面 |
| T-10、T-5 天 | 两次完整演练，第二次连退回一起练 | 停机到可用 4 个半小时以内，退回 1 小时以内，等回执另算 |
| T-7 天 | 旧系统不再发新的改码批次；更早一代程序存着的店铺密钥挪走 | T-1 天在途的改码是 0；更早一代的程序读不到密钥 |
| T-3 天（周六） | 旧系统停上架、跟卖、分配、选品。**删除和停用不提前停**，原因见 6.5 节 | T-1 天在途的上架是 0 |
| T-1 天（周一）13:00 | 旧系统最后一次改价、改库存、停用、删除 | 没落定的全部补记，两边条数相等 |
| T-1 天 23:00 起 | 新采集器满负荷采一遍全部在售商品 | T 日 10:00 前采完。这一遍保底，13:30 接手以后马上再采一遍 |
| T 日（周二） | 停旧，搬最后一次，核对，开新系统，先只读，再逐个动作打开 | 第 6 节逐条 |
| T+14 天内 | 能带着“退回包”退回旧系统 | 每天生成一份退回包，并且试装一次 |
| T+14 天 | 不再退回，敲 `erp shop free`：`submit.actions.old_on` 清空，以后新登记的店不用填交接 | 新登记一家店，开关能直接开 |
| T+90 天 | 旧库、飞书表、旧采集器可以删，前提是归档备份恢复过一次 | 第 9 节 |

三条底线：

1. **同一家店，任何时刻只有一个系统能提交。** 旧仓库的安全红线就是“新旧严禁对同一破坏性任务并跑”（`CLAUDE.md` 安全红线）。
2. **搬迁只往新库写，从不改旧库。** 退回时旧库就是停的那一刻的样子。
3. **行数变少就停，不许照着删。** `schema/` 末尾已定（“先不建的”那一段）。旧仓库为这事差点出事：一次重灌会静默丢掉一大批黑名单（`docs/db_schema.md:1098-1102`）。

---

## 1. 搬迁怎么做

### 1.1 做法

- **旧库副本。** 旧系统每天 02:00 备份（`registry/schedule.py` 的 `backup`，`pg_dump -Fc`，`workflows/backup.py`）。这份备份不出旧机器，只当归档。副本是新机器自己的 PostgreSQL 里一个单独的库 `old_copy`，样子和旧库一样，只有建表账号能读。搬家工具先全部导一遍，以后每天 03:00 补一轮差量装进去。要带走的五样、几点能跑、怎么不碍着旧系统，见 [../18-deploy.md](../18-deploy.md) 第五节。旧库是 PostgreSQL 17，新库是 18，按段导成文字，不挑版本。新机器上放副本和新库两份；旧机器上只要空出放导出文件的地方，按旧库的一半留。动手前先量旧库多大。
- **再加一份 15:30 的。** 13:00 那条链一跑完（约 15:30），搬家工具再补一轮差量。装好以后，把会原地改的几张表（商品、在线商品、登记簿）另存一份，叫 `old_copy_1530`，只给 4.1 节的 A 层比那条链的结论。为什么不能用凌晨那一轮，见 4.1 节。
- **登记簿、同款组号、UPC 每小时同步一次。** 这三张表旧系统白天和 20:00 都在加新行，不能等每天那一轮。第 5 步起，旧机器上的搬家工具每小时 15 分用**只读账号**把 `catalog.listing_sources`、`catalog.variant_groups`、`catalog.upc_pool` 整张导出来，送到新机器，装进 `old_copy`，`server/move` 再按变更写进新库。落后超过 2 小时就提醒。切换当天停旧以后跑最后一次。没有它，当天审单认不出旧系统刚发的码。
- **搬迁程序。** 放 `server/move/`，只读新机器上的副本库 `old_copy`，写新库，不连旧库。没有任何程序同时连新旧两边：连旧库的只有旧机器上的搬家工具，它只导出文件。命令是 `erp move load`、`erp move verify`，用建表账号跑（团队隔离对它不起作用，所以每条写入都必须写明团队）。每张旧表一个函数，名字就是旧表名，函数能重复跑，跑两遍结果一样。
- **口令和钥匙。** 上传的口令由 `erp move open` 打印，管 30 天，只能送、不能取。旧机器第一次送完，两边在电话里各念一遍屏幕上的指纹，一样了才敲 `erp move trust`，只认第一把；没敲过，做不了退回包。
- **每一列归谁说了算**，写死在函数里。两个系统同时在写新库（对照期新系统自己也在拉订单和商品），不分清会互相盖：

| 哪类列 | 谁说了算 |
|---|---|
| 平台上看到的（订单状态、在架、现价、库存、退货） | 新系统自己拉到的为准，搬迁只补新系统没有的行 |
| 亚马逊采到的（价、运费、库存、到货天数、最近一次采的结果） | 谁采得晚听谁的。搬迁程序自己先比：旧库那条的采集时间不比新库的 `seen_at`、`tried_at` 晚，就不写。数据库里“旧的盖不掉新的”那道检查也管建表账号（`schema/` 的 `catalog.offer_rules`），被它挡下的改到 0 行，算这一条作废，不算错。**搬迁程序不许写 `set local app.fix_offers = 'on'`**，那是修数据用的，一开就会把旧价盖回来 |
| 我们自己登记的（来源、作废、换码、同款组号、UPC 状态、占用、黑名单、人工改判） | 切换之前旧库为准，每次搬都覆盖 |
| 小店的任何一列（T-21 天起） | 新系统为准，搬迁整店跳过 |

- **三个时点。** 下表“时点”一栏：**甲**=提前搬好，T 日补最后一次增量，当天必须核对通过才能开；**乙**=T 日之后 30 天内补完，不挡切换；**丙**=不搬，留在归档备份里能查。
- **先搬谁。** 次序是：店铺，商品，登记簿，UPC 和同款组号，订单，其余。登记簿自己要分两遍搬，见 2.3 节。

### 1.2 搬迁自己要用的表

`schema/` 里还没有这几张，到那一步再建，名字在 [../03-database.md](../03-database.md) 第十节。第 3 步建：`core.move_checks`。第 5 步建：`shops.old_shops`、`core.compare_days`、`core.compare_diffs`。第 9 步建：`board.old_events`、`board.old_feeds`、`board.old_problems`。

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连哪张 |
|---|---|---|---|---|---|
| `shops.old_shops` | 一个旧店名 | `old_name`（主键）、`team_id`、`shop_id`、`matched_by`（partner_id/person）、`checked_by` | 搬迁程序写，对不上的由所有者认 | 旧库删掉以后再留 2 年 | `shops.shops` |
| `board.old_events` | 旧病历里一条事件（只读归档） | `team_id`、`shop_id`、`listing_id`、`product_id`、`sku`、`event`、`source`、`error_code`、`detail`、`at` | 搬迁程序，搬完就不再写 | 2 年 | `listings.listings`、`catalog.products` |
| `board.old_feeds` | 旧系统一次提交里的一个 SKU（只读归档） | `team_id`、`shop_id`、`feed_id`、`feed_type`、`sku`、`status`、`raw_status`、`error_code`、`error_desc`、`errors`、`effect`、`want`、`observed`、`submitted_at`、`resolved_at` | 搬迁程序 | 24 个月，和 `submit.submission_items` 一样 | `shops.shops` |
| `board.old_problems` | 旧错误商品日报里一行（只读归档） | `team_id`、`shop_id`、`product_id`、`sku`、`report_date`、`reason`、`code`、`price_cents` | 搬迁程序 | 2 年 | `shops.shops` |
| `core.move_checks` | 一轮搬迁里一张旧表的核对，或体检里一类脏数据的数 | `round`、`old_table`、`new_table`、`old_rows`、`moved`、`skipped`、`skip_reasons`、`sums`、`ok`、`at`。只有数字，没有店名 | 搬迁程序 | 2 年 | 无 |
| `core.compare_days` | 一天里一个对比项的结果 | `team_id`、`day`、`item`、`compared`、`same`、`explained`、`unexplained`、`passed` | 对照程序 | 切换后 1 年 | `core.compare_diffs` |
| `core.compare_diffs` | 一条不一样 | `team_id`、`shop_id`、`day`、`item`、`target_key`、`old_value`、`new_value`、`why`（时间差/旧错新对/新错/平台变了/没查清）、`signed_by` | 对照程序写，原因由智能体填，“旧错新对”要所有者签 | 切换后 1 年 | `shops.shops` |

### 1.3 怎么核对

每张要搬的表都做这四条，下表不再重复，只写额外要核的：

1. **行数**：旧行数 = 搬进去的 + 跳过的。跳过的每一行都有原因，存进 `core.move_checks.skip_reasons`。
2. **按店分组**：每家店的行数两边相等。
3. **抽查**：随机 200 行，逐列比。
4. **再跑一遍**：同一份副本搬第二次，改动的行数必须是 0。

有钱的表加一条：每家店、每个月的金额合计相差 0.00。

T 日搬完以后再加一条：`catalog.offers` 里 `seen_at` 比搬之前变早的行数必须是 0。

**先体检再搬。** T-60 天拿第一份副本，敲 `erp move survey`：下面每一条是一句查询，各数出多少行，存进 `core.move_checks`。每一类都要有写死的处理办法，数不是 0 又没有办法的，不许开始搬。这些都是新库会直接拒收的，旧库里各有多少没核实：

| 脏数据 | 新库为什么不收 | 怎么办 |
|---|---|---|
| 订单行的 SKU 是空的 | `orders.order_lines.sku` 不许空 | 见 2.5 节 |
| 作废了没写原因的登记 | 作废时间和原因要么都有，要么都空 | 列清单，人认了原因再搬 |
| 同店同商品有两个活着的 12 位码 | 同店同货源只许一个活码 | 停下来列给人看。旧库自己也挡（`refdata/schema.sql:297-300`），多半只在两个旧店名合成一家店时出现，见 2.1 节第 6 条 |
| ASIN 不是 10 位大写字母数字 | `catalog.products` 不收 | 进 `collect.inbox`，列清单 |
| 登记来源是亚马逊，商品表里没有这个 ASIN | 说不出是哪个商品 | 先补一行只有 ASIN 的商品，见 2.3 节 |
| 邮编不是 5 位 | `catalog.offers.zip` 只收 5 位数字 | 见 2.2 节 `catalog.snapshots` 一行 |
| 买家邮编没写是哪个团队的 | 会当成共用邮编去 `catalog.sites` 里找，找不到就拒 | 同上 |
| 11、13、14 位的 UPC | `listings.upcs` 只收 12 位 | 见 2.4 节 |
| 首位是 2 到 5 的 UPC，状态又不是作废 | 首位不是 0、1、6、7、8、9 的只能是作废 | 没用过的按首位不收作废；已经用在商品上的不进池，号记在 `listings.listings.upc`，列清单 |
| 占用中的 UPC 说不出给了哪家店哪个商品 | 占用中的必须有登记，或者店和商品都有 | 见 2.4 节 |
| 同一家店同一个组号给了两个家族 | 一家店里组号不许重复 | 停下来列给人看，见 2.1 节第 6 条 |
| 按月分开的表，那个月的小表还没建 | 没地方放，直接报错 | 先逐月 `core.add_part` |

---

## 2. 旧库每一张表去哪

### 2.1 店铺：旧库没有这张表，先补出来

旧库里没有店铺表，所有表都用店名这段文字当店铺，店名还会改（`refdata/schema.sql:870` 起的说明）。所以第一步是认店：

1. 从旧库全部带 `store` 列的表里取出不重复的店名。
2. `ops.store_kpi_daily` 里有 `partner_id`（`workflows/daily_report.py:71-90`），`shops.shops.external_id` 存的也是 Partner ID，用它自动对上。
3. 对不上的（改过名、早就不开、历史订单 Excel 里来的），列成清单给所有者认，写进 `shops.old_shops`。
4. 已经不开的店也要建 `shops.shops`，状态 `closed`，否则它的订单和病历没地方挂。
5. 每家店最近一条不空的 `store_status`、`payment_status` 搬进 `shops.shops` 的 `platform_state`、`payment_state`。漏了这一样，切换当天平台上已停用的店会照样上架（[shops.md](./shops.md) 第 8 节）。
6. 一家店改过名，两个旧店名对到同一家店的，单独列一张清单。库里到底有没有改过名还留着两份的，没核实。在架商品、登记簿、同款组号、日报、账期应付总额这几张旧表的主键带店名（`refdata/schema.sql:155`、`:262`、`:389`、`:1448`、`:1637`），两份合起来会撞新库的唯一约束。不许用“撞了就跳过”，先搬进去的可能是旧名那份，早就冻结了。逐表按这个规则合：

| 撞的是 | 留哪份 |
|---|---|
| 在架商品（同一个 SKU） | 只看现用店名那份的在架状态。只在旧名下的，按“缺席”搬，不许算在架 |
| 登记簿 | 两份货源一样就合成一行；有一份作废就算作废；货源不一样的停下来列给人看 |
| UPC | 有一份是用掉或作废的，就按用掉或作废算 |
| 订单、退货、账单明细 | 旧库按 PO 认，主键里没有店名，照理不会有两份。真撞了，同一个 PO 同一行只留更新时间晚的那份，金额核对按合并以后算 |
| 账期应付总额（`ops.store_settlements`） | 同一个账期只留一份，**不加起来**；两份数不一样的停下来列给人看 |
| 日报 | 同一天两份，留现用店名那份，另一份进归档 |
| 同款组号 | 同一家族两个号，留还有商品在架的那个，另一个登记成不再用 |

核对：旧库所有店名都在 `shops.old_shops` 里有一行，一个不剩。**没认完不许往下搬。** 有两个旧店名的那几家店，1.3 节“按店分组行数相等”改成“旧两份相加，减去合并掉的，等于新的”，合并掉的每一行都有原因。

### 2.2 `catalog`：17 张表

| 旧表 | 约多少行 | 新表 | 怎么变 | 额外核对 | 时点 |
|---|---|---|---|---|---|
| `catalog.products` | 很多 | `catalog.products` + `catalog.product_details`；沃尔玛类目进 `review.product_types`；审核结论进 `review.product_audits` 和 `library.team_products.state` | `marketplace` 变 `site`；品牌键用旧的归一函数算（`services/brand_key.py`）；`slow` 拆成卖点、描述、规格、图片，制造商单独进 `manufacturer`；`browse_node_id` 换成类目编号。`slow_hash` 不搬，用搬过去的资料重新算指纹，导入时不许触发重审。`audit_version` 这一列**不可信**，采用历史结论时盖的是当时的新版本号，真实版本看最近一次 `audit.audit_runs.audit_version`（[review.md](./review.md) 第 8 节）。ASIN 不是 10 位大写字母数字的，进 `collect.inbox` 并列清单 | 通过、不过、待定怎么数，照 [review.md](./review.md) 8.2 节“审核结论”那一行：版本旧的通过会写成“等审核”，不能直接拿 `library.team_products.state` 和旧库逐个比 | 甲 |
| `catalog.snapshots` | 全库最大 | `catalog.offers`（每个商品每个邮编最新一条）+ `catalog.offer_obs`（历史） | 邮编从 `scrape_params` 取。默认邮编先写进 `catalog.sites`，`for_team` 留空；审单按买家邮编采的，`for_team` 填这张订单的团队，**不许把买家邮编加进 `catalog.sites`**，那样所有团队都看得到，还会每天例行去采。9 位的截成前 5 位，4 位的前面补 0。超过 30 天的买家邮编记录不进 `catalog.offers`，只归档。价格乘 100 变整数分；`outcome` 换成“采到、没有了、没采到”三种，`completeness_ok` 不真的写进 `missing`（缺哪几样）；`raw` 不整份搬，但旧规则直接从里面读的 11 个字段要抽出来，见 2.2.1。历史从 2026-08 开始有（`services/maintenance_intents.py:1186`），不到 12 个月，全搬。旧月份的分区 `schema/` 只预建前 2 个月，先逐月 `add_month` | 最近 30 天按天计数相等；“空”和“0”分开计数，空不许变成 0；买家邮编的行 `for_team` 没有空的 | 最新一条和最近 30 天：甲。更早的：乙 |
| `catalog.walmart_items` | 在架的，加上历年缺席的 | `listings.listings` 里“看到的”那些列 | 对照期新系统自己拉到的为准，只补新系统没见过的行。`published_status` 进 `published`，`lifecycle_status` 进 `lifecycle`，`unpublished_reasons` 进 `reasons`，`product_type` 进 `walmart_type`，`upc`、`gtin`、`wpid`、`item_id` 同名（列都已补）。`variant_group_id`、`variant_group_info`、`shelf` 放进 `extra`。`missing_since` 照搬 | 在架数每店相等 | 甲 |
| `catalog.item_node_inventory` | 没核实 | `listings.listing_nodes` | 只搬多仓的店；新系统自己拉到的为准 | 多仓店的各仓合计等于总库存 | 甲 |
| `catalog.item_report_rows` | 没核实 | `listings.item_report_rows`，`item_id` 同时补进 `listings.listings` | 只搬 48 小时以内的，更旧的没人认 | 有 `item_id` 的在架商品数不变少 | 甲 |
| `catalog.listing_sources` | 没核实 | `listings.listings`（登记簿） | 见 2.3 | 见 2.3 | 甲 |
| `catalog.variant_groups` | 没核实 | `listings.variant_groups` | `family_key`、`group_code` 原样搬。以 `vg_` 开头的老组号也原样搬，不改（`CLAUDE.md` 变体组号一条） | 组号一个不少，每店唯一 | 甲 |
| `catalog.upc_pool` | 没核实 | `listings.upcs` | 见 2.4 | 见 2.4 | 甲 |
| `catalog.product_events` | 很多 | `board.old_events` | 整本照搬，只归档不改写。旧规则靠它判断退过没有、是不是顽固、要等多久，新规则要能读它 | 27 种事件（17 个码加 10 个回执码，`services/product_events.py:95` 起）逐种计数相等 | 近 180 天：甲。更早：乙 |
| `catalog.llm_cache` | 没核实 | `review.ai_cache` | 整张照搬，指纹算法也照旧，否则第一天要把钱重花一遍。上架填字段、同款对维度、审核第三关都用它（`services/audit_l3.py:960-985`、`services/variant_remap.py:144-154`） | 行数相等；拿 200 件试，命中 200 件 | 甲 |
| `catalog.risk_product_types` | 没核实 | `review.walmart_types` 的准入列 | 照搬 | 禁止的类目一个不少 | 甲 |
| `catalog.asin_blacklist` | 很多 | `review.shared_blocklist`（种类=商品） | 照搬全部。其中有不少行没有事件背书，只存在这张表里，丢了找不回来（`docs/db_schema.md:1098-1102`） | 有背书和没背书的分开计数 | 甲 |
| `catalog.brand_blacklist` | 很多 | `review.shared_blocklist`（种类=品牌） | 照搬 | 归一键不重复 | 甲 |
| `catalog.seller_blacklist` | 没核实 | `review.shared_blocklist`（种类=卖家） | 照搬；飞书表里新加的以飞书为准 | 和飞书表逐条比 | 甲 |
| `catalog.amazon_cat_blacklist` | 没核实 | `review.shared_blocklist`（种类=类目） | 匹配方式、匹配值、节点编号、启用都要搬 | 和飞书表逐条比 | 甲 |
| `catalog.brand_err_hits` | 没核实 | `review.shared_blocklist` 照搬继续拦；同时进 `review.block_candidates` 等人过目 | 来源写“后台报错”。不许切换当天忽然放开 | 归一键并集不变 | 甲 |
| `catalog.claims` | 没核实 | `publish.claims` | 有效和已放出的都搬。放出的那些是“这个品牌原来归谁”的唯一答案（`refdata/schema.sql:617-620`） | 同一品牌只有一条有效 | 甲 |

公共黑名单里有没有该归某个团队的，由黑名单那一块定，搬迁程序按它定的分法搬。

**2.2.1 `raw` 里必须抽出来的 11 个字段。** 旧系统有些数没有单独成列，规则直接去原始数据里读。只搬成列的那些，新规则会缺料：

| `raw` 里的键 | 谁在用 | 放到哪 |
|---|---|---|
| `is_fba` | 审单判配送方式（`services/order_audit.py:626`）、维护、上架、分配 | `catalog.offers.channel` |
| `stock_status` | 审单判无货的三档原因（`services/order_audit.py:636`） | `stock_state` 加 `reason` |
| `offer_condition` | 二手商品清零和删除（`services/maintenance_intents.py:236`） | `catalog.offers.condition` |
| `category_ids` | 类目黑名单、类目匹配 | `catalog.products.category_id`，整条链进 `catalog.product_details.category_ids`，从最细到最粗（已补） |
| `is_customized` | 定制品不上架（`services/amz_source.py:117-135`） | `catalog.product_details.specs` |
| `rating`、`review_count` | 产品打分（`services/product_pool.py:26-27`） | `catalog.product_signals` 的 `rating`、`reviews` |
| `parent_asin`、`variation_asins`、`variant_attributes` | 同款分组（`services/variant_group.py`） | `catalog.product_details.specs` |
| `best_sellers_rank` | 过季判断（PR #164 `services/season.py:106`） | 近 16 天的进 `catalog.offer_obs` 的 `rank`、`rank_root`（已补，[listing.md](./listing.md) 4.8 节第 5 条要的），按周收好的进 `catalog.rank_weekly` |

每个字段核对一次：旧库有值的商品数等于新库有值的商品数。

### 2.3 登记簿 `catalog.listing_sources`

这是最不能搬错的一张。新系统发的每个 SKU 是谁、能不能再用，全看它。

- `sku` 符合旧的 12 位规则（`services/sku_codec.py:95` 起，30 个字符，不含 I、L、O、U、0、1）的，`minted` 记真；其余记假。`schema/` 的检查已经改成同一套 30 个字符。
- 来源类型进 `source_kind`（已补）：`amz` 写 `amazon`，`source_key` 是 ASIN，换成 `product_id`；`match`、`self`、`1688` 写 `match`、`own`、`1688`，`source_key` 进 `own_key`。`source_by` 一律写 `legacy`。
- 来源是亚马逊、`catalog.products` 里没有这个 ASIN 的，先补一行只有 ASIN 的商品，再插登记。ASIN 不合规的列清单给人认，不许把 `minted` 改成假混过去。数据库只对新系统自己发的码查“说得出货源”，搬来的（`source_by` 是 `legacy`）不查，所以搬迁程序自己要查。
- `unknown` 的照搬成“不知道”（`source_kind` 空着），**不许按 SKU 长得像不像 ASIN 去猜**（[../04-shops.md](../04-shops.md)）。
- `abandoned_at`、`abandoned_reason` 原样变 `dead_at`、`dead_reason`，5 种原因一一对应。
- **分两遍搬。** 第一遍按“先作废的，再在换的，最后活的”插入，`replaces_id` 一律空着，`replaced_at` 照搬。第二遍按“同店加 SKU”找到编号，把 `replaces_id` 补上。不能一遍做完：改码失败过的，作废的是新码，它的 `replaces` 还指着活着的旧码，这是旧系统故意留的病历（`refdata/schema.sql:327-341`），一遍做会被外键拒绝，整批退回。也不许为了过关把 `replaces` 清空，那样换码链断掉，销量和删除历史接不上。
- `want` 一律先写 `watch`（只看不动）。只有两个时候改：小店交接（5.4 节），和 T 日 13:10（6.5 节小步 11）。

额外核对：活着的（没作废、没被换掉）同店同来源只有一行；换码链两头都在；旧库 `replaces` 不空的行数，等于新库 `replaces_id` 不空的行数；在架商品里没登记的行数和旧库一样多。

### 2.4 UPC 池 `catalog.upc_pool`

| 旧状态 | 新状态 | 说明 |
|---|---|---|
| 空 | `free` | |
| `claimed` | `held` | 店和商品一律写进 `listings.upcs` 的 `shop_id`、`product_id`（已补），不管有没有登记：领号只按这两列找原号，登记作废以后也只能靠它们找回来。找得到活着的登记的，另外再写 `listing_id`；找不到的（领了号、上架没成），`listing_id` 空着。店和商品说不全、也没有登记可以补的，列清单给人看，不许当空号放回去。旧系统按“同店同 ASIN”复用原号，几个里取最早领的（`services/upc_pool.py:150-205`）。新系统领号也先按同店同商品找以前占用或用过的号，找不到才领新号。搬错会给同一个商品换新号，沃尔玛会拒，每次白烧一个号 |
| `used` | `used` | 店和商品也要写上，理由同上 |
| `conflict`、`burned_delete`、`burned_lock`、`bad_prefix` | `burned` | 原因写进 `why`（已补）：依次是 `conflict`、`deleted`、`locked`、`bad_prefix` |

- 旧系统允许 13、14 位的号原样留下（`services/upc_pool.py:51-56`），`schema/` 只收 12 位。先把前面多出来的 0 去掉，去到 12 位为止。去到 12 位的和池里比：池里已有同一个号，两行合成一行，有一边用过就算用过；池里没有，按 12 位搬进来。去不到 12 位的不进池，列清单；已经用在商品上的，号记在 `listings.listings.upc`。
- **旧库里换了主的号，新库照着换。** 旧系统会把占住的号退回池里，再先发给别的商品，两次同步之间就可能换主。每一轮都照旧库现在的样子盖过去，店、商品、状态一起改。数据库不许网页和后台给用过的号换主，不拦建表账号，所以搬得动。
- `put_on` 用旧的 `created_at` 那天。旧系统领号按它从早到晚发（`services/upc_pool.py:188`），先进先用不变。
- 飞书 UPC 池里还没同步进库的新号，搬之前先在旧系统跑一次 `upc_sync`，再核对飞书表里没有“状态为空”的行。
- 旧系统没有团队这回事。旧系统的店先全部归一个团队，空号跟着店归的那个团队，见 [../14-defaults.md](../14-defaults.md)。

额外核对：四种状态计数对得上；同一个号不会既空闲又在商品上；拿全部“占用中”的号，用新系统的领号程序按同店同商品再要一次，给回来的必须是原来那个号，一个都不许变。

### 2.5 `listing` 和 `orders`：6 张表

| 旧表 | 约多少行 | 新表 | 怎么变 | 额外核对 | 时点 |
|---|---|---|---|---|---|
| `listing.retire_cooldown` | 没核实 | `submit.removals`，`sources` 写 `sku_locked`，动作是停用 | 全搬。`wait_until` 写 `retired_at` 加 24 小时（`services/sku_codec.py:109`）。已换码重上的（`cleared`）记“确认没了”，停用失败的（`failed`）记“要人看”，还在等的（`pending`）连同它那次停用按 6.4 节补记。`sku_locked_heal` 从 T-3 天起就停了，T 日还在等的应该是 0 | 按状态分别数，相等 | 甲 |
| `listing.sku_migrations` | 没核实 | `publish.sku_moves` | 全搬。还在路上的要么等落定，要么当在途处理（第 6 节） | 在途的逐条过目 | 甲 |
| `orders.order_lines` | 含旧汇总表导进来的历史行（`workflows/order_history_import.py`），行数搬的时候数 | `orders.orders` + `orders.order_lines`（收件的城市、州、邮编，物流、退款、下单时间核对过没有，都由 [orders.md](./orders.md) 4.1 节加列）；机审结论进 `orders.order_audits` | 旧身份是 PO 加 SKU，新身份是 PO 加行号。新系统已经自己拉到的 PO，按 PO 加 SKU 认领旧行，只补结论和备注，不多插一行。老 Excel 导入的行没有行号，补成 H1、H2，记 `line_no_made`，来源写 `history`。旧表的 SKU 和数量都可以空（`refdata/schema.sql:895-903`）：SKU 空的写成“没有 SKU 加行号”并列清单；数量空的照样留空，列清单给人认，不许写成 1。审核三种结论换成 `pass`、`reject`、`unsure`。团队从店铺来 | 每店每月金额差 0.00；`orders.v_order_line_dupes`（`refdata/schema.sql:986-994`）里的重复行逐条处理：改过码的商品，同一个 PO 同一个行号会有两行，留 SKU 是现用码的那行，另一行的结论、备注、采购信息并过来，不重复算钱 | 近 180 天：甲。更早：乙 |
| `orders.return_lines` | 没核实 | `money.returns` + `money.return_lines` | 同一张退货单的几行合成一个单头，退款总额只存一次 | 退货单数、行数相等；退款合计按退货单去重后差 0.00 | 甲 |
| `orders.perf_events` | 没核实 | `money.perf_cases` | 旧表一天一行，新表一条问题一行，记首日、末日、出现天数。**平台不给重拉**（`refdata/schema.sql` 订单域守卫一段），所以归档备份必须留着，合并错了能重做 | 按 PO 加指标去重后的条数相等，首日末日相等 | 甲 |
| `orders.settlement_lines` | 没核实 | `money.settlement_lines` | 照搬。平台的对账文件过期就没了（`refdata/schema.sql:1625-1631`） | 每店每账期合计差 0.00 | 甲 |

**搬完订单必须重算订单头。** 按团队设好 `app.team_id`，分批调 `orders.recalc_orders`。不调的话，每张单状态都是“新”、金额是空、没有一张进待审。

重算之前先处理老单：下单超过 45 天、旧库状态还停在“新”或“已确认”的，先去平台只读查一次现在的状态；平台查不到的，不用另外写结论：从没审过、下单又超过 3 天的，`orders.recalc_orders` 本来就不放进待审（[orders.md](./orders.md) 3.9 节最后一张表第 5 行）。旧系统只重拉 45 天（`workflows/order_sync.py:75`），更早的状态早就不准了，不处理，“待发货”里会多出一批其实早就发了或取消了的单。

额外核对：重算以后待审页的张数，等于旧系统当天早上飞书里还没处理的张数；差的逐张看。

### 2.6 `ops`：21 张表

| 旧表 | 新表 | 怎么变 | 额外核对 | 时点 |
|---|---|---|---|---|
| `ops.feed_log` | 已收口的进 `board.old_feeds`；在途的进 `submit.submissions` | 在途怎么补记见 6.4 | T 日在途数等于补记数 | 甲 |
| `ops.feed_items` | `board.old_feeds`；在途的进 `submit.submission_items` | 同上 | 同上 | 近 180 天甲，更早乙 |
| `ops.feed_effects` | `board.old_feeds` 的 `effect` 等列 | 按提交编号和 SKU 合并 | 三种结论计数 | 乙 |
| `ops.feed_item_errors` | `board.old_feeds` 的 `errors` 列 | 一个 SKU 多条错误合成数组，顺序不变。新的由 `submit.submission_errors` 记 | 错误码种类数不变 | 乙 |
| `ops.dispositions` | “正在做”的进 `submit.removals`；其余丙 | 这张表只增不删，很大（`docs/db_schema.md:1270`），行数搬的时候数。“建议”不搬，新系统当天自己重新算。“正在做”的不能只看那一列状态：旧系统只有下一次真跑删除时才回头改它（`workflows/problem_product_cleanup.py:134-140`、`services/dispositions.py:697-716`），停了以后就不准了。逐条看三样再定，见下面。另外有三样藏在别的表里也要变成 `submit.removals`：删除回执成功但还没核验的、删了没生效的、最近一次回执说“早就不在”或“不许删”的（[upkeep.md](./upkeep.md) 第 8 节）。漏了会每天重复删 | “正在做”的逐条看完，几类加起来等于旧库“正在做”的行数；“在路上”的个数等于 6.4 节补记的停用、删除个数；三样各自相等 | 甲 |
| `ops.store_kpi_daily` | `shops.shop_daily` | 全搬，钱变整数分 | 每店每月销售额差 0.00 | 甲 |
| `ops.store_settlements` | `money.statements` 的应付总额 | 全搬。平台过期就没了，这是累计回款的唯一来源 | 每店累计差 0.00 | 甲 |
| `ops.store_events` | `shops.shop_events` | 全搬，含推没推过。停旧之前，48 小时内没推的高危要先推完 | 按事件种类计数 | 甲 |
| `ops.perf_problem_orders` | `money.perf_cases`，和 `orders.perf_events` 合成一份 | 首次发现日期取两边早的那个 | 合并后的首日不晚于任何一边 | 甲 |
| `ops.ship_node_requests` | `shops.ship_node_requests` | 全搬，`pending` 的先去平台查清 | 没有悬着的 | 甲 |
| `ops.node_validations` | `shops.ship_nodes` 的“最近一次认它是几点” | 只搬时间 | 每家店都有一个平台认的仓 | 甲 |
| `ops.report_requests` | `listings.report_requests` | 只搬 T 日还没下载完的 | 没下载完的逐条查 | 甲 |
| `ops.cursors` | 只搬 `recon_done:<店>`，进 `money.statements.state`；其余丙 | 这里有、账单表里没有的账期也要建一行，不然会当成新账期重拉 | 每店账期列表相等 | 甲 |
| `ops.dedupe` | `audit:tro_brand`、`audit:tro_expand`、`cleanup:brand_asin`、`cleanup:brand_scrape` 进 `review.done_marks`；`order_audit:screenshot` 跟着 `collect.files`；`maintenance:submitted` 近 20 小时的进 `listings.listings` 的 `set_*` 列；`cleanup:brand_pending` 不搬 | 漏了第一样，第一天会把老的侵权品牌全部重报一遍（[review.md](./review.md) 8.2） | 每个范围计数 | 甲 |
| `ops.cleanup_seen_categories` | 整张归档，丙 | 现在没有程序读它 | 无 | 丙 |
| `ops.scrape_batches` | 不搬 | T 日没跑完的批次，由新采集重新采 | 列出没跑完的批次 | 丙 |
| `ops.audit_scrape` | 不搬 | 审单缺采集的，新系统重新请求 | 待审单里缺采集的逐条重新请求 | 丙 |
| `ops.scrape_failures` | 近 14 天的进 `catalog.offers` 的 `outcome`、`reason`、`tried_at`；其余丙 | 让补采的 14 天冷却接得上 | 近 14 天的 ASIN 数相等 | 甲 |
| `ops.runs` | 不搬 | 归档里查 | 无 | 丙 |
| `ops.rate_events` | 不搬 | 停旧到开新隔 1 小时以上，小时额度自然清零；按天算的那个搜索额度只有跟卖和人工查商品用（`workflows/match_listing.py:91`、`workflows/product_query.py:91`），跟卖停了 3 天 | 开新之前查一眼近 1 小时是 0 行 | 丙 |
| `ops.feishu_sync_state` | 不搬 | 不再往飞书写 | 无 | 丙 |

`ops.dispositions` 里“正在做”的，逐条看：

1. `ops.feed_items` 里这一条还没有结论的，是“在路上”（`sent`），按 6.4 节补记它那次提交。
2. 回执已经有了、`catalog.product_events` 里还没有 `delete_verified` 或 `delete_not_effective` 的，是“等核对”。新表没有单独的状态，也写 `sent`，它那次提交照样补记，补完当场把旧回执抄上、收口。下一次整店核对会把它变成“确认没了”或“没生效”。
3. 已经有 `delete_verified` 的是“确认没了”（`gone`）；有 `delete_not_effective` 的是“要人看”（`look`）。

旧系统对删不掉的商品会停用、删除一起交（`refdata/schema.sql:1765-1771`），新表一个商品只许一条没了结的。同一个 SKU 两样都在路上的，合成一条，动作写删除，停用记在 `detail` 里；两次提交照样各补记一次。数行数时把合并掉的加回去。

### 2.7 `audit`：19 张表

除了 `audit.walmart_error_records` 带店名要进团队表，其余全部进 `shared`，都是平台规则和公共知识，和团队无关。

| 旧表 | 约多少行 | 新表 | 怎么变 | 时点 |
|---|---|---|---|---|
| `audit.audit_runs` | 很大，搬的时候数 | `review.product_audits` 只搬每个商品最后一次；其余丙 | 商品表上的结论和最后一次对不上的，列清单 | 甲 |
| `audit.audit_hits` | 没核实 | `review.product_audits` 的 `hits` 列，只搬最后一次审核的命中 | 跟着上一行走 | 甲 |
| `audit.replay_results` | 没核实 | `review.audit_exam_results` | 当考试的老成绩 | 乙 |
| `audit.walmart_category_map` | 很多 | `review.category_map` | 全搬。里面有人工改过的，不能从头算 | 甲 |
| `audit.category_map_suggestions` | 没核实 | `review.category_suggestions` | 只搬没处理的 | 甲 |
| `audit.category_path_alias` | 没核实 | `review.category_aliases` | 照搬 | 甲 |
| `audit.amazon_taxonomy` | 搬的时候数 | `catalog.amazon_categories` | 照搬 | 甲 |
| `audit.amazon_node_paths` | 没核实 | `catalog.amazon_category_paths` | 照搬 | 甲 |
| `audit.walmart_pt_meta` | 搬的时候数 | `review.walmart_types` | 和 `catalog.risk_product_types` 合一张，冲突时严的那边赢，冲突逐条列出 | 甲 |
| `audit.walmart_pt_spec` | 不用数 | 不搬 | 审核判据 2026-08-21 起不再读它（`services/audit_rules.py:302-305`），只剩诊断在用。上架要的字段由官方 spec 文件重新拆（`spec_split`） | 丙 |
| `audit.pt_meta_change_log` | 没核实 | `review.walmart_type_changes` | 照搬 | 乙 |
| `audit.walmart_prohibited_policy` | 44 篇 | `review.policies` | 照搬。**人工写的几列不能从沃尔玛重抓回来**，单独核 | 甲 |
| `audit.blacklist_brands` | 没核实 | 不搬 | 退役的历史快照，2026-08-13 起没人读（`docs/db_schema.md:1294`）。搬了会把后来移出去的品牌又拉黑 | 丙 |
| `audit.phase0_blacklist_sellers` | 没核实 | 不搬 | 同上（`docs/db_schema.md:1296`） | 丙 |
| `audit.phase0_blacklist_asins` | 没核实 | 不搬 | 同上（`docs/db_schema.md:1296`） | 丙 |
| `audit.phase0_blacklist_amazon_cats` | 没核实 | 不搬 | 同上（`docs/db_schema.md:1296`） | 丙 |
| `audit.blacklist_brand_ip_stats` | 没核实 | 不搬，先看一眼 | 现在没有程序读它。`override_severity`、`override_note`、`override_by` 三列是人工改的，里面有值就先交给所有者看 | 丙 |
| `audit.violation_groundtruth` | 没核实 | 不搬 | 退役的考题，新考卷用 PR #165 那份 | 丙 |
| `audit.walmart_error_records` | 搬的时候数 | `board.old_problems`（只读归档） | 有店名和 SKU，是团队数据，带 `team_id`、`shop_id` 搬。审核那一块拿它出考题 | 乙 |

退役的四张黑名单快照里有、现用表里没有的条数，数一次写进核对单，给审核那一块看，不自动补回去。

### 2.8 旧库 14 个视图

视图不搬数据，只搬“算法”。每个都要有新系统里的对应查询，对照时拿它当答案。

`catalog.latest_snapshot`、`catalog.sku_aliases`、`catalog.product_risk`、`catalog.product_risk_store`、`catalog.status_changes`、`catalog.audit_listing_conflicts`、`catalog.feed_failures`、`orders.v_order_line_dupes`、`orders.perf_event_spans`、`orders.settlement_by_line`、`ops.v_scrape_failure_stats`、`ops.v_feed_error_stats`、`ops.v_store_timeline`、`ops.v_store_profile`。

其中 `catalog.audit_listing_conflicts`（审核判拒但还在架）是问题商品的数据源，`orders.v_order_line_dupes` 是搬订单时去重的依据，这两个必须先对上。

### 2.9 PR #164 带来的 3 张表

合并了才有，按合并处理，不合并就划掉。

| 旧表 | 新表 | 怎么变 | 时点 |
|---|---|---|---|
| `catalog.item_traffic` | `listings.listing_traffic` | 照搬。空表示没看到，0 表示看到了是 0，不许混 | 甲 |
| `catalog.rank_weekly` | `catalog.rank_weekly` | 照搬。这是按周收的，过去的周要重算只能靠快照，快照删了就算不回来 | 甲 |
| `catalog.season_terms` | `publish.season_terms` | 照搬 | 甲 |

PR #165 不加表，但会往事件和黑名单里补行，跑过 `feed_reject_backfill` 以后要重搬一次 `catalog.product_events`、`catalog.asin_blacklist`、`catalog.brand_blacklist`。

### 2.10 采集器的 12 张表

采集器是单独的库。它的说明写着 PostgreSQL 是正式用的那种（`采集器/README.md:30`），代码缺省也是（`采集器/common/config.py:36`），安装文档却写着不设就用 SQLite（`采集器/docs/local_macos_setup.md:6`）。先按 PostgreSQL 做；**生产上到底是哪种，由同事跑 `./move check` 时看一眼再定**。它的库由 `./move export` 一起带走，和运营库同一条路。

| 旧表 | 新表 | 搬不搬 | 时点 |
|---|---|---|---|
| `asin_data` | `catalog.products`、`catalog.product_details`、`catalog.offers` | 只补旧运营库里没有的 ASIN。字段全是文字，要先过采集器导出接口那层转换（采集器仓库里写导出的那个文件），库存“999”表示有货但没写几件，要变成“数量空、有货” | 乙 |
| `scraper.scrape_events` | `catalog.offer_obs` | 旧运营库已经每小时收过，不重复搬。只补“最后一次同步之后”的那一段，由最后一轮 `./move export` 带过来 | 甲 |
| `asin_changes` | 不搬 | 从 `catalog.offer_obs` 能看出来 | 丙 |
| `batches` | 不搬 | 没跑完的批次在新系统重建 | 丙 |
| `batch_asins` | 不搬 | 同上 | 丙 |
| `tasks` | 不搬 | 同上 | 丙 |
| `screenshots` | `collect.files` | 近 180 天审单用的，连磁盘上的图片文件一起搬；旧的 `file_path` 指采集器那台机器的磁盘。180 天是建议值，和 [collect.md](./collect.md) 4.3 节一致 | 乙 |
| `seller_discoveries` | `catalog.found`（跟着卖家搜索） | 近 90 天；没人用就不搬 | 乙 |
| `search_discoveries` | `catalog.found`（跟着关键词搜索） | 近 90 天，名次和是不是广告位要留 | 乙 |
| `scraper.scrape_outbox` | 不搬 | T 日确认已清空 | 丙 |
| `scraper.scrape_outbox_dead` | `collect.inbox` | 逐条看一眼，能救的救 | 乙 |
| `scraper.sync_meta` | 不搬 | 只抄下最后的序号，证明没漏 | 丙 |

采集器还有两样不在库里：线上那份 `runtime_settings.json`（重试间隔、默认邮编、总并发、总速度，不是代码里的缺省值）进 `collect.settings`，里面的代理和口令不带；同一文件里的定时采集加 `data/schedules/` 里的名单进 `collect.plans`（[collect.md](./collect.md) 第 8 节）。

### 2.11 eBay PR #89 的 11 张表

没合并，没在生产上跑，**没有真数据要搬**。结构由 eBay 那一块决定要不要。登记在这里，防止有人以为漏了：`ebay_auth.ebay_tokens`、`ops.ebay_api_usage`、`catalog.ebay_accounts`、`catalog.ebay_listings`、`catalog.ebay_brand_claims`、`ops.ebay_calls`、`audit.ebay_category_trees`、`audit.ebay_categories`、`audit.ebay_category_aspects`、`audit.ebay_category_map_suggestions`、`audit.ebay_category_map`。

合并进旧仓库并且跑过真授权的话，令牌要重新授权，不搬密文。

### 2.12 只为搬家、装机用过的旧工作流，不重写

它们的结果已经在上面的表里，跟着表搬过去就行。

| 旧工作流 | 干什么的 | 新系统里谁接 |
|---|---|---|
| `audit_import`、`asin_blacklist_import`、`cleanup_history_import`、`kpi_history_import`、`order_history_import`、`audit_history_fold`、`audit_reason_backfill`、`node_backfill` | 当年从更老的系统搬数据，或给存量补一次 | 不接。`server/move/` 是新的一次性搬迁 |
| `feed_reject_backfill`（PR #165） | 历史被拒理由补一次 | 不接。合并并跑过以后重搬三张表，见 2.9 |
| `category_blacklist_import`、`catmap_import` | 首次灌数据、事故后回灌 | 黑名单和类目那两块的导入页面 |
| `sku_normalize` | 给旧事件补 ASIN | 不接。T 日最后一次备份前跑一次，新系统写入时就带商品编号 |
| `db_init`、`init_data_root` | 建表、建目录 | `erp install` 和 `erp update`，开发时是 `./dev setup` |
| `launchd_install`、`skill_export` | 装定时、给智能体生成任务说明 | 不接。新系统的定时在数据库的后台任务里 |
| `backup` | 每天 02:00 备份，留 14 天 | 第 5 步重写，切换前就要有，并且恢复过一次 |
| `ping_stores` | 逐店测连通 | 店铺页的“测试连接” |
| `egress_preview` | 看每家店从哪连出去 | 店铺列表的“连接”写着走自己的代理，还是走哪个登记过的出口 |
| `order_center_cleanup` | 建库时清一次飞书订单表的烂行 | 不接 |

---

## 3. 只在飞书里、不在任何数据库里的数据

### 3.1 必须取出来的

取法：由同事在旧机器上敲 `./move export`，它用旧仓库 `api/feishu.py` 的 `list_records` 取多维表格、`sheet_values_rows` 取电子表格，和旧库一起加密、送走、核对。店铺凭证表的密钥和代理那五列不在里面，单独走 `./move shops`。订单中心几张表里的买家姓名、电话、街道、邮箱，取的时候就遮掉。飞书有月度配额，用完报 99991403，重试没用（`api/feishu.py:113`、`:198`），所以 T-2 天先导一份，T 日 10:00 只补差异。T 日那次要在取消「启用」之前做：店铺凭证表里“哪些店启用”以这一份为准，小店除外，它照旧启用。

| 飞书表 | 里面有什么是别处没有的 | 去哪 | 怎么核对 |
|---|---|---|---|
| 店铺凭证表 | 店名、启用随 `./move export` 走。ClientId、ClientSecret、代理类型、IP 地址或域名、端口、IP 登录账号、IP 登录密码（`registry/resources.py:1688` 起）只走 `./move shops`：当场加密，明文不落盘、不上屏，新机器解开直接写进加密的列 | `shops.shops`、`shops.shop_keys`、`shops.proxies`（加密存） | 每家店在新系统点一次“测试连接”，Partner ID 和 `ops.store_kpi_daily.partner_id` 一样。启用的家数等于 T 日 10:00 那份勾着的加上小店，停用的家数等于那份没勾的减去小店。代理只填一半的单独列出，整家店不连（`CLAUDE.md` 安全红线）。没填代理的，要选一个登记过的出口，不选不能测试连接，也不能启用 |
| 上下架限额表 | 19 列全在这里：店铺、fba区间1、fba区间2、FBM区间1、FBM区间2、上架限制、下架限制、库存特殊要求、目标销售额、目标订单、单店最大在线数、配送限制、类目1、类目2、类目3、配送时长限制、维护仓库、商品上限、最大库存（`registry/resources.py:1590-1665`） | `shops.haul_rules`、`shops.shop_rules`、`shops.shops` 几列、`submit.switches.daily_cap`（逐列去处看 [shops.md](./shops.md) 2.7 节） | 每家店每一格逐格比。“没填”和“填了 0”分开：旧系统里最大库存留空和填 0 都是不限（`services/store_limits.py:107-112`）。“下架限制”例外，新系统的数是新定的（删除 200、停用 100），不和旧表比 |
| 采购方 | 采购方、配送方式、价格区间起、价格区间止、汇率、是否启用。审单每次现读，不入库 | `orders.order_rules` | 拿 200 个历史订单行重算限价，逐行一样 |
| 黑名单邮编 | 整张表都是，只有 A 列，没有表头，每次现读不入库 | `orders.order_rules` | 行数相等，九位的收敛到前 5 位 |
| 订单中心-采购信息 | 程序只写 `order_line_id`，**其余列全是人填的**。仓库里没有列名清单，没核实，先用 `list_fields` 拉表头 | `orders.purchases`，认不得的列原样进 `extra`。填过实际采购方的单，算人已经点了通过，记一条“导入：已采购”（[orders.md](./orders.md) 第 8 节） | 有内容的行数相等，金额合计差 0.00 |
| 订单中心-主订单表 | 同上，程序只写 `order_line_id` | `orders.purchases` | 同上 |
| 订单中心-销售订单 | 人填的采购数量、币种、“采购方”（实际用谁）、“建议采购日期” | `orders.purchases` | 有值的行数相等 |
| 订单中心-销售订单(审核列) | “产品截图”附件，库里只存了飞书的文件编号（`workflows/order_audit.py:1098`） | `collect.files` | 保留期以内的把文件下载下来，不能只搬编号，飞书表删了编号就打不开 |
| 上架表 | 人填的“登记日期”“查询编码”，和还没上架的行（待办） | `publish.list_tasks` | 按“是否上架”乘“上架结果”分组，每组行数相等。搬之前让人清一遍 |
| 跟卖表 | 人填的 UPC、售价、重量、店铺，还没处理的行 | 不搬，导出存一份 | 停旧之前没处理的行为 0 |
| 商品停用删除表 | 人填的店铺、SKU、停用或删除、原因，还没处理的行 | `submit.removals`，来源“人点的”。没写停用还是删除的，先让人写清楚，不能替他当成删除 | T-1 天 15:00 旧系统最后处理一次，之后还没处理的行数，等于搬进来的行数 |
| 产品分配表 | 人填的 ASIN，还没分配的 | 不搬，导出存一份 | 停旧之前没分配的行为 0 |
| UPC池 | 刚填进去、还没同步进库的新号 | `listings.upcs` | 飞书表没有状态为空的行 |
| 黑名单品牌总表 | 刚填进去、还没同步的品牌 | `review.shared_blocklist` | 和库里取并集后相等 |
| 黑名单卖家店铺ID | 飞书为准 | `review.shared_blocklist` | 逐条相等 |
| 黑名单亚马逊类目 | 飞书为准 | `review.shared_blocklist` | 逐条相等 |
| 沃尔玛类目表 | 飞书为准，能不能卖、要不要资质 | `review.walmart_types` | 逐条相等 |
| PT上传模板_汇总 | 人在维护，程序只读 | 由上架那一块决定还要不要；不要就只归档 | 导出一份归档 |
| 店铺KPI | 更早的 KPI 历史，旧系统用 `kpi_history_import` 导过一次 | 不再搬，`ops.store_kpi_daily` 里有 | 抽 20 天比 |

### 3.2 飞书里只是抄一份的，不用取

库里有原件，飞书是给人看的，丢了不影响：在线产品总表、KPI看板-总览、KPI看板-历史、订单中心-售后订单、订单中心-绩效订单、订单中心-对账明细、黑名单ASIN、黑名单品牌(后台报错集成)、类目映射明细、维护记录。已经作废、只需归档的：上架登记表、下架登记表、错误商品记录。

例外：维护记录只追加，是人查“谁改过价”的习惯地方。搬不搬都不影响程序，但要在新系统的提交记录里能按 SKU 查到同样的东西，否则同事会找不到。

### 3.3 飞书和库之外的文件

| 在哪 | 是什么 | 怎么办 |
|---|---|---|
| `<DATA_ROOT>/.env` | 旧系统自己的密钥，还有业务数，见右边 | 旧系统自己的密钥不搬：飞书、大模型的，新系统另申请一份，由管机器的人写进各程序自己的设置文件，不进仓库。商标库是单独的库，新系统还要用它的话，要单独开只读账号。**业务数有三个**：`AMZ_IN_STOCK_QTY`（有货但不知几件时写多少，`services/amz_source.py:71`）、`MATCH_INVENTORY_QTY`（跟卖铺多少件，`services/maintenance_intents.py:788`）、`ALLOC_EXCLUDE_STORES`（哪些店不参加分配，`registry/resources.py:61-63`）。前两个代码缺省都是 10，生产上可能改过，没核实。T-14 天只读抄下真值，和新系统的数逐个对，不同的以生产为准，登进店铺规则、分配设置和 `shops.shops.in_plan` |
| `<DATA_ROOT>/frontend_scrape/latest.json` | 影刀机器人抓的卖家名和停售状态，旧系统里**只有这一个来源**（`registry/paths.py:83-93`） | 不搬。卖家名称用登记的 `seller_name`，能不能卖从平台状态推（[shops.md](./shops.md) 2.2 节）。文件随旧机器归档 |
| `<DATA_ROOT>/frontend_scrape/input.json` | 给影刀的店铺名单 | 不生成 |
| `<DATA_ROOT>/specs/` | 沃尔玛上架模板 | 由 `./move export` 随第一轮带来，以后只带变过的，由 `server/move` 导进 `review.walmart_specs`，**不进仓库** |
| `<DATA_ROOT>/backups/` | 14 天的备份 | 最后一份单独存，见第 9 节 |
| 店铺凭证的本地快照（在哪见旧仓库 `services/stores.py:218-234`） | 读不到飞书时顶替用的 | T 日清空，见 6.2 |
| `<DATA_ROOT>/reports/`、`logs/`、`locks/` | 报表、日志、锁 | 打包归档，不搬 |
| 仓库里 `refdata/walmart_rate_limits.tsv`、`refdata/walmart_slas.tsv` | 限速表、时限表 | 复制进新仓库，先查一遍里面有没有店名 |
| 仓库里 `refdata/policy_pages`、`refdata/specs`、`refdata/audit` | 政策原文、官方规范、考卷、关键词 | **不进新仓库**，新仓库是公开的，政策有几篇要登录才看得到，考卷是真实商品。由 `./move export` 随第一轮带来，以后只带变过的，只由 `server/move` 导进数据库，另进备份。新仓库的测试用编出来的几篇（[review.md](./review.md) 第 3 节） |

---

## 4. 对照

### 4.1 分两层比

一层比“算法”，一层比“拉到的数据”。两层混在一起，差了一条不知道该怪谁。

**A 层：同样的输入，结论必须一样。** 用旧库副本里的数据喂给新系统的规则，和旧系统当天的结论逐条比。快照、事件只增不改，按时间截到旧系统做决定的那一刻就行。`catalog.walmart_items` 是当天 13:00 那次整店核对的结果，13:00 以后到 02:00 没有别的整店核对（`registry/schedule.py` 的 `daily_report` 06:40、`product_chain` 13:00）。

比 13:00 那条链的结论，要用链一跑完（约 15:30）另补的那一轮差量，**不能用凌晨那一轮**。旧库的商品资料和审核结论是原地改的，13:00 以后每小时 50 分收采集、18:10 审核、20:00 上架都会改它们（`registry/schedule.py` 的 `product_ingest`、`audit_sheet`、`list_new`）。拿凌晨的副本重算 13:00 的结论，每天都会有一批说不清的差，“14 天连续全过”永远数不满。15:30 那份实在放不下，就只比 13:00 以后资料和审核都没变过的商品，剔掉的单独计数，剔掉超过一成那天不算过。

比 18:10 审核和 20:00 上架的结论（D12、D13、D16、D17），用 02:00 那份。做结论以后资料或审核又变过的商品，同样剔掉、单独计数。

**B 层：新系统自己从平台拉，和旧系统拉到的比。** 差异允许有，但每一条要能说清。

采集在对照期只由旧采集器做。它的结果每小时收进旧库的 `catalog.snapshots`，新系统从每天那一轮差量里拿同一份。够得着旧采集器的话，也能改从它的只读导出读（它的事件缺省留 30 天，停读太久要补全量），两样只开一样。只许调导出，别的一律不许碰。新采集器每天只采 2,000 个商品当样本，因为两边用同一个轮换代理，全量各采一遍会把流量和被拦的风险翻倍。

### 4.2 每天比什么，差多少算过

每天 04:00 跑，08:00 前出结果，写进 `core.compare_days`，不过的推送给所有者。小店从 T-21 天交给新系统那天起，下面 D1 到 D22 一项都不比，两边数个数时都先去掉它，它的对错看第 5 节。两边不是同一刻拉的，所以每一项都截到新系统最后一次拉取的时刻，之后变过的记录当天不比，第二天再比。

**取整只有一个口径。** 对照时新系统用旧系统的浮点 `round` 算，售价、限价、铺货量都要 0 差。改成十进制是切换稳定以后的事，单独做、单独比。做法见 [orders.md](./orders.md) 3.9 节。

| 编号 | 比什么 | 旧系统的答案在哪 | 层 | 每天算过的标准 |
|---|---|---|---|---|
| D1 | 店铺清单、在营状态 | 店铺凭证表「启用」 | B | 0 差 |
| D2 | 订单行（2 小时以前的） | `orders.order_lines` 的 PO 加 SKU。旧系统把同一单里同一个 SKU 合成一行，新系统按行号分开，比的时候新系统先按 SKU 加起来 | B | 少一条都不行；多出来的逐条说清 |
| D3 | 订单金额、数量 | 同上 | B | 每行差 0.00 |
| D4 | 订单状态 | 同上 | B | 最新一次拉取以后变的除外，其余 0 差 |
| D5 | 在架商品 | `catalog.walmart_items` | B | 差 0.1% 以内，逐条说清 |
| D6 | 现价、库存 | 同上 | B | 差 0.1% 以内，差的每条都要说得清：库存差的，两次拉取之间它有订单，或者旧系统对它有提交；价格差的，说得出是谁改的。说不清的算不过 |
| D7 | 退货退款 | `orders.return_lines` | B | 0 差 |
| D8 | 绩效问题单 | `orders.perf_events` 按 PO 加指标去重 | B | 0 差 |
| D9 | 账期和回款 | `ops.store_settlements`、`orders.settlement_lines` | B | 每店差 0.00 |
| D10 | 店铺日报每一列 | `ops.store_kpi_daily` | A 和 B | A 层除影刀抓的那两列外 0 差。B 层照 [shops.md](./shops.md) 第 7 节 D 组第 2 条：影刀两列不比；在线、有库存、无库存差 0.1% 以内；绩效 8 项两边拉的时刻不同，差的重拉一次核对，写得出原因不算差，说不清算不过；余额只有两次拉取之间出了结算的可以不同；其余 0 差。“累计回款”“新增问题单”从第 9 步接上那天起算 |
| D11 | 审单结论、限价、建议采购方 | `orders.order_lines.audit_status`、`audit_detail` | A | 结论 0 条说不清；限价 0 差。例外只有 [orders.md](./orders.md) 3.9 节表里第 1、2、5 条，单独列 |
| D12 | 商品审核 | `catalog.products.audit_status`、`audit.audit_hits` | A | 不用大模型的关卡 0 差。第三关旧系统存了回答（`services/audit_l3.py:960-985`），拿 `catalog.llm_cache` 里的旧回答再判，0 差。第一关、第四关旧系统不存回答（`services/audit_l1_llm.py:721`、`services/audit_l4.py:32`），按 [review.md](./review.md) 第 7 节比：发给大模型的全文逐字节一样；每天抽 50 个真跑，差的条数不比旧程序自己跑两遍多 1 个百分点以上。“旧系统放、新系统拒”的逐条给人看 |
| D13 | 类目匹配 | `catalog.products.walmart_pt`、`pt_source` | A | 有明确映射的 0 差 |
| D14 | 改价、改库存的建议 | `ops.dispositions` 里维护类的动作和目标值 | A | 目标值一样的 99.9% 以上，剩下的 0 条说不清。改标题的建议两边都应是 0 条 |
| D15 | 停用、删除的建议 | `ops.dispositions` 里 `delete`、`retire` | A | **新系统多出来的删除一条都不许有**；少的逐条说清。旧系统现在每天删除不封顶（`workflows/problem_product_cleanup.py:70`），比之前先把新系统的每日上限拿掉，否则差的全是上限造成的 |
| D16 | 上架候选和不上的理由 | `list_new --dry-run` 不能用（要联网），改比 `catalog.product_events` 的 `list_submitted` 和上架表“未上架理由” | A | 上了的 0 差；没上的理由种类 0 差 |
| D17 | 定价和铺货量 | 旧系统提交时的数 | A | 0 差 |
| D18 | 分配：品牌归哪家店 | `catalog.claims` | A | 0 差 |
| D19 | 黑名单新增 | `catalog.asin_blacklist`、`catalog.brand_err_hits` | A | 0 差 |
| D20 | 回执怎么读 | `ops.feed_items`、`ops.feed_effects` | B | 见 4.3 第 3 步 |
| D21 | 采集 | 同一个 ASIN、同一个邮编，30 分钟以内两边各采一次 | B | 价格一样的 98% 以上；“空”被写成 0 的 0 条 |
| D22 | 登记簿、同款组号、UPC 的每小时同步 | `catalog.listing_sources`、`catalog.variant_groups`、`catalog.upc_pool` | B | 行数、作废数每小时相等；落后超过 2 小时就提醒 |

D14、D17 里有一类单独列，不算差：**有货但不知道几件的**。旧采集器把它填成 999，新系统存成“数量空、有货”，写本店最大库存，没设写 10（[upkeep.md](./upkeep.md) 3.7 节）。

D14 说明：自动改标题旧系统 2026-09-05 起整路停了（`services/maintenance_intents.py:425-439`），沃尔玛收下了却不生效，每天白烧额度。新系统照样关着，对照期和切换都不开。恢复要先做完两件事，写在 `services/maintenance_intents.py:434-437`。

0.1%、98%、99.9% 这三个数是盘点时定的起点，跑两周看实际分布再收紧，不许往松里改。

**算过几天才行：** 对照期一共 28 天，最后 14 天要连续全过。一天里某一项不过，查清是哪种：

- 新系统错了：改完，这一项从 0 重新数 14 天，别的项不受影响。
- 旧系统错了、新系统对：所有者签字，这一条以后不算差。
- 时间差或平台自己变了：写明，不算差，但同一种原因连着 3 天超过 20 条就要改比法。
- 没查清：按新系统错了算。

### 4.3 会动店铺的动作，怎么不动店铺就证明算得一样

五步，前四步不碰真店：

1. **该不该做**：D14、D15、D16 证明建议一样。
2. **交上去的内容一样**：在一台断网的机器上，用旧仓库拼提交内容的函数（`api/feeds.py:100` 的 `build_payload`、`services/mp_mapper.py:848` 的 `build_orderable`、`:913` 的 `assemble_mp_item`）和新系统的，对同样的输入各拼一份，逐个字段比。只调这几个函数，不跑整条工作流，因为旧工作流的空跑也会联网读飞书和沃尔玛。每种动作比 1,000 个商品，0 差；故意改的字段列出来签字。
3. **平台回话读得一样**：每天抽旧系统前一天的 200 个提交编号，新系统自己去平台读一遍明细（只读），结论和 `ops.feed_items` 比，0 差。这一步用的是真回执，比编的可靠。
4. **出乱子时不会重复交**：用假沃尔玛测，每种都要有测试：发到一半断网、发完没收到回话、5 秒后才回话、电脑睡 5 分钟、恢复昨天的备份、同时点两次。标准：同一批内容在平台那边生效的次数永远不超过 1 次；不清楚的一律停在“不明”。
5. **真做一遍**：小店，第 5 节。

对照期总闸 `submit.gate.is_open` 在 T-21 天之前一直是关的，`submit.submissions` 一行都不许有。T-21 天起为了小店要打开，全库只有这一个总闸，没有“某家店除外”；别的店靠 `submit.switches` 挡：没填 `handed_over_at`、没放行，数据库不让交。那几格（`handed_over_at`、`handed_over_by`、`cleared_epoch`）网页写不了，只有 `erp shop allow` 能填，所以在网页上点错一下，打不开旧系统还在管的店。每天查一次，除小店外出现一行提交就停对照查原因。算出来的内容只存成文件，和旧系统的比完就留 14 天。

### 4.4 两边同时拉一家店会不会挤爆

**会。** 官方按“店乘接口”限速（官方 Rate limiting 页写“按卖家账号分配”），新旧用同一套凭证就是同一个额度。旧系统的限速写在自己的 `_RATE_BUCKETS`（`api/_client.py:254-310`），新系统的写在 `新/server/platforms/walmart/client.py:43-51`，两边数值一样，各数各的，加起来会超。所以新系统每个接口登记两个数，写在用它的那个平台小文件夹里：完整的（full，就是“新系统现在”那一列，换过去以后用）和让路的（share，最后一列）。每家店看 `shops.shops.quota` 用哪个，缺省是让路，只有 `erp shop take`、`erp shop return` 能改，不用发版：

| 接口 | 官方 | 旧系统上限 | 新系统现在 | 加起来 | 让路的数 |
|---|---|---|---|---|---|
| 在线商品，带条件 | 60/分 | 55 | 55 | 110，超 | 4/分 |
| 在线商品，不带条件 | 300/分 | 250 | 250 | 500，超 | 40/分 |
| 库存列表 | 200/分 | 180 | 180 | 360，超 | 15/分 |
| 订单列表、单个订单 | 5,000/分 | 3,000 | 3,000 | 6,000，超 | 500/分 |
| 店铺信息、仓库列表 | 50/分 | 40 | 40 | 80，超 | 5/分 |
| 退货列表 | 50/分 | 46 | 还没做 | | 3/分 |
| 提交明细（只读） | 5,000/分 | 3,000 | 还没做 | | 100/分 |
| 单个商品 | 900/分 | 800 | 还没做 | | 50/分 |
| 沃尔玛搜索 | 200/分，带规格的每天 1,000 | 180，每天 950 | 还没做 | | 10/分，带规格的每天 40 |
| 回款报表 | 15/分 | 12 | 还没做 | | 2/分 |
| 对账文件 | 100/分 | 80 | 还没做 | | 10/分 |
| 店铺绩效（16 个接口，各算各的） | 每个 1/分 | 1 | 还没做 | 2，超 | 1/分，只在 08:30 到 09:30 跑，旧系统早上那条绩效跑完以后 |
| 建报表 | 每种报表每小时 1 份（估的，PR #164 真跑时第二份仍被拒） | 1 | 还没做 | 2，超 | **0**，直接读旧系统下载好的结果。只拿 1 家店在 22:00 试通一次 |
| 报表查询、下载 | 20/小时 | 18 | 还没做 | | 10/小时，只在 22:00 到 23:00 |
| 所有提交类接口 | 各不相同，多数每小时 10 次 | | 还没做 | | **0** |

让路的数加上旧系统上限，都不超官方。绩效和报表查询两行加起来会超，靠错开时段。

**前提是旧系统同一时刻只有一个进程在拉这家店。** 它的在线商品、库存、订单、退货这几样是每个进程各数各的（`api/_client.py:316-330`），两条命令一起跑，自己就会超。所以 11:00 到 12:30 不许人手动跑旧系统的 `catalog_sync`、`daily_report`、`maintenance`。新系统开拉前先查 `ops.runs` 有没有正在跑的，有就等它完。提交、建报表、绩效这些按小时或每分钟 1 次的，旧系统是在库里合起来数的，没有这个问题。

**撞上会怎样：** 平台回 429，旧系统按平台说的时间等，最多重试 3 次，还不行这家店当天算“缺席”，下游的改价和删除自动绕开它。店不会受伤，但旧系统那家店当天不维护。

**错开时段**，比改小上限更管用。旧系统的固定时段在 `registry/schedule.py`。下面的钟点也跟着 `quota` 走：让路的店用这些，交给新系统的店用正式的：

| 新系统拉什么 | 对照期多久一次 | 几点 | 躲开谁 |
|---|---|---|---|
| 新订单和变过的订单 | 30 分钟一次（现在代码是 10 分钟，`新/server/jobs/schedule.py:32`） | 每小时 05 分、35 分 | 旧系统 20 分的订单链 |
| 订单整段核对 | 每天一次 | 03:10，不变 | 02:00 备份 |
| 在线商品和库存 | 每天一次（现在是每小时 25 分轮六分之一的店，`新/server/jobs/schedule.py:55`，其中 13:25 那批正撞旧系统最忙的时候） | 11:00 开始，12:30 没拉完就停，明天再来 | 06:40 和 13:00 两次整店核对 |
| 退货 | 每天一次 | 22:00 | 每小时 20 分的退货 |
| 绩效、店铺状态 | 每天一次 | 08:30，旧系统早上两条都跑完以后 | 06:40 和 07:30 |
| 回款、对账 | 每周三一次 | 22:00 | 周三 08:00 |

对照期各种拉取的时段只看这张表，别的几份不各写一份。对照期的提醒发到单独的测试群，免得和旧系统的混在一起；已经交给新系统的店（考试的小店）从第 1 天起发到正式群，那是它唯一的提醒。

放在 11:00 还有个好处：离旧系统 13:00 那次最近，中间旧系统不改价不删除，两边差异最少。

算一遍够不够：一家 3,000 个商品的店，在线商品不带条件每页 1,000 条，4 次；库存每页 50 条（`api/inventory.py:113`），60 次，每分钟 15 次，4 分钟拉完。4 家店同时拉，平均一分钟拉完一家。按启用的店数算一遍，不超过 90 分钟的窗口才行。

**守住旧系统：** 新系统收到任何一次 429，这家店这个接口今天就不再拉，不重试。每天从 `ops.runs.summary` 第一行数旧系统的缺席店数，比接上真店之前 14 天的平均数多，就把新系统停一天查。

**从哪连出去。** 有代理的店用自己的代理；没填代理的店选一个登记过、核对过的出口。没选的、核对不上的，对照期就先不接，见 [../18-deploy.md](../18-deploy.md) 第三节。

### 4.5 换令牌会不会让另一边失效

**没核实。** 官方四页（取令牌、认证、认证排错、限速）只写令牌有效 900 秒，没有一句说换新令牌会不会让旧的作废。旧仓库 `docs/legacy_survey.md:114` 写“允许多个令牌并存”，没给出处。

旁证倾向于不会：旧系统令牌只存在进程内存里（`api/_client.py:134`），每条链是不同进程，每小时 20 分、30 分、每天 13:00 都会同时各换各的令牌，文档里没有互相踢下线的事故。两边都有“收到 401 就重新换一次再试”（`api/_client.py:709-729`）。

接第一家真店那天（第 5 步）测 5 分钟，写进记录：

1. 换令牌 A，用 A 调一次 `GET /v3/token/detail`，应是 200。
2. 换令牌 B，再用 A 调一次。还是 200：不互相影响，照常对照。变成 401：互相踢，对照停下，改成新系统向旧系统要令牌，或者只跑 A 层。
3. 5 分钟后再用 A 调一次，确认不是延迟生效。

---

## 5. 最后一道考试：一家小店整店交给新系统

**这件事和所有者说的“切换之前新系统对真店只读”字面上不一致，要所有者点头才做**，见 [../20-decide.md](../20-decide.md)。建议做。不做的话，切换那天就是这套提交程序第一次对真平台发东西，而且一次面对全部店铺。

### 5.1 和“搬一条停一条”有什么不同

| | 搬一条停一条（所有者已经否了） | 小店 |
|---|---|---|
| 怎么分 | 一个动作一个动作换，每家店两边都有份 | 一家店整店归新系统，其余店整店归旧系统 |
| 同一家店谁说了算 | 两个系统，容易打架 | 只有一个 |
| 旧系统要改吗 | 要加“某动作不跑”的开关 | 不用，取消「启用」就行 |
| 多久 | 几个月 | 21 天 |
| 目的 | 逐步替换 | 只考试，不提前换第二家 |

旧系统做不到“某家店的某个动作不跑”：维护的执行件只能选某一类或某一家（`workflows/maintenance.py:6-7`），整店停只有「启用」一个开关（`services/stores.py:67`）。所以单位只能是整店。

### 5.2 取消「启用」会连带停掉什么

「启用」没勾，`load_stores` 就不给出这家店（`services/stores.py:204`、`:406`）。连带：

| 停掉的 | 出处 | 新系统要接上 |
|---|---|---|
| 拉订单、售后。没有新订单进来，审单也就没得审 | `workflows/order_sync.py:72`、`workflows/returns_sync.py:52` | 要，当天接上 |
| 整店核对，它的商品在旧库里冻结成“还在架” | `workflows/catalog_sync.py:178` | 要。看旧库报表时记住这家店的数不准 |
| 查提交结果。在途的提交再也没人查，过期限加 24 小时后记成“没法读”或“提交未确认” | `workflows/feed_poll.py:448`、`services/feed_track.py:700-706`、`:823-829` | 在途的补记进新系统接着查，见 5.4 |
| 改价、改库存、停用、删除、上架、跟卖、清旧仓、修 SKU 锁死、改码 | `workflows/maintenance.py:415`、`workflows/problem_product_cleanup.py:258`、`workflows/product_clear.py:306`、`workflows/list_new.py:1937`、`workflows/match_listing.py:116`、`workflows/node_clear.py:156`、`workflows/sku_locked_heal.py:284`、`workflows/sku_migrate.py:821` | 要。改重量的 `weight_fix` 也会停（`workflows/weight_fix.py:257`），它是一次性的，新系统不接 |
| 维护和问题商品的扫描，已有建议会被撤 | `workflows/maintenance_scan.py:265`、`workflows/problem_scan.py:794` | 要 |
| 为这家店推采集 | `workflows/product_refresh.py:114` | 要，新采集器从这天起真干活 |
| 日报、KPI、绩效、回款、拉 `item_id` | `workflows/daily_report.py:605`、`workflows/perf_problems.py:114`、`workflows/settlement_sync.py:137`、`workflows/item_id_sync.py:293` | 要。旧日报从这天起少一家店，看合计要加上新系统的 |
| 分配不再给它分货，它占的品牌还占着 | `workflows/alloc_plan.py:304`、`workflows/alloc_stores.py:87`、`workflows/claim_audit.py:101` | 小店只上已经归它的品牌 |

不受影响：审单和商品审核认的是“在册”不是“启用”（`workflows/order_audit.py:1427`、`workflows/product_audit.py:1590`）；其余店照常。会多出一条“启用变化”事件，等级是高（`services/store_config.py:356-359`），`store_watch` 会推一条提醒，这是正常的。

两个坑：

1. **本地快照会让店复活。** 旧系统读不到飞书时，会退回用本地快照（在哪见 `services/stores.py:218-234`）。取消启用后如果没有成功读过一次飞书，下次飞书抖动，旧系统会拿着旧快照又去动这家店。所以取消后**马上跑一次 `ping_stores`**，再打开快照确认里面没有它。
2. **考试期间谁也不许跑 `store_release -p dead=1`。** 它按“没勾启用”认死店，会把小店的品牌占用放掉，并把它全部商品标成下架（`workflows/store_release.py` 开头说明）。写进当周的交接说明，并把这条命令从智能体能跑的清单里拿掉。

### 5.3 选哪家店

全部满足才选：

- 在架 200 到 800 个商品，每天 1 到 10 单。太小考不出东西，太大错了疼。
- 有自己单独的代理，不和别的店共用。
- 只有一个仓。
- 店铺和回款状态都正常，近 30 天没有绩效警告。
- 没有在途的改码、没有在等 24 小时的 SKU、没有正在建的仓。
- 不在规划外名单里（`registry/resources.py:61-66` 那个变量）。

具体哪家由所有者从符合的清单里点。清单由智能体查库生成，只发给所有者，不写进仓库。

### 5.4 怎么交接（T-21 天，约 3 小时，第 3 天才交第一个）

1. 12:00 开始，赶在 13:00 那条链之前。查旧库 `ops.feed_log`、`ops.feed_items`，列出这家店没落定的提交。昨天的改价、改库存这时都该有结论了，剩下的只会是停用、删除、上架。
2. 飞书取消「启用」，跑 `ping_stores`，打开快照确认里面没有它。
3. 把这家店的登记簿、UPC、同款组号、占用、旧事件搬最后一次（同事 `./move export`、`verify`、`send`，智能体 `erp move load --shop`），做 1.3 节四条核对（`erp move verify`）。
4. 没落定的按 6.4 节补记进新系统（先 `erp gate bump` 代次加一，再 `erp move pending --shop`），由新系统接着查。正好把切换那天要走的这条路先考一遍。
5. 给它一批从没进过旧 UPC 池的新号，新号只登进新系统。
6. `erp move start --shop` 写 `want`：知道货源的写“在卖”（`sell`），人工停用过的写“停”（`stop`），不知道货源的留“只看”（`watch`）。
7. `erp shop take`：这家店 `old_runs_it` 改成否，`quota` 改成完整额度，因为旧系统不再碰它。从这一刻起它的待办、菜单上的数、提醒都算真的，提醒进正式群；别的店每行标“练手，去飞书办”。
8. 第 3 天，只读跑过两天以后，`erp shop allow` 写 `submit.switches` 的 `handed_over_at`、`handed_over_by`、`cleared_epoch`。前两格空着，开关开不了（`schema/` 的 `submit.switches`），网页也写不了这三格。**填了 `cleared_epoch` 以后，这家店这个动作就不能再补记在途**，所以一定排在第 4 条后面。
9. 第 3 天，接着 `erp gate open` 开总闸，按 5.5 节一个动作一个动作开。别的店的开关打不开，没填交接。

### 5.5 21 天怎么跑

为什么是 21 天：删除最长 72 小时落定，停用后等 24 小时才能重上，回款两周一期。21 天能把“改价、停用、删除、上架、上架后再改价”走一整圈，也一定碰上一次回款。

| 天 | 开什么 | 每次多大 |
|---|---|---|
| 1 到 2 | 只读，审单 | 全店 |
| 3 | 改库存 | 1 个，确认后 10 个，再全店 |
| 5 | 改价 | 同上 |
| 9 | 停用，再“恢复在卖”一次，证明停用回得来 | 1 个，10 个，之后按每日上限。恢复成过一次之前，停用和删除一样要管理员点头 |
| 11 | 删除 | 1 个，10 个，之后按每日上限。前 10 个人逐个看过理由再放 |
| 14 | 上架 | 1 个，10 个，之后每天 20 个。放最后，因为一上架就有新 SKU 和新 UPC，退回最麻烦。跟卖不考，切换以后再做 |
| 15 到 21 | 全开，按正式的节奏跑 | 正式 |
| 21 | 按第 7 节的退回包把它“退回”一次给副本库，不动真店，只核对能不能退 | 全店 |

没有“改文案”：自动改标题照旧关着，见 4.2 节。

每天看：提交次数和平台收到的次数相等；没有一次重复提交；“不明”的 24 小时内查清；改完的价和库存第二天在平台上看得到；没有一条“按规则不该删”的删除；这家店的订单、退货没有漏。

**考砸了怎么办：** 关掉这家店的全部开关，等在途落定；`erp gate close` 关总闸，不关做不了退回包；`erp move pack --shop <小店>` 做退回包，把打印的编号和口令念给同事；同事敲 `./move unpack <编号>`，输口令装上；`erp shop return <小店>` 还给旧系统，最后重新勾「启用」。这也顺便考了退回包。改完重新考，21 天从头数。

---

## 6. 切换

### 6.1 切换前必须全部是“是”

| 问题 | 谁答 |
|---|---|
| 旧系统每条工作流、每张飞书表、每个采集能力，都有新系统的去处或写明不要了，总表是 [../12-coverage.md](../12-coverage.md) | 智能体对清单，所有者看 |
| 对照最后 14 天连续全过 | `core.compare_days` |
| 小店 21 天过了（如果做） | 第 5.5 节 |
| 两次演练过了，第二次停机到可用 4 个半小时以内，退回 1 小时以内 | 第 6.3 节 |
| 旧仓库改动登记表没有“没看”的行，已冻结 14 天 | 第 8 节 |
| 排队要上架的商品已经用新规则审过。旧结论全是旧版规则审的，不先审，切换后一个都上不了架（[review.md](./review.md) 8.1）。要审几个、多少钱，T-14 天先数给所有者看 | `library.team_products` 里待审的数 |
| 新规则比旧规则多判“不能卖”的在售商品，单子所有者看过了 | T-14 天那张单子 |
| 同事都用新系统审过单、查过商品，会看“失败”在哪 | 所有者 |
| 每家店的每日停用、删除上限填好了：删除 200、停用 100，切换头一天各 50。没填数开不了停用和删除。旧系统原来的缺省是停用加删除合起来 300（`services/dispositions.py:116-118`），2026-08-28 起停着，现在不封顶（`workflows/problem_product_cleanup.py:70`）；新系统两样分开填，合起来还是 300 | 所有者定数，见 [../20-decide.md](../20-decide.md) |
| 提醒发得出去：新系统出错能主动通知到人 | 智能体故意弄坏一次试 |
| 新采集器单独采完过一遍全部在售商品，2 小时以内 | 第 6.3 节 |
| 新系统的每日备份在跑，并且真的恢复过一次 | 智能体 |
| 旧系统正在用的业务数（3.3 节 `.env` 那一行）逐个对过 | 智能体，对不上的给所有者看 |
| 旧系统的定时逐处对过清单，更早一代的程序也查过（6.2 节） | 智能体 |
| 最近 14 天，平台那边没有一笔两套系统都不认得的提交（6.2 节） | 智能体 |

这里有一条不是，就往后推一周，不带病换。

### 6.2 停旧系统，要停干净

旧系统的定时分好几处，漏一处就会两边一起动店（`docs/legacy_survey.md:884` 记过这个坑）：

| 在哪 | 有什么 | 怎么停 | 怎么知道停了 |
|---|---|---|---|
| 电脑自己的定时（launchd） | 4 条：`feed_poll`（每小时整点和 30 分）、`store_watch`（45 分）、`order_chain`（20 分）、`product_ingest`（50 分）。另有影刀一条 `com.walmartapi.yingdao` | `launchctl unload -w` 对应的 plist，`workflows/launchd_install.py` 装的时候打印了原命令 | `launchctl list \| grep com.walmartapi` 一条都没有 |
| 智能体的定时任务（现在是 GPT 或 Codex，`docs/legacy_survey.md:1923`） | 10 条：`backup` 02:00、`item_id_sync` 05:00、`daily_report` 06:40、`order_daily` 07:30、`product_chain` 13:00、`blacklist` 15:00、`product_clear` 15:00、`audit_sheet` 18:10、`list_new` 20:00、`settlement` 周三 08:00（`skills/walmart-schedule/REGISTER.md`） | 在那个智能体的定时任务列表里逐条关掉 | 导出任务列表，逐条看是“已停” |
| 更早一代的旧程序 | 清单在旧仓库 `docs/legacy_schedules.md` 的 A、B 两节。按说早就停了，没核实。其中有一条的调度在哪当时没找到 | 照清单逐条看，还在跑的停掉 | 定时列表、进程列表和智能体任务列表里都没有它们 |
| 更早一代的后台程序 | 清单在旧仓库 `docs/legacy_schedules.md` 的 C 节，有几条会写沃尔玛。所有者说过没启用，没核实 | 照清单在进程列表里找，有就停 | 进程列表里没有它 |
| 兜底一：这一代旧系统 | 上面几处万一漏了 | 凭证表「启用」**全部取消**，跑一次 `ping_stores` | 返回“无有效店铺”，本地快照是空列表 `[]`。从这一刻起，漏网的定时拿不到任何一家店，交不了东西。推采集、写建议它还会做，见 6.5 节小步 3。**只对 `WalmartAPI-Contral` 有用** |
| 兜底二：更早一代的那些 | 它们自己另存着店铺密钥，不看飞书的「启用」，也不读这个 `.env`，兜底一挡不住 | T-14 天起先按上面两行查一遍；T-7 天把它们存密钥的地方逐处挪走。在哪、怎么挪单独说，不写在这里 | 旧程序读不到密钥；进程列表里没有它们 |

**再加一条不靠“我们以为停了”的证据。** T-14 天起每天一次、T 日停旧满 1 小时以后再一次，对每家店只读查 `GET /v3/feeds`。沃尔玛那边有、旧库 `ops.feed_log` 和新库 `submit.submissions` 里都没有的提交编号，先排除两种：旧系统记着“提交未确认”、没拿到编号的，按时间和件数对上；同事在沃尔玛后台手工传的，问本人。两种都不是，就是还有别的东西在动这家店。有一个就停下来找，**这家店不许开闸**。单个改价、改库存不走这种提交，查不到，这一条盖不住它们。

核对全部通过以后（6.5 节小步 9），把旧系统的 `<DATA_ROOT>/.env` 改个名，旧程序就读不到飞书凭证；本地快照又是空的，一家店都连不上。这是防止有人顺手跑旧命令。不能改早了：导飞书最后一次差异、跑最后一次备份都要用它。退回时改回原名。

紧接着同事敲 `./move freeze` 锁住旧库，这是第二道：`alter database` 把旧库的缺省改成只读（`default_transaction_read_only`），断开已经连着的，再用旧程序自己的账号试写一行，写不进去才打印“锁住了”。旧程序用哪个账号连库，`./move check` 会写出来。只收回写的权限不一定拦得住，缺省只读都拦得住。它只是缺省值，程序自己能改回来，旧程序没有改它的地方，所以够用；真正挡住的还是“旧程序停了、`.env` 改了名”。退回时 `./move unfreeze`，试写成功才算打开。

**不能误停的**：还有别的项目的定时，和沃尔玛运营无关，清单在旧仓库 `docs/legacy_schedules.md:25-29`。还在跑的先别动，结果每周导进黑名单页一次，见 [../14-defaults.md](../14-defaults.md)。

**影刀**：切换当天关掉每日任务，程序留 14 天不卸，不给新系统供数。退回时重新打开。

取消「启用」之前先把“现在勾了哪些店”导出存好，就是 T 日 10:00 那份，退回时照着勾。

### 6.3 演练

演练在单独的库上做，不碰真店，不停旧系统。演练库用单独一份设置文件，沃尔玛、亚马逊、飞书、AI 的地址全写本机假的；建好敲 `erp confirm --rehearsal`，程序启动时看到是演练库，平台、采集、提醒、AI 的地址有一个不是假的，就不启动。不敲 `./move shops`，库里要是有真密钥，搬进来当场换成假的。总闸那三条命令在演练库上真敲，17:00 之后只对假沃尔玛走。

第一次（T-10 天）：同事在旧机器上真导一轮差量送过来，把 6.5 节从小步 4 到小步 12 走一遍，每步掐表。取消「启用」、停定时、改 `.env` 这几样会停旧系统，只对着清单念一遍，不真做。过关：核对全部通过；搬第二遍改动 0 行。

第二次（T-5 天）：全程走一遍，最后加上退回：在新库里造 500 条假提交、100 个新 SKU、50 个新 UPC，生成退回包，灌进 `old_rehearsal`，用旧仓库的代码断网跑一次规则，看它认不认得这些 SKU。7.1 节“先做这六样”也真做一遍，掐表。都在拷贝上做：`old_rehearsal`（`./move freeze`、`./move unfreeze`、`./move unpack` 都加 `--env`，在它上面真敲）、拷出来的一份 `.env`、一张测试用的飞书表、一台采集机，不碰旧系统正在用的。

`old_rehearsal` 怎么来：第二次演练前，同事在旧机器上 `createdb old_rehearsal`，再用 `pg_restore` 把旧系统最近一份备份装进去。和旧库在同一个 PostgreSQL 里，旧程序的账号照样能用；硬盘空出和旧库一样大的地方；挑旧系统没跑大链的时候装，练完删掉。`./move` 看到设置文件标着演练，第一行先打印“这是演练”，再看连上的是哪个库，是正式旧库就停。

**采集满负荷单独练一次（T-12 天夜里 23:00 到第二天 10:00）。** 对照期新采集器每天只采 2,000 个，切换后每天要把全部在售商品采一遍，采完马上要用来改价改库存，没练过就是赌。快慢照 [../18-deploy.md](../18-deploy.md) 第六节“三次放开”的第 1 次。选夜里，因为旧采集器的大活在 13:00、18:10、20:00；也因为 T-1 天夜里就是这个时段真采。过关：2 小时以内采完，没采到的每个都有原因，量出了一个跑稳的快慢；第二天 12:00 前采集机换回旧采集器，在线的进程数回到原样。采不完，或者没量出来，就不定换的日子。

时间上限：从 09:05 停旧到 13:30 开新，4 个半小时以内；其中搬迁和核对 2.5 小时以内。超了就把更多“甲”改成提前搬，或者推迟。

### 6.4 在途的提交怎么交给新系统

切换时总有几条没落定。不能丢下不管，也不能重新交一遍。

`schema/` 规定新提交只能从“准备提交”开始（`submit.submissions_guard`），唯一能补记“可能已经发过”的路，是“恢复备份以后”那条（`schema/` 第九段开头的说明）。借用这条路，三条命令：`erp gate close`、`erp gate bump`、`erp move pending`。里面做的是：

1. **先关总闸**，小店一直开着它。等小店“正在发”的变成 0，把小店“准备提交”的撤掉，再把 `submit.gate.epoch` 加一。代次一加，小店原来的放行也作废，要重新放（6.5 节小步 16）。
2. 旧系统每一条没落定的 `ops.feed_log`，插一条 `submit.submissions`，`epoch` 写旧代次，状态“准备提交”；它的每个 SKU 插进 `submit.submission_items`，并在 `submit.pending_changes` 占住。两张表每一行都要写是哪家店、对着什么（`about`，写法是 `listing:` 加新系统的登记编号），所以先要有登记：SKU 在 `listings.listings` 里没有行的，先补一行，货源写不知道，`listings.listings.want` 写“只看”。旧库没有存提交原文，`body_path` 指一份由 SKU 清单拼出来的说明文件，写明“旧系统交的，原文没有”；`content_hash` 不许空，用旧库那一行的编号算一个。`submit.submission_items.want` 也不许空：改价、改库存从旧库那条建议里抄目标值，停用、删除写动作名，都没有的写“旧系统交的，原文没有”。每一步都要写 `fact`（凭什么这么记），不写数据库不收。状态是 `pending`、`post_started_at` 又空着的，是确定没发出去的（`refdata/schema.sql:1157`），不补记，单独列出来。
3. 改成“不明”，发送次数记 1，**同时写到期时间**，不写数据库不收。起点用 `coalesce(post_started_at, updated_at)`，不许用 `created_at`：同一份内容重交时旧库重用原来那一行，`created_at` 可能是几个月前（`api/feeds.py:290-294`、`services/feed_track.py:228-229`、`:809-811`）。用错了，期限早就过了，新系统第一次检查就收成“确认不了”，放开商品，接着重交一遍。起点加上旧系统的期限：改价 15 分钟，库存 4 小时，上架、改文案、跟卖 24 小时，停用 48 小时，删除 72 小时（`services/feed_track.py:70-77`）。有 `feed_id` 的接着改成“已发”，写上编号。
4. 没有 `feed_id` 的，去平台按条数和 SKU 清单反查，查到的写上编号，到期查不到的收成“确认不了”。
5. 之后和平常的提交一样查、收口。占住的商品在收口之前，新系统不会再动它，不会重复交。
6. 补记的停用、删除会自动算进当天的 `submit.destroy_days`。停用 T+2 天、删除 T+3 天才开，补记占掉的 T 日名额不碍事。旧系统当天自己删完收口的，照理也要种进去，但只种没有补记的那部分，不然会算两遍；这张表只有触发器能写，要用建表账号种，按 UTC 日期记。照这份方案不用种：旧系统最后一次删除在 T-1 天下午，按 UTC 算不到 T 日，这个数应该是 0。不是 0 说明还有东西在删，先查。

核对：旧库在途的条数、SKU 数，等于新库“不明”加“已发”的数，再加上确定没发出去的。补记的每一行都有到期时间。一行都没有“补记时就已经过期超过 24 小时”的，有就逐条看，多半是起点取错了列。

### 6.5 步骤

选周二：周一旧系统正常跑完最后一条链，周三、周四、周五三个工作日用来逐个开动作，人都在。避开大促前后两周，具体哪天由所有者定。

**前几天**

| 时间 | 做什么 | 谁做 | 怎么知道成功 | 不成怎么办 |
|---|---|---|---|---|
| T-14 天 | 旧仓库冻结。生产机器跑的提交号记下来，确认等于冻结的那个，没有没提交的本地改动。只读抄下 `.env` 里三个业务数（3.3 节）。查更早一代的程序还在不在跑；从这天起每天查一遍平台上不认得的提交（6.2 节） | 旧机器上的由同事看、抄，查平台的由智能体做 | 提交号一致；三个数逐个对过；不认得的提交是 0 | 不一致先弄清差了什么，登记后再冻结 |
| T-7 天 | 导出全部定时任务的清单，和第 6.2 节表对一遍；不再发新的改码批次；更早一代的程序存着的店铺密钥全部挪走 | 同事在旧机器上导出、挪走，智能体对清单 | 现役 14 条加影刀一条，一条不多一条不少，更早一代的一条不剩；更早一代的程序读不到密钥 | 多出来的问所有者 |
| T-3 天（周六） | 当天 20:00 的 `list_new` 不跑，跟卖、`sku_locked_heal`、分配、选品都不跑；关掉 `audit_sheet` | 同事 | 周五 20:00 是最后一批上架；T-1 天上架、跟卖、改码、锁死停用四样在途都是 0 | 不是 0 就等，T 日往后推，不带着在途的上架搬 |
| T-2 天 | 预搬：全部甲类搬一遍，核对；飞书表先导一份；店铺密钥再送一遍 | 智能体先敲 `erp move open` 换一个新口令，同事敲 `./move export`、`verify`、`send`、`shops`，智能体敲 `erp move load`、`erp move verify` | 核对全过 | 改完再搬，不影响旧系统 |
| T-1 天（周一）13:00 | 旧系统最后一次改价、改库存、停用、删除。15:00 的 `product_clear` 和 `blacklist` 也照跑；都跑完以后关掉 `product_chain`、`product_clear`、`blacklist`；让同事把飞书表里要填的填完 | 同事 | 15:30 前跑完；之后 `ops.feed_log` 没有新的 `DELETE_ITEM`、`RETIRE_ITEM` | 没跑完就推迟 |
| T-1 天 23:00 到 T 日 10:00 | 新采集器把全部在售商品满负荷采一遍，照 T-12 天夜里练过的做。采集机先换过来大部分；旧系统这时只剩每小时 20 分的审单要用采集，留一台给它，T 日 09:05 停掉订单链，等它的在途批次采完、09:40 收完采集结果再换（[collect.md](./collect.md) 6.7 节第 7、8 条）。快慢照“三次放开”的第 2 次 | 同事换采集机上的程序，超级用户在“系统”页点“放开” | T 日 10:00 前采完，没采到的每个都有原因 | 没采完就把 17:00 改到采完以后，不拿旧数交 |

**删除和停用为什么不提前停。** 旧系统只要有一条删除建议挂着没落定，这个商品的改价、改库存、清零全部停（`services/dispositions.py:460-471`）；当轮被判“要删”的，也不再算改价改库存（`services/maintenance_intents.py:1306-1370`）。先停删除，亚马逊已经下架的、页面跳到别的款的，就会带着旧价旧库存一直卖，卖出去的单采购不到货。所以删除照跑到 T-1 天，没落定的（停用最长 48 小时，删除最长 72 小时）走 6.4 节补记。

停这么久的代价：删除从 T-1 天停到 T+3 天，约 4 天；停用从 T-1 天停到 T+2 天，约 3 天；上架从 T-3 天停到 T+6 天，共 9 天；改价从 T-1 天停到 T+1 天，比平时多空不到 1 天。上架停几天只是少上几件新货，不伤店，所以它最早停、最后开。断货商品的库存每天照样清零到 T-1 天，T 日 17:00 到 19:00 新系统接着清，中间隔 28 到 30 小时，平时是 24 小时。这几天里真有必须马上下架的违规商品，由人在沃尔玛后台手动下，并记下 SKU。

**T 日**

| 时间 | 做什么 | 谁做 | 怎么知道成功 | 不成怎么办 |
|---|---|---|---|---|
| 08:45 | 1. 确认早上 06:40 日报、07:30 绩效都跑完；`erp doctor` 看新机器 | 同事看旧的，智能体看新的 | `ops.runs` 都是成功；`erp doctor` 全是“好”，昨夜的备份在 | 失败的先补跑，推迟开始 |
| 09:00 | 2. 告诉同事停手：飞书表从现在起不要改 | 所有者 | 大家回话 | 有人没回，打电话 |
| 09:05 | 3. 停定时：智能体 10 条全关，launchd 停 3 条加影刀那条，**留 `feed_poll`** 继续查在途。留给旧系统的那台采集机先不动，等它的在途批次采完、09:40 收完采集结果再换，最迟 10:10 取消「启用」之前换过来。新机器上自动装差量的那条定时也停，从这时起由人敲 | 同事停旧的，智能体停新机器那条 | 第 6.2 节的查法；`com.walmartapi` 只剩 `feed_poll` | 停不掉的先结束它的进程，再把 `<DATA_ROOT>/locks` 里它的锁占住，让它起不来。**不能只靠取消「启用」**：旧程序读到一家启用的都没有时，当成读表出错，照样推采集、写建议（`services/stores.py:142-163`）。没停干净不往下走 |
| 09:40 | 4. 手动跑最后一次 `order_sync`、`returns_sync`、`product_ingest`、`upc_sync`、`risk_sync`、`sources_backfill`、`order_asin_normalize -p apply=1`、`sku_normalize -p apply=1`、`node_backfill -p apply=1`、`feed_poll` | 同事 | 都成功；`ops.feed_log` 里没落定的只有停用和删除，别的一条都没有 | 失败一条补一次，再失败看是不是能靠新系统自己拉补上 |
| 10:00 | 5. 导飞书最后一次差异，全部表：`./move export --only 飞书`。凭证或代理改过的，再敲一次 `./move shops`。凭证表、上下架限额表这一次就是最后一份，「启用」以这一份为准，存好，退回时照着勾。小店除外：它的勾 T-21 天就取消了，新系统里照旧启用 | 同事 | 每张表的行数和 T-2 天那份差多少说得清 | 导不出来就停在这一步。旧系统还没停死，直接恢复定时 |
| 10:10 | 6. 停 `feed_poll`；「启用」全部取消；跑 `ping_stores`。这以后不许再从凭证表导「启用」，这时每家店都是没启用 | 同事，所有者看着 | “无有效店铺”，快照是空的。不用停下来等，接着做下一步，11:10 回头再看：`ops.runs` 除了自己手动跑的快照和备份没有新行，旧采集器没有新批次。有，就停掉它，从小步 7 重做 | 快照没空就手动改名挪走 |
| 10:20 | 7. 跑旧系统最后一次 `backup`。备份文件改个名，去掉 `walmart_data_` 开头，放到备份目录外面，另存一份到别的磁盘。旧系统的备份会按文件名清掉 14 天以前的（`workflows/backup.py:37`） | 同事 | 备份能列出清单，两份大小一样 | 不成就再备一次，这步不过不往下走 |
| 10:40 | 8. 导最后一轮差量（`./move export` 接着做同一轮，10:00 导好的飞书表不再导）、`./move verify`、`./move send`，再 `erp move load`：装进 `old_copy`，比完整张表的指纹，再搬进新表，包括登记簿、同款组号、UPC 的最后一次同步 | 同事导和送，智能体装和搬 | 程序没有报错；新系统里启用的店数，等于飞书勾着的加上小店 | 出错的那张表修好重跑，函数能重复跑 |
| 12:10 | 9. 核对：`erp move verify` 做 1.3 节四条、每张表的额外核对、金额。**全部通过以后，同事才把旧 `.env` 改名，再敲 `./move freeze` 锁住旧库，屏幕写“锁住了”才往下走。** 顺手从副本里导出一份旧系统没删成的名单，单独给人看：`ops.dispositions` 里动作是删除、状态是“建议”的 | 智能体出报告，所有者看结论，同事改名和锁库 | 全部通过；`catalog.offers` 的 `seen_at` 没有一行变早 | 13:30 前过不了，按第 7.1 节退回，改天再来 |
| 13:00 | 10. 6.4 节：`erp gate close` 关总闸，`erp gate bump` 代次加一，`erp move pending` 补记在途并写到期时间；数一遍旧系统今天新发出去的停用、删除 | 智能体 | 在途数两边相等；今天新发的停用、删除是 0 | 对不上的不开那家店 |
| 13:10 | 11. `erp move start`：先确认待交清单里没有还没装批的行，有就清掉。待删清单里只撤新系统自己算出来、还没发的（`planned`、`ready`）；从旧系统搬来的（人点的、SKU 锁死的、“要人看”的）一行都不动。小店的两张都不动。然后写 `want`：知道货源的写“在卖”，人工停用过的写“停”，不知道货源的留“只看” | 智能体 | 待交清单除了补记的在途和小店的，0 行。待删清单里没了结的，除了补记的在途和小店的，只剩搬来的那几样，个数和搬进来时一样，和在途合成一条的加回去再数。“在卖”里面货源是亚马逊、已发布、没缺席的个数，等于旧系统自动维护选得出来的个数（[upkeep.md](./upkeep.md) 3.6 节第 9 条），每家店相等，小店不比 | 对不上的那家店不放行 |
| 13:15 | 12. 逐店核对在途：旧库这家店没落定的，新库都补记了。再对每家店查一遍平台上不认得的提交（6.2 节） | 智能体 | 条数、SKU 数相等；不认得的是 0 | 对不上的那家店不放行 |
| 13:20 | 13. **所有者说“换”** | 所有者 | | 说不换就退回 |
| 13:30 | 14. `erp shop take --all`：全部店归新系统，限速换成完整额度，定时按正式的钟点；新采集器接手，马上把在售的再采一遍（“三次放开”的第 3 次）；飞书表改成只能看；同事登录新系统 | 智能体敲命令，超级用户点“放开”，同事改飞书表 | 30 分钟内每家店都拉过一次订单，没有连不上的店 | 某家店连不上先看它的代理或出口，别的店不等它 |
| 14:00 到 16:45 | 15. 只读跑。同事在新系统审单。新系统把今天该改价、该改库存的全部算出来给人看，不提交 | 同事、所有者 | 抽 100 个目标价和目标库存，人看着对；和昨天的比，变化超过 30% 的逐个看 | 不对就停在只读，查。旧系统还没东西要带回，随时能退 |
| 16:45 | 16. `erp shop allow` 逐店逐动作填 `handed_over_at`、`handed_over_by`、`cleared_epoch`，今天只填改库存；小店原来开着的动作全部重填 `cleared_epoch`。**填了以后，这家店这个动作就不能再补记在途** | 智能体填，所有者看名单 | 名单和小步 11、12 都对上的店一样 | 对不上的店不填 |
| 17:00 | 17. `erp gate open` 开总闸。开**改库存**：1 家店 1 个商品，打开开关以后在“在卖”页选它点“现在维护”。先用 13:30 以后这一遍的数，没赶上的才用 T-1 天 23:00 以后的，更早的一律不交，列出来 | 所有者说开，智能体敲命令，所有者点第一个 | 平台上看到库存变了 | 关掉，查，明天再开 |
| 17:30 | 18. 同一家店 10 个，再整店 | 同上 | 全部有结论，没有“不明” | 同上 |
| 19:00 | 19. 全部店开改库存。**该删、但删除还没放行的，先把库存改成 0**（[upkeep.md](./upkeep.md) 3.14 节第 4 条），不等 T+3 天。只因为新规则才判“不能卖”、所有者又没看过的，不动 | 同上 | 每家店拒绝率不超过旧系统前 7 天平均的 2 倍 | 超过的那家店单独关 |

**T 日之后**

每开一个动作，先 `erp shop allow` 逐店填它的 `handed_over_at`、`handed_over_by`、`cleared_epoch`，停用和删除还要在店铺页填 `daily_cap`，没填数据库不让开。

| 时间 | 开什么 | 步子 |
|---|---|---|
| T+1 天（周三）08:00 | 每周回款，新系统第一次正式跑 | 和对照期一样，只读 |
| T+1 天 10:00 | 改价 | 1 家店 1 个，10 个，整店，全部。旧系统最后一次改价是 T-1 天 13:00 |
| T+2 天（周四）10:00 | 停用 | 每家店先 10 个，看 1 小时；第一天每店上限 50 个 |
| T+3 天（周五）10:00 | 删除 | 每家店先 10 个；第一天每店上限 50 个。人逐个看过理由再放。不拿旧系统的名单来筛：它每天建议的当天就全交了，停下来时名单上剩的只有没删成的和那天没拉成的店，小步 9 导出的那份只给人单独看，不进新库 |
| T+6 天（周一） | 上架 | 前面几样稳了 3 天才开。1 家店 1 件，等到在线商品里看得到它，再 10 件，再整店，再全部。跟卖以后再做 |
| T+20 天 | 改码、修 SKU 锁死、清旧仓 | 上架稳了 2 周再开，第一次都由人点 |

自动改标题不开（所有者 2026-09-05 停的，见 4.2 节）。只有人能在商品页一件一件改内容。改重量是旧系统一次性的工具，不搬。

删除在上架前面开，是因为删错靠每店 50 个的上限兜住，之后是每天 200 个；上架一开，每天都有新 SKU、新 UPC 是旧系统不认得的，退回从这天起才变麻烦。

每开一个，看三样：有没有“不明”超过 1 小时，拒绝率，改完的第二天平台上的数对不对。三样有一样不对就关这一个动作，别的照跑。

---

## 7. 退回

### 7.1 到哪一步能怎么退

**只要已经取消过「启用」，旧系统启动之前先做这六样，顺序不能乱**（和 [../13-cutover.md](../13-cutover.md) 第七节是同一份，这里写清动哪样东西）：

1. `erp gate close` 关新系统的总闸。后台别停，等改价、改库存的回执收完再往下走：后台一停，就没人收回执。
2. `erp move pack` 现做一份最新的退回包，放进收件处等同事来取，屏幕上打印编号和取包的口令（管 24 小时，只取得到这一份），打电话念给同事。总闸没关，这条命令不做。凌晨自动生成的那份只用来试装，从来不放进收件处。
3. 同事敲 `./move unfreeze` 把旧库打开，试写成功才往下走：不打开，旧系统每条命令写运行记录就报错。旧 `.env` 改回原名：不改，读不到飞书，会退回去用本地快照，快照是空的，一家店都没有。
4. 飞书表改回能编辑。
5. 旧采集器恢复接新批次，采集机的地址指回去。不恢复，13:00 那条链推采集失败，整条停住。
6. 同事敲 `./move unpack <编号>`，输口令，装退回包。编号和口令就是第 2 样打印出来的那两个，对不上就停；装完条数对上。然后 `erp shop return --all`：全部店 `old_runs_it` 改回是，`quota` 改回让路，交接作废。

开总闸之前就退的，没有东西要带回，第 2 和第 6 样不用做。

然后才按导出的名单重新勾「启用」，跑 `ping_stores`，launchd 重新 load，智能体任务和影刀的每日任务重新打开。演练的时候这六样要真做一遍，掐表。

小店另算。**开总闸之前退的，小店不跟着退**：它的「启用」照旧不勾，敲 `erp shop return --all --except <小店>`，新系统退回对照时的样子（别的店只读，`quota` 改回让路），给小店重新 `erp shop allow`，总闸只为它一家重新打开。开了总闸以后退的，小店留下还是一起退，由所有者定；它不在 T 日 10:00 那份名单里，两种都要另外敲，不然两边都不管它。一起退的，勾名单时把它也勾上「启用」，它的退回包从 T-21 天交接那天算起，R1 到 R25 全灌：它早就有新 SKU 和新 UPC 了。留下的，和开总闸之前一样敲：`erp shop return --all --except <小店>`，重新 `erp shop allow`，再 `erp gate open`。下表说的是其余的店。

| 走到哪 | 怎么退 | 要多久 | 丢什么 |
|---|---|---|---|
| 小步 6 之前（「启用」还没取消） | 先把采集机的地址指回旧采集器，看到它们在线，再重新打开定时。不指回去，13:00 那条链没机器可采，会拿旧数往下算改价和清零 | 30 分钟 | 不丢 |
| 小步 6 到小步 17 之前（总闸没开，新系统还没向全部店发过东西） | 第 1、3、4、5 样，不用退回包。过了 13:00 才退的，旧系统当天那条维护链手动补跑一次 | 30 分钟，补跑另算 | 新系统里同事审过的单，要导出来补填到飞书 |
| 第 1 小时（T 日 17:00 起，只开了改库存） | 上面六样都做。这时退回包里主要是 R5、R6、R17、R21、R22 | 关闸 1 分钟；等回执最长 4 小时；其余 1 小时 | 不丢。没有新 SKU、新 UPC |
| 第 1 天到 T+5 天（加上改价、停用、删除） | 同上，另外灌 R2、R4、R7、R9、R12 到 R16、R18 到 R20、R24、R25；没落定的删除按 7.3 节带过去 | 灌包 1 小时，不等 72 小时 | 已经删掉的回不来。人工审核要重贴飞书 |
| T+6 天到 T+14 天（开了上架） | R1 到 R25 全部要灌，少一样都不许开 13:00 的链和 20:00 的上架 | 同上 | 最麻烦的一段。新 SKU 没登记进旧库，旧系统会给同一个商品再发新码，同店两条 |
| T+14 天以后 | 不退，往前修 | | 旧系统停了半个月，要带回的东西越来越多，绩效周期这些平台又不给重拉，退回去也不准 |

**什么时候该整个退回**（不是关一个动作就能解决的）：

- 有一次提交，平台收到了两遍，而且原因 2 小时内查不清。
- 删了按规则不该删的商品，超过 10 个，或者原因查不清。
- 全部店拉不到订单超过 4 小时。
- 数据对不上钱：有任何一家店的订单金额合计和平台差 1 美元以上且查不清。

只有一家店或一个动作出问题，关那一个开关，不退回。退不退由所有者定，智能体只给情况和建议。

### 7.2 退回包

切换后每天凌晨自动敲一次 `erp move pack --try`，共 14 天，只看装不装得上，不放进收件处；真退的时候，关了总闸现做一份，只认这一份。放在不进仓库的目录。内容是“从 T 日 10:20 到现在，旧系统不知道的事”，小店从 T-21 天算起。

**必须在旧系统任何一个定时打开之前灌完。** 登记簿要写成“已经有这一行，就把它的货源改成新系统的”，不许“有了就跳过”：13:00 那条链里的 `sources_backfill`（`registry/schedule.py:196-207`）会把不认识的在架商品先登记成“不知道”，跳过就等于没灌。

| 编号 | 带回什么 | 从新系统哪里来 | 放回旧系统哪里 | 不带回会怎样 |
|---|---|---|---|---|
| R1 | 新发的 SKU 和它的来源 | `listings.listings` | `catalog.listing_sources` | 旧系统把它当来路不明的商品：不改价、不改库存；被沃尔玛下架了照样删（`workflows/problem_scan.py:100-114`）；晚上 20:00 还会给同一个商品再发一个新码，同店两条（`workflows/list_new.py:346-352`） |
| R2 | 作废和换码 | `listings.listings` 的 `dead_at`、`replaces_id` | 同上的 5 个列 | 旧系统会拿死码去上架 |
| R3 | 同款组号 | `listings.variant_groups` | `catalog.variant_groups` | 同一组商品又发一个新组号 |
| R4 | UPC 的占用、用掉、烧掉 | `listings.upcs` | `catalog.upc_pool`；新注入的号也写进去 | 同一个号发给两个商品，平台拒收 |
| R5 | 已收口的提交和结论 | `submit.submissions`、`submit.submission_items` | `ops.feed_log`、`ops.feed_items`、`ops.feed_effects`。`ops.feed_log` 按“类型、店、指纹”唯一，已有的更新那一行，不插新的。小店从 T-21 天那批在途算起：旧系统查不到它的回执，早已在 `ops.feed_items` 里写成“没法读”“提交未确认”（`services/feed_track.py:700-706`、`:823-829`），要用新系统查到的真结论盖掉，不许跳过 | 旧系统不知道删过没有、要不要等；或者照着错结论重新处理一遍 |
| R6 | 没收口的提交 | 同上 | 见 7.3 | **重复提交** |
| R7 | 停用后等着重上的 SKU | `submit.removals` 里来源 `sku_locked` 的 `wait_until` | `listing.retire_cooldown` | 提前重上，平台拒 |
| R8 | 改码在途 | `publish.sku_moves` | `listing.sku_migrations` | 两边码对不上 |
| R9 | 商品事件：上架提交、停用提交、删除提交、删除已核验、码作废等 | 新系统的提交记录换算成旧事件码 | `catalog.product_events` | 旧规则靠它判断退过没有、是不是顽固 |
| R10 | 当天已停用、已删除的数 | `submit.destroy_days` | 不用单独带。旧系统按 `ops.dispositions` 的放行时间数（`services/dispositions.py:595-601`），现在上限又停着，所以只在恢复上限时要补 | 恢复上限的当天会多删一轮 |
| R11 | 品牌和商品占用 | `publish.claims` | `catalog.claims` | 同一品牌分给两家店 |
| R12 | 商品审核结论里和旧库不一样的 | `review.product_audits` | `catalog.products` 的 `audit_status`、`audit_reason`、`audit_detail`、`audited_at`、`audit_version`。至少带两种：新系统判“过”而旧库是 `rejected` 的；新系统判“不过”而旧库是 `approved` 的 | **会整批误删，删了回不来。** 旧系统每天 13:00 把“旧库判不过、还在卖”的直接删掉（`refdata/schema.sql:725-749` 的视图 `catalog.audit_listing_conflicts`，`workflows/problem_scan.py:725-770`），判过不过的它从不重审（`workflows/product_audit.py:240-256`、`:484-512`），每店上限现在又停着（`workflows/problem_product_cleanup.py:70`）。新系统改判“过”、上了架的，退回当天就全被删掉。见 [review.md](./review.md) 8.3 节 |
| R13 | 新拉黑的 ASIN | `review.shared_blocklist` | `catalog.asin_blacklist`。旧系统不从飞书读这张，要准备一个只加不改的补录脚本 | 旧系统会重新上架 |
| R14 | 新拉黑的品牌，和移出去的品牌 | `review.shared_blocklist` | 新拉黑的写进 `catalog.brand_err_hits`、`catalog.brand_blacklist` 和飞书黑名单品牌总表；移出去的要在旧库里人工删，因为旧系统的品牌只增不删（`services/risk_gate.py:7-9`） | 该拦的不拦，该放的不放 |
| R15 | 新拉黑的卖家、类目 | `review.shared_blocklist` | **必须写进飞书表**，库里那两张每天按飞书整张重灌（`risk_sync`），只写库第二天就没了 | 第二天被冲掉 |
| R16 | 店铺凭证、代理、限额、倍率、审单设置（采购方、价格区间、汇率、黑名单邮编）的改动 | `shops.shops`、`shops.shop_keys`、`shops.proxies`、`shops.shop_rules`、`shops.haul_rules`、`orders.order_rules` | 飞书店铺凭证表、上下架限额表、采购方表、黑名单邮编表。密钥和代理在包里是加密的，`./move unpack` 解开直接写进飞书，不落盘、不上屏 | 旧系统用旧密钥连，按旧倍率改价，按旧汇率审单 |
| R17 | 人审的结论、采购信息 | `orders.order_decisions`、`orders.purchases` | 每晚导成飞书采购信息表那几列，退回时贴回去 | 采购员重填，是这一包里人工最多的一样 |
| R18 | 新的账期、绩效 | `money.statements`、`money.settlement_lines`、`money.perf_cases` | `ops.store_settlements`、`orders.settlement_lines`、`orders.perf_events`、`ops.perf_problem_orders` | 平台过期就没了，不能靠重拉 |
| R19 | 类目映射、政策的人工修改 | `review.category_map`、`review.policies` | 同名旧表 | 修改丢失 |
| R20 | 切换以后的采集观测 | `catalog.offer_obs`、`catalog.offers` | `catalog.snapshots`，只要价格、库存、有货状态、运费、到货天数、配送方式、品相、时间 | **会误删**。旧系统“断货 15 天就删”只要求窗口两头各有一次观测（`services/maintenance_intents.py:294-303`），中间几天其实有货它看不见，就会当成一直没货 |
| R21 | 在途的停用、删除 | `submit.removals`、`submit.submissions` | `ops.dispositions`，状态 `executing`，见 7.3 节 | 同一个商品删两遍 |
| R22 | 20 小时内交过的价和库存 | `listings.listings` 的 `set_price_cents`、`set_stock`、`set_at` | `ops.dedupe`，范围 `maintenance:submitted`，见 7.3 节 | 整店重交一遍 |
| R23 | 新系统上过的商品在上架表里的结果 | `publish.list_tasks` | 飞书上架表：是否上架写 Yes，提交编号、上架结果、SKU 都写上；还在路上的写 Unknown。旧系统只领“是否上架”为空或 No、又没有提交编号的（`workflows/list_new.py:20-27`） | 当晚 20:00 再上一遍 |
| R24 | 新系统期间的建仓记录 | `shops.ship_node_requests`（第 9 步才建，建仓切换以后再做；那时还没有这张表，这一行就是空的） | `ops.ship_node_requests`，没结论的写成 `pending` | 建仓接口交两次就是两个仓 |
| R25 | 每天的店铺日报、店铺事件、人点的还没做的停用删除、类目准入改动 | `shops.shop_daily`、`shops.shop_events`、`submit.removals`、`review.walmart_types` | `ops.store_kpi_daily`、`ops.store_events`、飞书商品停用删除表、飞书沃尔玛类目表 | 日报缺天，月销售额和累计都会少；推过的提醒再推一遍；人点的没人做；类目准入第二天被飞书冲掉 |

不用带的：订单和退货，旧系统每小时重拉 45 天（`workflows/order_sync.py:75`、`workflows/returns_sync.py:55`）；在架商品和库存，旧系统整店核对会补。

退回包每天要试装一次：灌进旧库副本，跑 1.3 节四条核对。只在 T+14 天内做。

### 7.3 退回时还没落定的提交

旧系统防重复靠三样，三样都要带：

- `ops.dispositions` 里，同店同 SKU 同动作只能有一条没落定（`refdata/schema.sql:1772`）。挡的是停用和删除。
- `ops.dedupe` 里 20 小时内交过的同一个值（`services/maintenance_intents.py:648-697`）。挡的是改价和改库存。
- `ops.feed_log` 的内容指纹 `payload_key`（`api/feeds.py:206-210`）。它按整批内容算，换一批组合就不一样，挡不住单个商品。

新系统交的它都不知道，会把同样的内容再交一遍。所以：

1. 先关总闸，不再有新的提交。
2. 能等就等：改价 15 分钟、库存 4 小时就都有结论。
3. 等不及的停用、删除、上架，逐条写进旧库 `ops.feed_log`（状态 `submitted`，带 `feed_id`、`item_count`、`skus`、`post_started_at`）和 `ops.feed_items`（状态 `submitted`）。`payload_key` 用旧仓库那个函数、拿新系统存的提交原文算。旧系统的 `feed_poll` 会接着查。
   - 每个在途的停用、删除，在 `ops.dispositions` 写一行：`status` 是 `executing`，带 `feed_id`，`executed_at` 写真实提交时刻。
   - 20 小时内交过的改价、改库存，在 `ops.dedupe` 写一行：范围 `maintenance:submitted`，键是“店|SKU|类型|新值”，指定了仓的再加“|仓”。
   - `ops.feed_log.updated_at`、`ops.feed_items.submitted_at` 写真实提交时刻，不写灌包的时刻，不然期限从灌包那天重新算。
4. 新系统状态是“不明”、没有平台编号的，写成 `pending`，**同时必须写 `post_started_at`（新系统真正交出去的时间）、`item_count`、`skus`**，旧系统的对账才会去反查。`post_started_at` 空着，旧系统第一次对账就当“请求没发出”，直接记失败、放开内容，下一轮会再交一遍（`services/feed_track.py:694-697`）；`item_count` 空着就没法反查。同时照第 3 条写 `ops.dispositions`（`executing`）或 `ops.dedupe`，不然旧系统照样会重新建议、重新交。
5. 旧系统启动后的第一次 `product_chain` 只算不交：前六步（`catalog_sync`、`sources_backfill`、`product_refresh`、`product_audit`、`maintenance_scan`、`problem_scan`）照常真跑，它们只写建议、不向沃尔玛提交；最后两步（`maintenance`、`problem_product_cleanup`）先不跑，从 `ops.dispositions` 里把要删的逐条列出来。不能用 `--dry-run`：空跑不写建议，列出来是空的，看着像没事。新系统期间上的架、改过审核结论的，一条都不许在里面；有一条就先查 R1、R12 灌全没有。人看过，再跑最后两步。

---

## 8. 开发期间旧系统还在改，怎么不漏

### 8.1 基线

| 仓库 | 基线 | 说明 |
|---|---|---|
| `WalmartAPI-Contral` | main 52ac3d3（PR #163 合并后） | 新系统按它重写 |
| `amazon-scraper-v4` | main 8ee4bfb | |
| `wm-ebay`（PR #89） | 没合并，单独看 | |

生产机器上真跑的是不是 52ac3d3，没核实。第 5 步开始对照之前看一次 `git rev-parse HEAD` 和 `git status`。

已经知道、大概率会合并的两个：

| PR | 带来什么 | 新系统哪块要跟 |
|---|---|---|
| #164 | 3 个工作流 `season_sync`、`traffic_sync`、`store_review`；3 张表 `catalog.item_traffic`、`catalog.rank_weekly`、`catalog.season_terms`；`ops.report_requests` 多一种报表 `LISTING_QUALITY`；定时表没变，这三条是人或智能体每周跑 | 选品、每周复盘、报表、对照期限速（建报表额度） |
| #165 | 1 个一次性工作流 `feed_reject_backfill`；上架被拒的理由当场进事件和黑名单；文案清洗（`services/listing_copy.py`、`services/pfas_claims.py`、`services/profanity.py`）；审核规则版本从 `c.2026-09-03.6` 变成 `c.2026-12-24.1` | 审核、上架内容、黑名单、报错归类 |

两个都合并了，就把基线挪到合并后的提交，A 层对照从 0 重新数 14 天，因为审核和上架内容都变了。没合并的其他几个（采集器 #29、eBay #89）记在 [../12-coverage.md](../12-coverage.md) 第五节。

### 8.2 每次合并怎么登记

登记表在 [../12-coverage.md](../12-coverage.md) 第五节。旧仓库 main 每多一个合并提交，24 小时内登一行：

| 列 | 写什么 |
|---|---|
| 提交、PR 号、日期 | |
| 动了什么 | 哪条规则，旧数是多少，新数是多少 |
| 动了哪些表和列 | 没有写“无” |
| 动了哪些版本号 | `AUDIT_RULES_VERSION`、`ERROR_TAXONOMY_VERSION`、`FEED_SPEC_VERSIONS`、`FEED_DEADLINE_MINUTES` |
| 影响新系统哪一块 | 对应这个目录里的哪一份 |
| 状态 | 没看 / 不影响（写理由）/ 要改 / 改完了 |
| 用哪条测试证明 | 测试名 |

这张表在公开仓库里，不许写店名和真实数字。

### 8.3 机器检查，不靠人记

`server/cli.py` 加一条命令，读旧仓库的一份克隆（放在开发的机器上就行，不用和旧系统同一台），只读，每周跑一次，T-14 天起每天跑：

1. `git log 基线..main --first-parent` 里每个提交都有登记行。
2. 旧 `refdata/schema.sql` 里每张表、每个视图、每一列都有去处。表级的看第 2 节，列级的清单写在 `server/move/` 每个搬迁函数旁边。多一张表、多一列就报错。
3. 旧 `workflows/` 里每个文件都有去处。
4. 旧 `registry/schedule.py` 的任务和第 6.2 节的表一样。
5. 上面四个版本号和新系统里记的一样。
6. 旧 `registry/resources.py` 登记的每张飞书表都在第 3 节。

采集器同样做 1 和 2。

### 8.4 冻结

T-14 天起旧仓库不合并。店铺真出事必须改的，走三步：改旧系统、24 小时内登记、新系统跟上并重跑相关的对照项。跟不上，T 日往后推，不带着差异切。

---

## 9. 停旧以后怎么处置

| 东西 | T 日当天 | 之后 | 多久能删 |
|---|---|---|---|
| 旧库 `walmart_data` | 核对通过就 `./move freeze`，锁成只读（6.2 节） | 查老数据用 | T+90 天，并且归档备份已经恢复过一次、抽查 200 行没问题 |
| 最后一次备份 | 改名，存两份，在两块不同的盘。里面有收件人地址，两份都要加密 | 每半年恢复一次试试 | 2 年，和 [../13-cutover.md](../13-cutover.md) 第八节一致 |
| 旧仓库 | 停定时，代码不动 | T+14 天后归档成只读 | 不删 |
| 旧系统的定时文件 | unload，不删 | T+14 天后删 plist；智能体那 10 条任务删掉 | T+14 天 |
| `<DATA_ROOT>` 目录 | 清空店铺凭证快照，`.env` 改名 | T+14 天后删 `.env`、快照；报表和日志打包归档 | T+90 天 |
| 飞书表 | 全部改成只能看，表头写“已停用，去新系统” | T+14 天，店铺凭证表清掉密钥列（[shops.md](./shops.md) 第 8 节） | T+90 天，先整张导出归档。带附件的表先把图片下载完 |
| 旧采集器服务 | 停止接新批次，服务和库留着只读 | T+14 天停服务，这之前把要搬的截图搬完 | T+90 天 |
| 采集器的库 | 只读 | | T+90 天 |
| 影刀 | 关掉每日任务，程序留着不卸，不给新系统供数。退回时重新打开 | T+14 天后卸载 | T+14 天 |
| 旧库副本 `old_copy` | 停止每天补差量，留最后一份 | | T+90 天 |
| 旧机器上的搬家工具，和同事自己填的设置文件 | 留着，退回要用 | T+14 天后同事整个文件夹删掉，里面有旧库和飞书的口令 | T+14 天 |

T+14 天后还要做三件事：

- **ClientSecret 和代理密码全部换一遍。** 放在 T+14 天以后，因为这之前可能要退回旧系统，换早了两边都要改。
- **敲 `erp shop free`。** `submit.actions.old_on` 清空，以后新登记的店不用再填“已经从旧系统交接”。
- **敲 `erp move close`。** 搬家用的收件处关掉。

旧库只读留 90 天，和 [../13-cutover.md](../13-cutover.md) 第八节一致。

---

## 10. 和别的块的接口

**这一块给别的块：** 搬好、核对过的历史数据；每天补一轮差量的旧库副本；A 层对照的框架，每块自己写“比什么”；旧仓库改动登记表。

**这一块要别的块给：**

| 哪一块 | 要什么 | 什么时候要 |
|---|---|---|
| 数据库 | 第 2 节用到的表都建好；名字和别的块不一致时，以负责那块的为准，搬迁程序改映射。已经补上的：`listings.listings` 的 `source_kind`、`upc`、`gtin`、`wpid`、`walmart_type`、`reasons`，`listings.upcs` 的 `why`、`put_on`、`shop_id`、`product_id`，`catalog.product_details` 的 `manufacturer`、`category_path`、`category_ids`，`catalog.offer_obs` 的 `rank`、`rank_root` | 第 3 步 |
| 数据库 | `catalog.walmart_items` 的 `variant_group_id`、`variant_group_info`、`shelf`（沃尔玛货架类目）放进 `listings.listings.extra`（已补）。飞书在线产品总表有这几列，同事在看，导出时要带上。`currency` 不存，导出时写 USD，见到别的币种就提醒 | 第 5 步 |
| 数据库 | 已经写好的 `catalog.products`、`catalog.offers`、`orders.orders`、`orders.order_lines`、`listings.listings` 换成 `schema/` 的形状 | 第 3 步 |
| 店铺接入 | 限速按店切两档：`shops.shops.quota` 是让路还是完整；走 `schema/` 的 `shops.take_call`，几个进程合起来数。`shops.shops.old_runs_it` 标着旧系统还在不在管。两列只有命令行能改 | 第 5 步接真店之前 |
| 提交 | 预览只存文件，不建 `submit.submissions`；补记在途的程序；每个动作的开关页面 | T-28 天 |
| 审单、审核、维护、上架、分配 | 每条规则有一个“给输入、出结论、不联网”的函数，A 层直接调 | 各块写完就要 |
| 采集 | 新采集器写入的那一层（文字转数字） | 第 3 步 |
| 采集 | 把旧采集器的结果接过来的程序 | 第 3 步写好，第 5 步起天天用 |
| 提醒 | 出错能主动通知到人，不能只写在页面上 | 第 5 步 |

**几块之间说法不一样过的，已经这样定：**

| 哪里不一样过 | 定的 |
|---|---|
| 大模型的回答搬不搬 | 整张搬进 `review.ai_cache`，[listing.md](./listing.md) 和 [review.md](./review.md) 共用一张。旧表本来就是上架和审核共用 |
| 小时内用过的次数 `ops.rate_events` 搬不搬 | 不搬，停旧到开新隔 1 小时以上。按天算的只有带规格的搜索一样（`api/_client.py:256`），只有跟卖和人工查商品用，跟卖停了 3 天，停旧前一天也不许人工查 |
| 停上架、停改价、停删除各提前多久 | 按 6.5 节：上架 T-3 天（周六）；改价、改库存、停用、删除都是 T-1 天 13:00 最后一次 |
| T 日几点开始停 | 早上 09:05 开始。旧系统没删成的名单，小步 9 从副本里导出，只给人看 |
| 旧的提交结果账搬不搬 | 搬进 `board.old_feeds`。旧库 T+90 天就删，商品的历史页还要看它 |
| `board.old_problems` 谁来搬 | 搬迁程序搬那些报错，[upkeep.md](./upkeep.md) 那块用一次、看对不对 |
| SKU 锁死的等待记在哪 | `submit.removals`，来源 `sku_locked`，不另建表 |
| 影刀什么时候停 | 切换当天关掉每日任务，程序留 14 天，不给新系统供数 |
| 退役的几张黑名单快照 | 不搬，和 [review.md](./review.md) 一致。`audit.blacklist_brand_ip_stats` 有人工改判的列，归档前看一眼有没有填过 |

---

## 11. 要所有者定的

要所有者定的事在 [../README.md](../README.md) 第四节和 [../20-decide.md](../20-decide.md)，先照着做、不同意再改的在 [../14-defaults.md](../14-defaults.md)。
