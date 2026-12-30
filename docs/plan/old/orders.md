# 旧系统盘点：订单、售后、回款

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

这份写旧系统里订单、机审、采购登记、售后、绩效问题单、账单回款这几件事：每一样去哪，每条规则在旧代码哪一行，要建什么表，怎么算过关，切换时搬什么。第 4 步（待审订单、采购登记）和第 9 步（售后、绩效、回款、利润）照着它做；第 10、11 步搬数据看第 8 节。

盘的是 order_sync、order_audit、returns_sync、perf_problems、order_asin_normalize、settlement_sync、order_center_push、order_history_import、order_center_cleanup 九个工作流，飞书订单中心六张表、采购方表、黑名单邮编表，和本仓库已经写好的 `server/modules/orders`。文中“PR 1 已写”说的就是它。

出处写法：没有前缀的是旧仓库 `WalmartAPI-Contral`（main 52ac3d3）里的相对路径；`新:` 开头的是本仓库里的相对路径；`schema/` 是 [../schema/](../schema/)。表名以 [../03-database.md](../03-database.md) 第十节为准。时间都按团队设的时区。

页面的旧叫法对新名字：待审订单、订单列表、采购，都在“订单”页的标签里（要你定、要买、等单号……）；售后、绩效问题单，是订单页的“有售后”“有违规”两个标签；回款，是“账”；审核设置，是规则页的“审单”。机器说的写“建议买、建议不买、拿不准”，人定的写“买、不买”，下面说“通过、建议拒绝”的是旧叫法。

**先看这五件：**

1. 旧系统的订单这一块只读店铺，不确认订单、不回传单号、不取消、不退款。所以切换这一块没有“改坏店铺”的风险，风险全在“漏记”和“算错”。
2. 采购员每天在飞书里填的东西，三个仓库里都没有完整的列清单。这是这一块最容易漏的一样，要所有者导一份表头，见 [../20-decide.md](../20-decide.md)第一张表。
3. PR 1 已写的机审，限价有约 12% 的金额和旧系统差 1 分钱。原因和改法在 3.9。
4. `schema/` 里整单的金额、待审分类、状态怎么算，原来有三处不对，已经改好；还差的几处在 3.9 最后一张表。
5. 售后、绩效、账单、采购、利润，PR 1 里一行都没有，切换前要全部做完。

---

## 1. 做完能做什么

- 打开“待审订单”，每个新订单十几分钟内写好通过、建议拒绝或拿不准，写明成本、限价、采购方、标题像不像，带亚马逊当时的截图。点通过或拒绝，记下是谁定的。
- 通过的订单自动进“采购”页。采购员在这里填实际采购方、亚马逊订单号、数量、实付、单号，不再去飞书。
- “售后”“绩效问题单”两页写着每一单为什么退、为什么被算违规、现在还影不影响店铺。
- “回款”页按店、按账期看沃尔玛付了多少，点进去是每个订单行入了多少账。先只给团队管理员看，见 [../14-defaults.md](../14-defaults.md)。
- 每个订单行写着赚多少。缺采购价或者缺账单，就写缺哪样，不给一个看着像真的数。

---

## 2. 旧系统的每一样去哪

“切换前”一栏：必须 = 没有它不能切；以后 = 切完再做也不丢事；一次 = 只在搬数据时做一次；不要 = 新系统不需要。

### 2.1 工作流

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| order_sync | 每小时 :20 把每家店最近 45 天的订单整段重拉，写库，再写飞书 | 模块 `orders`。任务 `orders.pull_changes`（每 10 分钟拉变过的）、`orders.check`（每天 03:10 核对 45 天）、`orders.pull_all`（启用店铺时拉 180 天）。PR 1 已写，要补 3.9 的几处。页面“订单列表” | 必须 | `workflows/order_sync.py:69-167`；`registry/schedule.py:130-132`；新:`server/jobs/schedule.py:34-58` |
| order_audit | 每小时跟在拉单后面。查黑名单邮编，按收件邮编采亚马逊，判通过、建议拒绝、待人工；取截图；命中黑名单邮编的记一条店铺事件 | 模块 `orders` 的机审（`judge.py`、`review.py`）。任务 `orders.review`、`orders.review_all`。PR 1 已写判定和重采，缺截图和店铺事件。页面“待审订单” | 必须 | `workflows/order_audit.py:1547-1640`；`services/order_audit.py:342-525` |
| returns_sync | 每小时跟在机审后面，拉最近 45 天创建的退货单，展开到订单行 | 账那一块（`money`）。任务 `returns.pull`。订单页的“有售后”标签，订单详情里也看得到 | 必须 | `workflows/returns_sync.py:1-99`；`api/returns.py:23-64` |
| perf_problems | 每天 07:30 下载 8 项绩效的问题订单表，记首次发现日期、还影不影响、翻成一句中文原因 | 账那一块（`money`）的绩效部分。任务 `perf.pull`。订单页的“有违规”标签 | 必须 | `workflows/perf_problems.py:49-107`；`services/perf_reason.py:279-345` |
| order_asin_normalize | 每天 07:30 给没有 ASIN 的订单行补上 | 新系统的订单行直接指向商品。拉单时就认，认不出的由任务 `orders.link` 补：登记簿变了补一次，每天 04:00 扫一次。页面上人也能填 | 必须 | `workflows/order_asin_normalize.py:13-46`；新:`server/modules/orders/operations.py:312-332` |
| settlement_sync | 每周三 08:00 下载没拉过的账期账单，按订单行合计；顺手记这一期的应付总额 | 账那一块（`money`）。任务 `statements.pull`。账页 | 必须 | `workflows/settlement_sync.py:51-145`；`registry/schedule.py:163-165` |
| order_center_push | 手动把近 90 天的五类数据重推飞书 | 不要。网页直接读库，没有“推”这一步 | 不要 | `workflows/order_center_push.py`；`services/order_center.py:618-664` |
| order_history_import | 一次性把旧汇总表的历史订单导进订单表 | 不再从表格导。旧库里已经导好的行直接搬 | 一次 | `workflows/order_history_import.py:8-29,63-71` |
| order_center_cleanup | 一次性删掉找不到订单的售后、绩效、账单行 | 不要。新系统把对不上的单独放一张表，订单来了自动接上，不删也不丢 | 不要 | `workflows/order_center_cleanup.py:1-45` |

日报里和订单有关的一小段也要接住：日报每天 06:40 再拉一次“前一天 06:30 到当天 06:30”的订单补进库，并复核最近 7 天的订单数和销售额（`services/order_reporting.py:15-75`）。这个动作归日报那一块（[shops.md](./shops.md)），这一块提供取数口径，见 6.2。

### 2.2 飞书表

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 订单中心-主订单表 | 只有一列键，把另外几张表串起来。人工列和关联都在飞书里配 | 不要这张表。订单详情一页就把销售、采购、售后、绩效、账单放在一起。人工列如果有内容，并进采购登记搬过来 | 必须（先看表头） | `registry/resources.py:453-459`；`docs/feishu_tables.md:106-107` |
| 订单中心-采购信息 | 程序只补一列键，其余全归采购员填。**有哪些列，三个仓库都没登记** | `orders.purchases`，页面“采购” | 必须 | `registry/resources.py:461-466` |
| 订单中心-销售订单 | 31 个程序列，加人填的：采购数量、币种、采购方（2026-09-07 起人填实际的） | 程序列在“订单列表”和订单详情；人填的进“采购”页 | 必须 | `registry/resources.py:468-489`；`docs/feishu_tables.md:112,122-124` |
| 订单中心-销售订单(审核列) | 同一张表的 11 个审核列，加人填的“建议采购日期” | 机审结论在 `orders.order_audits`，显示在“待审订单”；建议采购日期进“采购”页 | 必须 | `registry/resources.py:496-508` |
| 订单中心-售后订单 | 27 列，含 keep-it 单（退款但不用寄回的） | `money.returns`、`money.return_lines`，页面“售后” | 必须 | `registry/resources.py:510-533` |
| 订单中心-绩效订单 | 12 列 | `money.perf_cases`，页面“绩效问题单” | 必须 | `registry/resources.py:535-545` |
| 订单中心-对账明细 | 16 列，同一订单行跨账期合并 | `money.settlement_lines`、`money.statements`，页面“回款” | 必须 | `registry/resources.py:547-560` |
| 采购方 | 人填 6 列：采购方、配送方式、区间起、区间止、汇率、是否启用 | “审核设置”页的采购方一栏。PR 1 已写，改一次加一版 | 必须 | `registry/resources.py:607-616`；新:`migrations/versions/0003_review.py:66-74` |
| 黑名单邮编 | 人填一列邮编，没有表头 | “审核设置”页的黑名单邮编一栏。PR 1 已写 | 必须 | `registry/resources.py:570-576` |

### 2.3 飞书每一列落在哪

飞书列名原样抄自 `registry/resources.py`。这张表给搬数据和验收用，一列都不能少。

| 飞书表 | 列 | 新系统哪一格 |
|---|---|---|
| 销售订单 | order_line_id | 不要。新的身份是店铺 + PO + 行号 |
| 销售订单 | 下单时间、店铺、采购订单号、预计发货时间、预计送达时间 | `orders.orders` 的 ordered_at、shop_id、po、ship_by、deliver_by |
| 销售订单 | 收件人姓名、电话、地址1、地址2、城市、州、邮编、国家 | `orders.orders` 同名列 |
| 销售订单 | 行号、SKU、来源码、商品名称、数量、商品金额、运费金额 | `orders.order_lines` 的 line_no、sku、product_id、title、qty、goods_cents、ship_cents |
| 销售订单 | 销售状态、状态更新时间、取消原因、行内退款金额、退款备注 | `orders.order_lines` 的 status（换成小写）、status_at、cancel_reason、refund_cents、refund_note |
| 销售订单 | 承运商、物流单号、物流链接 | `orders.order_lines` 的 carrier、tracking_no、tracking_url |
| 销售订单 | 审核状态 | `orders.order_lines` 的 verdict，加人定的 decision |
| 销售订单 | 拉取时间 | `orders.order_lines.updated_at` |
| 销售订单（人填） | 采购数量、币种、采购方、建议采购日期 | `orders.purchases` 的 qty、currency、supplier、plan_day |
| 审核列 | 脚本审核、限价、标题相似度、建议采购方 | `orders.order_audits` 的 reason 和 basis |
| 审核列 | 亚马逊单价、库存数量、配送方式、配送时长、卖家店铺名 | `orders.order_audits.basis`，存的是判的那一刻的值。PR 1 的 basis 里没有库存数量，要补 |
| 审核列 | 产品截图 | `collect.files` |
| 售后订单 | 唯一键、order_line_id | 不要。身份是 RMA（沃尔玛的退货单号）+ 订单行 |
| 售后订单 | RMA号、客户订单ID、退款方式、总退款金额、退货截止日期、退货创建时间、状态更新时间、客户姓名、客户邮箱、承运商、物流单号 | `money.returns` |
| 售后订单 | 行号、SKU、来源码、售后状态、退款状态、退货方式、退货原因、退货描述、数量、已退款数量、keep-it单 | `money.return_lines` |
| 售后订单 | 下单时间、店铺、采购订单号 | 从订单带出来，不另存 |
| 绩效订单 | perf_key、order_line_id | 不要。用新编号 |
| 绩效订单 | 指标类型、计入绩效、问题描述、绩效状态、统计周期、明细、拉取时间、店铺、采购订单号、下单时间 | `money.perf_cases`。问题描述现算，不存死；店铺、PO、下单时间从订单带 |
| 对账明细 | 入账状态、结算净额USD、商品销售额USD、实扣佣金USD、佣金率、原始佣金USD、佣金优惠USD、优惠计划、账期、结算日期、拉取时间 | `money.settlement_lines`，跨账期的合计存在订单行上 |
| 对账明细 | order_line_id、下单时间、店铺、采购订单号、行号 | 从订单带 |
| 采购方 | 6 列 | `orders.order_rules.body` 的 suppliers |
| 黑名单邮编 | 邮编 | `orders.order_rules.body` 的 zips |
| 采购信息、主订单表的人工列 | **没核实有哪些** | 认得的列进 `orders.purchases`；认不得的整格原样放进 `orders.purchases.extra`，一格都不丢 |

### 2.4 沃尔玛接口

| 接口 | 做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| GET /v3/orders | 按时间段拉订单 | PR 1 已写（新:`server/platforms/walmart/orders.py`），并进 `server/platforms/walmart/read.py` | 必须 | `api/orders.py:53-99`；限速 3000 次/分/店 `api/_client.py:278` |
| GET /v3/orders/{po} | 核对下单时间 | PR 1 已写。下面写“要写”的几样是另外的本事，在 `platforms/walmart/` 下面各放一个小文件夹 | 必须 | `api/orders.py:295-316`；`api/_client.py:279` |
| GET /v3/returns | 拉退货单 | 要写 | 必须 | `api/returns.py:23-64`；46 次/分/店 `api/_client.py:263` |
| GET /v3/insights/performance/{指标}/report | 下载 8 项问题订单表（xlsx） | 要写 | 必须 | `api/insights.py:71-90`；每项 1 次/分/店 `api/_client.py:306-310` |
| GET /v3/report/reconreport/availableReconFiles | 有哪些账期 | 要写 | 必须 | `api/reports.py:322-332` |
| GET /v3/report/reconreport/reconFile | 下载一期账单（压缩的 CSV） | 要写 | 必须 | `api/reports.py:335-367`；两个接口合用 80 次/分/店 `api/_client.py:277` |
| GET /v3/insights/performance/{指标}/summary、GET /v3/report/payment/statement | 店铺每天的绩效比率和本期回款 | 归日报那一块，见 [shops.md](./shops.md) | 必须 | `api/insights.py:46-68`；`api/_client.py:276` |
| POST /v3/orders/{po}/acknowledge、/shipping、/cancel、/refund，POST /v3/returns/{id}/refund | 确认、回传单号、取消、退款 | 旧系统从不调用，是人在沃尔玛后台做的。切换前不做，只在页面上提醒“快到发货时间、还没单号”。切换稳定以后再说；要做的话先做“确认”和“回传单号”，用采购页填好的单号直接发，取消和退款最后做，因为错了收不回来 | 以后 | `refdata/walmart_rate_limits.tsv:115-118,144`，都是 60 次/分 |

### 2.5 采集接口

旧系统审单用采集器的这几个接口。新系统里审单不调接口，走排采集的唯一入口 `catalog.public.want()`。

| 旧的 | 做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 建一批 | 一批 ASIN，每个带自己的收件邮编，要截图 | `catalog.public.want()`，用途写审单（只给待审订单用，商品审核补采另有一种），走最前面那条道，要截图 | 必须 | `api/scraper.py:161` |
| 插队 | 审单插队 | 审单那条道天生排最前 | 必须 | `api/scraper.py:299`；`workflows/order_audit.py:841-845` |
| 问进度 | 这批采完没有 | 采完那一刻直接排机审，不用轮询 | 必须 | `services/scrape_batches.py` |
| 失败明细 | 没采到的真实原因 | `collect.batch_log` 的 outcome 和 reason | 必须 | `workflows/order_audit.py:389-399` |
| 取一批的结果 | 把这批结果取回来 | 采集结果直接在 `catalog.offers` | 必须 | `api/scraper.py:447` |
| 截图清单 | 哪些截图好了 | `collect.files` 里有那一行，就是图已经到了；没有就是没到 | 必须 | `api/scraper.py:225` |
| 取图 | 取一张截图 | 存文件，路径记在 `collect.files` | 必须 | `api/scraper.py:270` |

### 2.6 手动参数变成页面上的什么

| 旧的 | 做什么 | 新系统里是什么 | 切换前 |
|---|---|---|---|
| order_sync 的 store、days、workers | 只拉一家店、改天数、改并发 | 店铺页“重新拉订单”，选天数，最多 180 天。并发程序自己管 | 必须 |
| order_sync 的 repair_order_date=PO 列表 | 按沃尔玛现在的值改写指定订单的下单时间，只收明确的 PO | 订单详情按钮“重新核对下单时间”，只用详情接口，改前改后都记下来 | 以后 |
| order_audit 的 stores、line、days、recheck=1 | 只审一家店、一行、改天数、已有结论的也重审 | 列表勾选后点“重新采、重新审”，一次最多 2000 行（PR 1 已写） | 必须 |
| order_audit 的 scrape、wait、push、repush | 这一轮采不采、等不等、推不推飞书 | 不要。采完自动接着审，没有飞书 | 不要 |
| order_audit 的 refill_shots、phase=screenshots 加 lines | 补截图，一次 1 到 50 行 | 订单详情按钮“补截图”，只补没有图的，等于带截图重采一次。图没按时到，采集那一块的检查任务会报出来 | 必须 |
| returns_sync 的 store、days、workers | 同上 | 店铺页“重新拉售后”，选天数 | 以后 |
| perf_problems 的 store | 只跑一家店 | 店铺页“重新拉绩效” | 以后 |
| settlement_sync 的 store、periods | 只跑一家、最多补几期（默认 6） | 店铺页“重新拉账单”，默认 6 期，可以选全部 | 必须 |
| settlement_sync 的 backfill_payouts=1 | 老账期重下一遍，只补应付总额 | 搬数据时查缺哪几期，缺的自动补 | 一次 |
| order_asin_normalize 的 apply=1 | 不写就只预览 | 不要。任务直接补，只补空的 | 不要 |
| order_history_import 的 file、apply、sheet、since | 导表格 | 不要 | 不要 |

### 2.7 PR 1 已写的页面动作

| 动作 | 现状 | 要补什么 |
|---|---|---|
| 待审列表分标签页，按最晚发货排，12 小时内的算紧急 | 有 | 改成按单上存好的那几个数查，见 4.1；标签照 [../05-orders.md](../05-orders.md) |
| 一批买或不买、8 秒内撤销、改回要你定 | 有，一次最多 2000 行，点两次只做一次 | 不用补 |
| 重新采、重新审 | 有 | 不用补 |
| 填 ASIN | 有，同店同 SKU 没定过的一起补 | 不用补 |
| 审核设置，改一次加一版 | 有 | 加“从表格粘贴”，给切换当天导入用 |
| 订单列表 | 有 | 加州、单号、有没有售后、赚多少的筛选；导出当前筛选 |
| 订单详情 | 有 | 加截图、采购、售后、绩效、账单、利润六块。前两块第 4 步做，后四块第 9 步做 |

### 2.8 不要了的，和为什么

| 不要的 | 为什么 |
|---|---|
| 六张飞书订单表和“推送、指纹、行编号”那一套（order_center_push、`ops.feishu_sync_state`） | 它们只为了让人在飞书看见数据。网页直接读库 |
| order_center_cleanup | 新系统不丢也不删对不上的行 |
| `order_line_id` 这种由 PO 和 SKU 算出来的编号 | SKU 改码后同一行会变成两行，旧系统专门建了视图去抓（`refdata/schema.sql:976-994`） |
| 列表接口“连续两轮一致才定稿”的下单时间规则 | 详情接口核对就够，PR 1 已经只用这一条。详情取不到就标“待核对”，下次再取 |
| 采集 20 分钟等待、批次落定稳 15 分钟、台账 24 小时收口 | 都是隔着接口问采集器才需要。新系统采完直接触发 |
| 黑名单地址、律所名匹配 | 所有者 2026-08-09 定过只看邮编（`docs/feishu_tables.md:74`） |
| 同一 ASIN 有几个收件邮编时拆成几批 | 采集器一批里一个 ASIN 只能有一个邮编才要拆（`services/order_audit.py:532-569`）。新的排队表按“商品 + 邮编”一行，不用拆 |

---

## 3. 必须照搬的业务规则

### 3.1 拉订单

1. 一个订单行按“店铺 + PO + 沃尔玛行号”认，SKU 只是一列。旧系统用 PO + SKU，因为绩效表有时只给 SKU（`docs/db_schema.md:637-650`）。绩效、售后、账单来的时候：先按 PO + 行号找，没有行号按 PO + SKU 找，再没有而这张 PO 只有一行就用那一行，还找不到就进 `orders.loose_rows`，不猜。“只有一行就用那一行”照旧系统的做法（`services/order_lines.py:1011-1039`）。
2. 没有 PO 号的订单不入库，报出来（`services/order_lines.py:165-169`）。
3. 时间段内没有订单，沃尔玛返回 404，算 0 单，不算出错（`api/orders.py:82,229`；[../04-shops.md](../04-shops.md)）。
4. 翻页位置是一整段地址参数，要整段接上去，不能拆开重拼。同一个位置再次出现就停下来，这一段算没拉完（`api/orders.py:36-50`；`api/returns.py:8-10,53-61`）。
5. 实收的单数要等于沃尔玛说的总数，而且 PO 不重复。不等就算这一段没拉完，不推进时间。旧系统在日报补单里是这样做的（`services/order_reporting.py:30-41`）。
6. 只能拉最近 180 天，一次最多 10,000 单。超过就把时间段切成两半（新:`server/platforms/walmart/orders.py:3,19-20`）。
7. 下单时间：列表接口每轮约 2% 的订单给错，会给成别的订单的时间，所以以详情接口为准，核对过就锁住不再改（`services/order_lines.py:452-475`）。将来的时间超过 1 小时拒收；早于 2020-01-01 当没有（`services/order_lines.py:130-153,503`）。下单时间比这一行的状态时间晚 1 小时以上，标“存疑”，不拒收（`services/order_lines.py:231-237`）。
8. 商品金额是**整行**的，把这一行里 PRODUCT 类的费用加起来；SHIPPING 类加起来是运费（`services/order_lines.py:88-97`）。
9. 最晚发货：没有预计发货时间就用物流里的发货时间；预计送达同理用取件时间。因为发了货的订单沃尔玛不再给预计时间（`services/order_lines.py:209-211`）。PR 1 的做法是保留发货前见过的、另存实际发货时间，这样更清楚，照 PR 1 的。
10. 物流链接优先用沃尔玛给的。没给就自己拼：UPS、FedEx、USPS 各有官网查询地址，其余用 17track（`services/order_lines.py:116-127,217`）。PR 1 没有这一步，要补。
11. 沃尔玛会把买家电话打码成全 0。全 0 不许盖掉已经有的真电话（`services/order_lines.py:439-450`）。
12. 内容没变的行不写，这样“更新时间”才是真的更新时间（`services/order_lines.py:510-541`）。
13. 一家店失败：别的店照常，跑完以后单独再试一次；还不行就点名。所有店都没拉到要报错，不许报成功（`workflows/order_sync.py:89-116,157-162`；`workflows/returns_sync.py:87-95`）。

### 3.2 机审

顺序就是优先级，先中先停。数字现在写死在 `services/order_audit.py:55-58`：0.75、1.08、9 天、0.9。

1. 收件邮编取前 5 位，“10001-1234”算 10001（`services/order_audit.py:138-147`）。在黑名单里：建议拒绝。这个结论定了就不再改，黑名单里删掉这个邮编也不改回来（`services/order_audit.py:359-362`；`workflows/order_audit.py:432-443,1589-1590`）。
2. 邮编不满 5 位：拿不准，写“没法按邮编采”。不知道货源：拿不准，写明缺货源。这两种不去采（`services/order_audit.py:365-376`）。
3. 限价一开始就算好。后面哪一步停下来，都给人看限价（`services/order_audit.py:353-356`）。
4. 没采到，而且在这一单等得起的时间里再采也没用的：建议拒绝。旧系统包括页面读不出、二次校验不过、卖家页找不到、跳到别的规格、页面 404（`services/order_audit.py:388-426`；`services/scrape_batches.py:69-74`）。其他原因（被拦、超时、验证码、切邮编失败、“说不清”）：拿不准，再采。**“页面读不出”和“二次校验不过”新系统故意改**：亚马逊拦截时页面常常就是这个样子，照旧规则会把好订单判成拒绝。改成先再采，采集那一块试完规定次数还不行，写拿不准。[../05-orders.md](../05-orders.md) 也这样写。
5. 采到了页面，但缺单价、配送方式或配送时长：拿不准，再采。先分清是不是“现在没人卖”：不可售、没有主推卖家、缺货，三种各说各的（`services/order_audit.py:432-452`；`97-131`）。
6. 标题相似度：两边去标点、小写、合并空格后比，保留 4 位小数，低于 0.9 是疑似不是同一个商品。有一边没标题，和相似度为 0 是两回事。标题不过的，后面照样算完给人参考，但结论一律是拿不准（`services/order_audit.py:265-285,454-482`）。
7. 配送时长满 9 天：建议拒绝。当天到是 0 天，不是没采到（`services/order_audit.py:484-488,24-26`）。
8. 到手成本 = 亚马逊单价 + 运费。运费没采到：拿不准，再采，不当成免运费（`services/order_audit.py:490-499`）。
9. 选采购方：配送方式一样，到手成本落在区间里（两头都算），几个都行就取汇率最低的。没有：拿不准（`services/order_audit.py:238-262,501-508`）。飞书文档写“按单价区间”是旧说法，代码按到手成本。
10. 区间只填一头也算：起空着当 0，止空着当没有上限。没启用、没名字、没汇率、止比起小的，跳过并报出几行（`services/order_audit.py:208-235`）。
11. 采购成本 =（单价 × 数量 × 汇率 + 运费）× 1.08，运费不乘汇率。限价 = 商品金额 × 0.75。成本大于限价：建议拒绝；相等算通过（`services/order_audit.py:292-317,514-525`）。这个“汇率”直接乘在美元单价上，再和美元限价比，所以它其实是折算系数，不是币种汇率。
12. 只审最近 3 天下单、没取消的（`workflows/order_audit.py:178,208-218`）。更早的不审，页面上也不许挂在“在审”里，见 3.9 最后一张表第 5 行。
13. 只用“这一单进来以后采的”价格，而且不超过 24 小时。旧系统出过事：借用了订单进来之前的采集（`workflows/order_audit.py:182,524-539`）。同一商品同一邮编的几单共用一次采集。
14. 一直采不到，旧系统 72 小时后不再试，交给人（`workflows/order_audit.py:183-190`）。新系统早一点交给人：隔 1 小时再采一次；离最晚发货不到 12 小时，或者采够 3 次，就转成“拿不准：亚马逊价格一直没采到”；没有最晚发货时间的，下单后 24 小时转；72 小时只是最后的上限。后来又采到了照常重审，人定过的不动。
15. 没有任何启用的采购方：不出结论，直接报出来（`workflows/order_audit.py:458-463`）。新系统改成：订单页顶上挂一条红字“没有启用的采购方，先停审”，这个团队先停审，不要给每一单都写拿不准。
16. 每条结论要存：判的那一刻的亚马逊标题、单价、运费、库存、配送方式、时长、卖家、采集时间，套用的采购方和汇率，限价、成本、相似度，用的哪一版设置（`docs/db_schema.md:662-688`）。
17. 机审只给建议，订单要不要买，人最后定（`services/order_audit.py:418-426` 的注释；`docs/plan.md:1065`）。人定过的，机审重跑不许改。所以“系统建议不买”、人还没定过的，进“要你定”，不进“要取消”。

### 3.3 黑名单邮编命中要留痕

1. 命中了要记事件、要提醒。记哪几家店、记成什么级别、什么情况不往外展开、什么时候补记，照旧仓库 `workflows/order_audit.py:1287-1444` 逐条搬，这里不抄。
2. 结论和事件写在同一个事务里，要么都有，要么都没有。补记只留给搬过来的旧数据用。

### 3.4 截图

1. 截图是给人看的佐证，不挡结论。采集结果到了就先判，图晚到就晚贴（`workflows/order_audit.py:197-200`）。
2. 图要和判定用的是同一次采集（`workflows/order_audit.py:510-521`）。
3. 只补空的，不盖已有的（`workflows/order_audit.py:1525-1533`）。

### 3.5 货源

1. 认货源只查登记簿（店铺 + SKU），不按 SKU 的样子猜。换过码的旧码也要查得到（`docs/conventions.md:344`；`workflows/order_asin_normalize.py:15-20`）。
2. 登记簿查不到的老 SKU，才按旧格式取：整个就是 ASIN，或者“前缀-ASIN-价格”三段（同上）。
3. SKU 是一串纯数字的，是沃尔玛商品编号，去在线商品里倒查：先查本店，再查全部店（`workflows/order_asin_normalize.py:16-20`）。
4. 都查不到就空着，不拿 SKU 当 ASIN（`workflows/order_asin_normalize.py:23-29`）。
5. 已经认出来的，后来一次没认出来，不许冲成空（`services/order_lines.py:443-446`）。

2 和 3 只在搬旧数据时用一次，结果写进订单行。新系统上线后只认登记簿。

### 3.6 售后

1. 拉“最近 45 天创建的”整段重拉，因为售后状态创建以后一直在变。第一次拉 90 天（`workflows/returns_sync.py:11-13`）。创建时间的开始和结束必须一起传，只传开始会返回 400（`api/returns.py:6-7,32-36`）。每页 200，最多 500 页。
2. 一张退货单可以有几行，一个订单行也可以退好几次。身份是 RMA + 订单行（`refdata/schema.sql:1020`）。
3. 售后状态、退款状态、退货方式在行上，不在单头上。物流在第一组的第一张面单里。还有一种老格式要兼容（`services/order_lines.py:279-301`）。
4. **退款总额是整张退货单的，不是一行的**（`services/order_lines.py:285-286,325`；`refdata/schema.sql:1007`）。只能存在单头，按行加会重复。
5. 旧系统从不主动退款，只读（`docs/plan.md:73-74`）。

### 3.7 绩效问题单

1. 8 项都拉：准时送达、有效单号、取消率、退款率、差评、退货率、没收到、客服回复率。退款率官方说已经不用了，旧系统还在拉，照拉（`api/insights.py:7-10,20-21`）。
2. 必须声明要二进制，不然返回 406；最多等 90 秒，重试 6 次；204 是这一项没有问题单，不是出错（`api/insights.py:71-90`）。
3. 每一项失败只跳过这一项（`workflows/perf_problems.py:52-60`）。
4. 读表格的坑：表格自己声明只有一格，要重新数真实行数；第一行可能是“数据截至某日”，表头要往下找；工作表名叫 not accountable 的不算卖家责任，其余工作表名就是违规原因；以等号开头的是合计行，跳过；没有任何单号的行跳过；有数据但一行都没认出来，要把真实表头报出来（`services/kpi.py:371-443`）。
5. 原因怎么写：先看工作表名，再看行里的原因列，两个不一样就一起说；都没有，用订单的取消原因或售后的退货原因，注明从哪来的；再没有，用这一项的通用说法。没见过的英文原因原样写出来并报出来，不许悄悄归到“其他”。佐证最多 3 条（`services/perf_reason.py:9-33,279-345`）。中文对照表整份搬，连同测试 `tests/test_perf_reason.py`。
6. 原因是显示时现算的，对照表改了，老数据也跟着变，不用回填（`docs/feishu_tables.md:153-166`）。
7. 首次发现日期定了不再改（`workflows/perf_problems.py:36-46`）。
8. “还在影响”= 这家店这一项**最近一次拉到的表**里还有它（`refdata/schema.sql:1048-1063`）。旧系统有个漏洞：某一项哪天一条问题都没有了，返回 204，旧系统不记这一次，于是老问题单永远写着“影响中”。新系统要把“拉过，0 条”也记下来。

### 3.8 账单和回款

1. 账单两周一期，关账以后不会变。处理过的账期不再拉，一期里一行都没对上订单也算处理过（`workflows/settlement_sync.py:16-18,62-74`；`services/order_lines.py:985-1008`）。
2. 每次最多补最近 6 期，从旧到新（`services/order_lines.py:940-946`；`workflows/settlement_sync.py:140`）。
3. 沃尔玛的旧账单会过期拿不到，所以我们存的就是唯一一份，不许清（`refdata/schema.sql:1628-1631`）。
4. 不用 JSON 那个接口，它每期只给前 1000 行。用压缩的 CSV；不是压缩包就报错（`api/reports.py:335-367`）。
5. PO 或行号空着的是汇总行，不进订单行（`services/order_lines.py:366-371`）。
6. 每个订单行每期存：净额（全部类型相加）、发生额（绝对值相加）、商品款（Product Price）、佣金（Commission on Product，是负数）、佣金率、原始佣金、佣金优惠、优惠计划。相加保留 6 位小数，不然退款抵消后剩一个极小的数，会判错（`services/order_lines.py:396-420`）。
7. 入账状态看所有账期合计：净额大于 0 已入账；小于 0 已冲销；等于 0 但发生过钱是已退款；其余待入账（`services/order_lines.py:428-434`；`refdata/schema.sql:1083-1098`）。
8. 累计回款 = 每一期“应付总额”相加。不能拿订单行加，也不能把每天的待打款加起来（`workflows/settlement_sync.py:21-31`）。应付总额取账单里 PaymentSummary 那一行；小于 0 记 0（`services/kpi.py:325-331`）。新系统把原数也存一份，页面照旧显示归 0 的那个，这样对得上旧系统，也看得到真的负数。
9. 没有账期记录的店，累计回款写空，不写 0（`services/settlements.py:48-55`）。

### 3.9 PR 1 已写的代码，对着旧规则核下来

**限价差 1 分钱。** 位置：新:`server/modules/orders/judge.py:152-153`（取整的函数）、`158`（限价）、`236`（成本）。

- 旧系统用浮点数算 `round(金额 * 0.75, 2)`（`services/order_audit.py:292-295`）；PR 1 用精确小数，正好半分的时候往偶数靠。
- 把 0.01 到 500.00 美元的 50,000 个金额全算了一遍：不一样的 5,999 个，占 12.0%，每次都差 1 分，一半高一半低。例：10.02 旧 7.51、新 7.52；10.14 旧 7.61、新 7.60。
- 原因：金额 × 0.75 有四分之一正好落在半分上，旧系统往哪边进由浮点误差决定，没有规律。所以改成四舍五入也对不上，会更多（12.5%）。
- 成本也有，但很少：200 万组随机数里 1,452 组不同，占 0.07%。
- 影响：只有成本正好压在限价那 1 分上，结论才会翻。但“新旧逐条比，一条不差”会有一成多的行报不同，把真问题淹掉。
- 改法：三处都照旧系统的浮点算法，算完再转成分。`限价 = Decimal(str(round(float(金额) * float(0.75), 2)))`；`成本 = Decimal(str(round((float(单价) * 数量 * float(汇率) + float(运费)) * float(1.08), 2)))`。改完后 50,000 个金额全部一致，已经试过。
- [../05-orders.md](../05-orders.md) 原来写“拿随机编的订单比过 6 万条，结论和分币都一样”，没有覆盖到这种金额，那一篇已经改过。测试里加上 10.02 和 10.14 这两个例子。

**选采购方也有同类问题。** 旧系统的到手成本是浮点相加（`services/pricing.py:65-80`）。区间边写整数时没有差别；边写成 x.99，运费又不是 0 时，正好等于边上的那些，约 31% 会因为浮点误差算到边外面。要一致，选采购方时也用 `float(单价) + float(运费)` 去比。切换稳定以后，再统一换成按分的整数算。

其他要改的：

| # | 哪里 | 旧系统 | PR 1 现在 | 怎么改 |
|---|---|---|---|---|
| 1 | 已发货的行 | 3 天内没取消的都审，发了货的也审 | 只审没发货的 | 想照 PR 1 的，等所有者点头，没点头就照旧系统审。黑名单邮编这一条对已发货的都查一次，因为要记店铺事件 |
| 2 | 金额没读到 | 当成 0，限价就是 0，判“限价不通过” | 拿不准 | 照 PR 1 的。新旧比对时这类单独列 |
| 3 | 数量没读到 | 当成 1 | 拿不准 | 照 PR 1 的。`schema/` 的 qty 已经改成可以空，空就是没读到，不当成 1 |
| 4 | 出过结论的要不要重审 | 通过和建议拒绝的不重审，除非人要求；待人工的每一轮重判（`workflows/order_audit.py:1576-1580`） | 订单的数量、金额、邮编、货源变了，或者审核设置改了，没发货的自动重审 | 想照 PR 1 的，人定过的不动。在 [../20-decide.md](../20-decide.md)“想改你原来规则的”那张表里，所有者没说可以，就照旧系统 |
| 5 | 再采也没用的几种 | 页面没了、别的规格、读不出、二次校验不过、卖家页找不到 | 前四种（新:`server/modules/orders/judge.py:106-111`） | 只留“页面没了”和“别的规格”。读不出、二次校验不过改成再采，理由见 3.2 第 4 条。卖家页审单用不到 |
| 6 | 截图 | 有 | 没有 | 补，用采集那一块的 `collect.files`，见 4.4 |
| 7 | 黑名单命中记店铺事件 | 有 | 没有 | 补，见 3.3 |
| 8 | 实收单数核对总数 | 日报补单时核对 | 没有总数会报错，但有总数时没有比对实收 | 补。不等就不推进时间 |
| 9 | 物流链接 | 沃尔玛没给就自己拼 | 只用沃尔玛给的 | 补 |
| 10 | 下单时间比状态时间还晚 | 标存疑 | 没有 | 补 |
| 11 | 行号空着 | 存空串 | 存空串（新:`server/platforms/walmart/orders.py:178`） | `schema/` 不许空。没有行号就报出来，不入库，进 `orders.loose_rows` |
| 12 | 没有启用的采购方 | 整轮不审并报错 | 每单给“拿不准，没有采购方” | 见 3.2 第 15 条 |

**`schema/` 里整单怎么算，原来的问题和现在的样子：**

| # | 原来的问题 | 怎么改 | 现在 |
|---|---|---|---|
| 1 | `orders.recalc_orders` 用单价乘数量相加。沃尔玛给的商品金额已经是整行的，旧库和 PR 1 的 `amount` 也是整行的，再乘一次，买 2 件的单金额翻倍 | 列名叫 `goods_cents`，写明“整行商品金额”，合计直接相加 | 已改 |
| 2 | 一张单几行不一样时，只能归到一个标签里，别的行就看不见了 | 单上存几个小整数：`n_decide` 要人定的行（机器拿不准，或机器说不买而人没定），其中机器拿不准的是 `n_unsure`，`n_waiting` 在审，`n_cancel` 人定了不买、沃尔玛还没取消，`n_buy` 要买，`n_placed` 等单号。标签和待办都按这几个数查，一张单能同时在两个标签里。`stage` 只用来在列表上写一个词 | 已定，见 [../05-orders.md](../05-orders.md) |
| 3 | 几行状态不一样时整单叫 mixed。“待发货”标签页看不到发了一半的单，人会漏发 | 取走得最慢的那一行。PR 1 现在就是这样算的（新:`server/modules/orders/service.py:29-33`） | 已改 |
| 4 | 提交账本的动作里没有确认、回传单号、取消、退款 | 切换前不做。决定要做时再加四个动作，账本结构不用动 | 不用改 |
| 5 | 从没审过的一律算“在审”。可下单超过 3 天的机审根本不碰：启用店铺时拉回来的、搬进来的老单，会永远挂在“在审”里 | 从没审过、下单又超过 3 天的，`orders.recalc_orders` 不放进待审；3 天以内的照旧算“在审”。不用另加一档 | 已改 |
| 6 | 待审页按最晚发货排，`orders.orders` 上没写 ship_by | 先取出那几百行再排，索引见 [../11-queries.md](../11-queries.md)；`ship_by` 迁移里已经有，第 3 步和别的照旧的列一起补进 `schema/` | 已定 |

---

## 4. 表

按块分在 `orders`、`money` 两个分区里，都有 `team_id`，都用 `schema/` 的 `core.team_table()` 建，团队之间看不到对方。金额存整数的分；账单例外，存 6 位小数。

“多久清”一栏：订单、采购、售后、账单先按“不清”设计，旧系统也从来没清过。2026-12-29 记的是 2 年后清，[../20-decide.md](../20-decide.md) 里请所有者改主意。新系统自己拉的订单，买家的姓名、电话、街道、邮箱想在送达 180 天后清空，也在那张表里，所有者没点头之前先不清；搬过来的老订单缺省不带这几样，第一次导之前问所有者；城市、州、邮编留着；平台原文（raw）满一年清空；切换之前什么都不删。

### 4.1 `schema/` 里已有的两张，还要补什么

`schema/` 只写了要紧的列。下面写全。

**`orders.orders`** 一行：一张采购单。

- PR 1 的迁移里已经有，照搬：收件人、电话、地址1、地址2、城市、州、邮编、国家；ship_by、deliver_by；date_checked（下单时间核对过没有）（新:`migrations/versions/0002_shops.py:123-147`）。
- 要新加：date_doubt（存疑）；source（walmart 或 history）。
- status、stage、上面那几个小整数、total_cents 都由 `orders.recalc_orders` 一处算，页面直接读，不现算。
- 赚多少不放在这里，在 money 自己的表里，见 4.6。
- 索引：每个标签一个小索引，只收对应的数大于 0 的，写法看 [../11-queries.md](../11-queries.md)。
- 谁写：这张表网页一列都写不了；status、stage、几个小整数、total_cents 连后台也写不了。拉单、机审、人的决定改的是订单行，都走“先 `orders.lock_orders`，再改行，最后 `orders.recalc_orders`”三步。采购登记只调 `orders.put_bought`，三步它自己做。多久清：不清。

**`orders.order_lines`** 一行：一个订单行。

- `schema/` 已经改好：金额列叫 `goods_cents`（整行金额，不是单价）；qty 允许空。
- PR 1 的迁移里已经有，照搬：shop_id、status_at、ship_cents、refund_cents、refund_note、currency、cancel_reason、carrier、tracking_no、tracking_url、shipped_at、raw（平台原文，满一年清空）、updated_at（新:`migrations/versions/0002_shops.py:151-181`；金额从小数改成分）；price_after（早于它采的价格不算数）、audit_id、decision_id（新:`migrations/versions/0003_review.py:111-123`）。
- 要新加，第 4 步：cancel_asked_at（点了“我去取消了”的时间，点完在标签和待办里先藏 1 小时，沃尔玛还没取消就再出来。`schema/` 已有）、verdict_code（原因代码，筛选用）、line_no_made（行号是我们补的）、paid_cents（采购实付合计）。第 9 步不往这张表加列：账单净额、入账状态、利润都在 `money.line_money`，见 4.6。
- `product_id` 是下单时的货源，记下来就不再改；SKU 以后换了货源不影响旧订单。
- 谁能写哪几列以 `schema/80-orders.sql` 为准：网页只写 decision、cancel_asked_at、product_id；平台说的、机器说的只有后台写；bought_at（买够了的那一刻）谁都不直接写，只有 `orders.put_bought` 写得进。
- 状态统一用 `schema/` 的小写：new、created、acknowledged、shipped、delivered、refund、cancelled。平台没给，或给了不认识的，记 new，并把原文报出来。

### 4.2 机审和决定（PR 1 已建，照用）

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `orders.order_audits` | 机审一次 | line_id、verdict、code、reason、basis（补库存数量、截图编号）、rules_version、offer_seen_at | 机审任务，只加不改。结论和依据都没变就不加 | 跟订单走 | `orders.order_lines` |
| `orders.order_decisions` | 人定一次，撤销也是一行 | line_id、kind、谁、备注、当时的 audit_id | 网页，只加不改 | 跟订单走 | `orders.order_lines`、`orders.order_audits` |
| `orders.order_rules` | 审核设置的一版 | version、body（采购方、黑名单邮编、0.75、1.08、9、0.9） | 网页，只加不改 | 不清 | `core.teams` |

人的决定，`schema/` 写 approved、rejected，PR 1 写 pass、reject。统一用 `schema/` 的，`orders.order_decisions` 的 kind 跟着改成 approved、rejected、undo。

拉到几点、失败几次记在 `shops.shop_syncs`（[shops.md](./shops.md) 建的），kind 用 orders、returns、perf、statements，每样一行；订单和售后多用一列 synced_to。PR 1 的 `app.order_marks` 并进去，不留两处：漏跑提醒只看 `shops.shop_syncs`，记在别处的，订单停拉就没人知道。

PR 1 已经写好的 `app.collect_items` 和 `shared.product_offers` 两张表换成 `schema/` 里的 `collect.packages` 和 `catalog.offers`，归采集那一块改，见 [collect.md](./collect.md)。

### 4.3 采购

**`orders.purchases`** 一行：为一个订单行买的一笔。一个订单行可以买几笔，因为会拆单、会买错重买。

| 列 | 说明 |
|---|---|
| order_id、line_id | 连 `orders.order_lines` |
| supplier、kind | 实际采购方；自己买还是外面的采购团队 |
| plan_day | 建议采购日期 |
| source_order_no | 亚马逊订单号 |
| bought_at、qty、currency | 下单时间、数量、币种 |
| goods_cents、ship_cents、tax_cents、paid_cents | 商品、运费、税、实付。只知道实付就只填实付 |
| rate | 记账用的系数，默认带采购方那一版的“汇率”，可以改 |
| carrier、tracking_no、shipped_at | 亚马逊给的物流 |
| state | draft、ordered、shipped、arrived、cancelled、refunded |
| back_cents | 退回来多少钱 |
| note、extra | 备注；飞书里认不得的列原样放这里 |
| source、by_whom、version | 网页填的还是飞书导的；谁填的；防两个人同时改 |

谁写：采购员在订单页“要买”里登记，和切换时的导入。记一笔的同一个事务里调 `orders.put_bought`，程序不自己写订单行的 bought_at；建这张表时把那个函数改成自己把几笔加起来。每次改动记在 `core.operations`（新:`migrations/versions/0001_foundation.py:83-97` 已有），写明改前改后。多久清：不清。
外面采购团队的凭证截图（订单详情、物流两张）和定期结账，是旧方案文档里写的（新:`docs/00-business-modeling/05-procurement-lifecycle.md:415-450`），不在旧系统里，放到切换以后。

### 4.4 截图

不另建表。用采集那一块的 `collect.files`（一批里一个商品的一张图，`schema/` 已有）。机审的 basis 记下用的是哪一批、哪个商品、几点采的，订单详情照这三样去取图。留多久由采集那一块定，它按 180 天做，见 [collect.md](./collect.md)。

### 4.5 售后和绩效

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `money.returns` | 一张退货单 | shop_id、rma（店铺内唯一）、customer_order_no、refund_cents（整张的）、refund_mode、return_by、created_at、changed_at、买家姓名邮箱、carrier、tracking_no、raw | 售后任务 | 不清；raw 满一年清空 | `shops.shops` |
| `money.return_lines` | 退货单里的一行 | return_id、line_id、qty、refunded_qty、status、refund_status、method、keep_it、reason、comment | 售后任务 | 不清 | `money.returns`、`orders.order_lines`。唯一：退货单 + 订单行 |
| `money.perf_pulls` | 一家店一项拉成了一次 | shop_id、metric、day、rows。rows 是 0 就是“拉过，一条都没有”。没拉成的不写这张表，原因记在 `shops.shop_syncs` | 绩效任务 | 400 天 | `shops.shops` |
| `money.perf_cases` | 一条问题 | shop_id、metric、po、customer_order_no、line_id、bucket（工作表名）、accountable、ever_accountable、first_day、last_day、days_seen、item、carrier、tracking_no、raw | 绩效任务 | 不清 | `orders.order_lines`。唯一：店铺 + 指标 + PO + 客户订单号 + bucket + 商品 + 单号，空的按空串算 |

旧系统把绩效存了两份（`ops.perf_problem_orders` 和 `orders.perf_events`），新系统合成 `money.perf_cases` 一份。旧的第二份一天一行，新的用首日、末日、出现天数代替，不再每天重复存一份原文。
“还在影响”是 `money.perf_cases` 上的一列 active，每次拉完这一项重算：last_day 等于这家店这一项最近一次拉成功（含 0 条）的那天。

### 4.6 账单、回款、利润

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 连到 |
|---|---|---|---|---|---|
| `money.statements` | 一家店一个账期 | shop_id、period（官方写法 MMDDYYYY 原样存）、day、payable（归 0 的）、payable_raw（原数）、rows、matched、loose_amount（没对上订单的合计）、state、pulled_at | 账单任务 | 永不清 | `shops.shops`。唯一：店铺 + 账期 |
| `money.settlement_lines` | 一个订单行在一期里的合计 | statement_id、line_id、net、gross、goods、commission、commission_rate、commission_full、commission_saved、incentive | 账单任务 | 永不清 | `money.statements`、`orders.order_lines` |
| `orders.loose_rows` | 一条找不到订单的售后、绩效或账单，或者一个没有行号的订单行。后一种第 4 步就要用，所以这张表提前到第 4 步建 | shop_id、kind、key、po、line_no、sku、amount、body、seen_at、matched_at | 拉单、售后、绩效、账单四个任务 | 接上以后 30 天；没接上的，售后和绩效 400 天，账单不清（平台过期就没了，见 3.8 第 3 条） | `shops.shops` |

账单净额、入账状态、利润放在 money 自己的表 `money.line_money`，一个订单行一行，外键指着 `orders.order_lines`。列有：team_id、line_id、net_cents（账单净额合计）、settle_state（四种入账状态）、profit_cents、updated_at。只有 money 写，两种时候重算这几行：账单拉到了；订单那边喊了 `orders.lines_changed`，比如补了采购价。订单页上显示的“赚多少”是 money 挂上去的一格，不往订单的表里加列。算法：

`利润 = 账单净额（net_cents） − 采购实付（paid_cents） + 采购退回来的（back_cents）`

- 账单净额已经扣了佣金，也已经冲掉了退款，所以退款不再减一次。
- 缺账单：显示“估算”，用商品金额 × 90% 减采购实付。10% 佣金是 PR 1 页面上现在用的估算（新:`web/src/views/orders/data.ts:7`）。估算的只显示，不进合计。
- 缺采购价：写“缺采购价”，利润空着。不当成 0。
- 物流费、刷卡费、资金成本不在旧系统里，切换以后再加。

---

## 5. 后台任务和触发

共同的做法：一家店一个任务，互不影响；失败隔几分钟再试一次，还不行记在 `shops.shop_syncs` 的 fail_code、fail_note、fails_in_row，店铺页标红；凭证坏了不重试；一轮里全部店都失败，发一条报警。

| 任务 | 什么时候 | 做什么 | 做完触发 | 失败怎么办 |
|---|---|---|---|---|
| `orders.pull_all` | 启用店铺时一次 | 拉 180 天（减 1 小时） | 每拉一页排一次机审 | 重开后重新拉，不会重复 |
| `orders.pull_changes` | 每 10 分钟，每家店。对照期放慢，见表后 | 拉变过的，往前重叠 1 小时；新单用详情接口核对下单时间 | 机审、认货源、重算订单 | 时间不推进，下一轮从同一处接着拉 |
| `orders.check` | 每天 03:10 | 最近 45 天整段核对，核对实收单数和总数 | 同上 | 当天标“没核对完” |
| `orders.link` | 登记簿有变化时；每天 04:00 扫一次 | 给没有货源的订单行补货源，只补空的 | 补上的排机审 | 下次再补 |
| `orders.review` | 拉完一页；听到 `catalog.offers_changed`（价格变了）或 `collect.batch_done`（一批采完，价格没变的只喊这一个）；人点重新审；填了货源 | 找出要审的，缺数据的排采集，判，写结论，重算订单 | 黑名单命中的在同一个事务里交给店铺事件 | 每几百行一个事务，断了接着做 |
| `orders.review_all` | 审核设置保存以后 | 没发货的全部重算 | 同上 | 同上 |
| `returns.pull` | 每小时 :50，每家店 | 最近 45 天创建的整段重拉。启用店铺时第一次拉 180 天；旧系统只试过 90 天，沃尔玛最多给多久没核实，先对一家店实测 | 重算订单 | 下一轮整段重拉自然补上 |
| `perf.pull` | 每天 07:30 | 每家店 8 项，每项每分钟 1 次，8 项可以同时拉 | 重算“还在影响” | 哪一项失败记在 `shops.shop_syncs` 的 fail_note 里，2 小时后只补当天在 `money.perf_pulls` 里没有行的那几项 |
| `statements.pull` | 每周三 08:00；周四 08:00 只补周三失败的店 | 看有没有新账期，最多补 6 期，从旧到新 | 重算 `money.line_money` 里这些行的净额、入账状态、利润 | 处理完一期记一期，断了从下一期接着来 |
| `loose.match` | 每天 04:30；拉到新订单时 | 把对不上的行接到订单上 | 重算订单 | 下次再接 |
| `orders.clean` | 每月 1 日。切换之前不开 | 清一年前的 raw；送达满 180 天的，清买家姓名、电话、街道、邮箱 | 无 | 下次再清 |

**对照期要错开旧系统。** 两套系统用同一家店的额度。绩效每项每分钟只有 1 次，都在 07:30 跑一定撞。对照期每样几点拉、多久一次、每分钟几次，只看 [move.md](./move.md) 第 4 节和 [../13-cutover.md](../13-cutover.md) 第二节，这里不另写一份。换过去那天改回上表。

**页面上的提醒**：订单页“要你定”“要买”两个标签顶上写着“12 小时内要发货、还没单号的有几单”。这只是查一次库，不调沃尔玛。

---

## 6. 怎么做

### 6.1 八个小步

A 跟着第 3 步改表做；B、C、D 是第 4 步；E、F、G 是第 9 步；H 是第 5 步起的每天对照，和第 10、11 步的演练、切换。

| 小步 | 做什么 | 先要有 | 单独怎么看它做好了 |
|---|---|---|---|
| A | 订单两张表按 4.1 改；状态、金额、待审分类存在订单上；列表和待审页改成直接读；3.9 里拉单的几处补上 | `schema/` 落地 | 造 100 万个订单行，列表 0.5 秒内打开，搜订单号 0.3 秒内 |
| B | 机审照旧口径改 1 分钱的问题；做“回放比对”小工具：拿旧库每一行当时的依据重新判一次，逐条比 | A；旧库的只读副本 | 最近 30 天全部有结论的行，结论、限价、成本、采购方、相似度一条不差 |
| C | 审单接上真采集：按收件邮编排队、采完接着审、截图、黑名单命中记店铺事件 | B；排采集的入口（`catalog.public.want()`）；`shops.shop_events`；登记簿每小时同步 | 真店新订单，从拉到到出结论，一般 15 分钟内 |
| D | 采购表、采购页；审核设置加“从表格粘贴”；每晚从飞书把采购信息只读导进来一次 | A；所有者给的表头 | 新系统的采购笔数、实付合计，每天和飞书一致 |
| E | 售后：接口、两张表、页面 | A | 最近 45 天的退货单，每家店张数、行数、状态和旧库一致 |
| F | 绩效：接口、读表格、原因对照、两张表、页面 | A、E（原因要用退货原因） | 同一天的表格，条数和中文原因和旧系统逐条一致 |
| G | 账单、回款、利润；对不上的行单独放；利润由 money 自己算，订单的重算函数不动 | A、D | 每家店每期应付总额一分不差；累计回款和日报一致 |
| H | 搬历史、连续 14 天并排比、切换演练两次 | A 到 G | 第 7、8 节全过 |

顺序：A 先做。B、D、E 可以同时做。C 等采集。F 等 E。G 等 D。H 最后。
确认、回传单号、取消、退款这四个动作，要做也放在切换稳定以后，算小步 I。

`shops.shop_events` 第 4 步就建，小步 C 要写它。推送第 5 步才有，之前先在页面上看，不挡审单。

### 6.2 和别的块的接口

**要别的块给的：**

- 店铺：哪些店启用、凭证、代理；旧店名对新店铺编号的对照表，包括已经不在凭证表里的老店名。历史订单里的老店名和现在的凭证表对不上一部分（`services/alloc_survey.py:280-291`）。
- 登记簿：（店铺，SKU）对 ASIN，包括作废的旧码，**切换前就要每小时从旧库只读同步一次**，因为旧系统每天还在发新码。同步由 `server/move` 里一个任务做，用旧库的只读账号，见 [move.md](./move.md)。没有它，待审单大半是“不知道货源”。
- 采集：这一块调 `catalog.public.want()`，给商品、收件邮编、这一单进来的时间、要截图；采到了喊 `catalog.offers_changed`，一批采完喊 `collect.batch_done`，这一块两样都听，听到了自己排 `orders.review`；没采到的原因查得到。邮编没切成功的结果不能给审单用，旧系统是直接作废的（`services/order_audit.py:584,613`）。每个 ASIN 自己的邮编要真的用上，旧系统会核对采集器认了几个，没认的会按默认邮编采，拿来审单就是按错地区审（`workflows/order_audit.py:851-858`）。
- 店铺事件：收一条“黑名单邮编命中”，按订单行去重；要不要牵到别的店，照 3.3 节。
- 跨进程限速 `shops.take_call`，从店铺那一块进，不自己数。
- 消息提醒：全店失败、没有启用的采购方。

**给别的块的：**

- 日报：某店某 24 小时窗口（前一天 06:30 到当天 06:30，团队设的时区）的 PO 数和商品金额。**日报的口径包括取消的单**（`services/order_reporting.py:21-27`）。
- 日报：新发现的绩效问题单数、累计回款。
- 选品、分配、店铺复盘：按商品、按店铺的件数和金额，这里**不算取消的**（`services/product_pool.py:60-81`；`services/alloc_survey.py:267-277`）；退货件数按订单行汇总，不含历史订单（`services/product_pool.py:83-101`）；净销售额 = 金额减退款，退款按整张退货单只算一次。
- 在线商品、商品库：最近 30 天卖几件，由这一块算好，调它们 `public.py` 里的函数放进去。听到 `library.products_added` 给新加的也算一遍，没卖过的写 0，不写就一直是“还没算”。

---

## 7. 怎么算过关

切换前新系统对真店只读。这一块本来就只读，所以全部可以拿真店比，不用等切换。

**新旧逐条比**（每天跑一次，对照 28 天，最后 14 天连续全过；差异表交给所有者看，存进 `core.compare_days`、`core.compare_diffs`）：

1. 订单：最近 45 天，每家店的 PO 集合完全一样；每个订单行的数量、商品金额、运费、状态、取消原因、单号一样。
2. 只允许这几种差异，要逐条列出来：同一 PO 同一 SKU 有几行的（旧系统会丢一行，`services/order_lines.py:180-184`）；改过码变成两行的；下单时间旧系统还没核对过的；金额没读到的。
3. 机审回放：最近 30 天旧系统有结论的每一行，拿它存下来的依据（`audit_detail`）喂给新机审。结论、限价、成本、采购方、相似度 100% 一样。限价、成本、选采购方都按旧系统的浮点取整算，0 差。例外只有 3.9“其他要改的”那张表里第 1、2、5 条，单独列。
4. 机审实跑：同一天的新订单，两边各采各的。结论不一样的，要能指出是亚马逊价格变了、还是采集时间差、还是规则错。说不清的为 0 条。
5. 黑名单邮编：最近 90 天旧系统标过的，新系统一条不漏。
6. 售后：最近 45 天，RMA + 订单行的集合、状态、退款状态、件数一样。退款总额按整张退货单比。
7. 绩效：同一天同一家店同一项，条数一样，中文原因逐条一样。不认识的英文原因为 0 条。
8. 账单：每家店每一期的应付总额一分不差；每个订单行每期的净额、佣金一样；没对上订单的行，条数和金额都写出来。
9. 累计回款：每家店和当天日报上的数一样。
10. 采购：笔数、数量合计、实付合计、每个采购方的笔数和飞书一样。

**假的沃尔玛演练**（PR 1 已有 `tests/fakes/walmart.py`，要加退货、绩效、账单三种）：

11. 时间段没有订单返回 404、翻页位置重复、实收比总数少、列表给错下单时间、超过一万单、行号缺失、金额缺失、电话全 0，每一种结果都对。
12. 退货只传开始时间返回 400、老格式、一张退货单两行，结果都对，退款不重复算。
13. 绩效表：声明只有一格、第一行是说明、返回 406、返回 204。204 以后，老问题单从“影响中”变成“已滚出”。
14. 账单：不是压缩包就报错；一期一行都没对上，也记为处理过，下次不再拉。
15. 拉到一半关掉程序，重开以后数据不多也不少。
16. 两个人同时定同一张单的两行、机审正好也在写，最后整单的状态是对的，不会互相等死。跑 1,000 次。

**速度**（100 万个订单行，10 个团队，同时在采集和拉单，全用造的数据）：

17. 待审页、订单列表、采购页打开和换标签 0.5 秒内；搜订单号、单号、SKU、ASIN 0.3 秒内（目标出自 [../10-scale.md](../10-scale.md)）。
18. 一次通过 2,000 行，3 秒内返回。

**隔离：** 19. 用程序账号登录甲团队，乙团队的订单、买家地址、采购价、回款一条都查不到。不许用管理员账号测。同一个团队的普通成员，账页也打不开。

---

## 8. 切换当天这一块要搬什么状态

这一块没有“交给沃尔玛还没回音”的提交，所以没有在途要接。历史提前搬好，切换当天只补最后一段。怎么搬、谁先谁后，总的规矩在 [move.md](./move.md) 第 1、2 节。

| 旧的 | 搬什么 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| `orders.order_lines`，source 为空的 | 全部列，买家的姓名、电话、街道、邮箱除外，见 [../18-deploy.md](../18-deploy.md) 第五节。行号照搬，状态换成小写。同店同 PO 同行号有两行的（改过码），合成一行：留 SKU 是现用码的那行，另一行的结论、备注、采购信息并过来，钱不重复算。SKU 空的写成“没有 SKU 加行号”并列清单；数量空的照空着搬，列清单给人认，不许写成 1。对照期新系统已经自己拉到的 PO，按 PO + SKU 认领，只补结论、备注、采购信息，不多插一行 | `orders.orders`、`orders.order_lines` | 每家店每个月的 PO 数、行数、商品金额合计一样；合并掉几行，列清单，数量等于 `orders.v_order_line_dupes` 里每组的 n 减 1 再加起来。只数 source 为空的：历史行的行号都是空串（`workflows/order_history_import.py:63-69`），同一张 PO 有几个 SKU 的，会被这个视图当成重复（`refdata/schema.sql:986-994`） |
| `orders.order_lines`，source 是“历史数据”的（旧汇总表导进来、还没被接口盖掉的，行数搬的时候数） | 日期、店铺、PO、SKU、ASIN、标题、数量、金额。行号是空的，补成 H1、H2，标 line_no_made；orders.source 写 history | 同上 | 行数、金额合计一样。新系统拉到同一张 PO 时，先按 PO + SKU 认领历史行，改成真行号，不多出一行 |
| 历史行的日期 | 旧库存的是 UTC 零点（`workflows/order_history_import.py:28-31`） | `orders.orders.ordered_at`，原样 | 按团队设的时区看，日期一样 |
| order_date_source、order_date_confirmed | 来源是 detail 的，date_checked 写真；其余写假，让新系统再核对一次。超过 180 天查不到的保持原样 | `orders.orders.date_checked` | 数量一样 |
| audit_status、audit_detail、audited_at | 每行转成一条机审结论：通过 pass、建议拒绝 reject、待人工 unsure，原依据整份放 basis，规则版本写 0。写着“待采集”的不建审核记录，只把订单行的 verdict 写成 waiting | `orders.order_audits`、`orders.order_lines.verdict` | 三种结论各多少条，一样 |
| 黑名单邮编标记（写在 note 里，认法照旧仓库 `workflows/order_audit.py`） | 代码写 zip_blocked，以后不改 | 同上 | 条数一样 |
| `ops.store_events` 里已有的 phishing_order | 订单行编号清单，防止新系统对老订单再报一次 | 店铺事件那一块搬，这一块按它去重 | 切换当天新增的命中事件为 0 条旧单 |
| `ops.audit_scrape`（采集台账） | 不搬。切换时没发货、没定的单，新系统全部重新采一次，几百个，十几分钟 | 无 | 切换后 30 分钟，“在审”降到平常的数 |
| `ops.dedupe` 里 scope 是 order_audit:screenshot 的 | 只搬保留期以内的图。图从采集器按批次名取，取不到的从飞书附件取 | `collect.files` | 有图的订单行数一样；缺图的列清单 |
| `orders.return_lines` | 同一个 RMA 的几行合成一个单头，退款总额只存一次 | `money.returns`、`money.return_lines` | RMA 数、行数一样；退款合计按 RMA 去重后一样 |
| `orders.perf_events` | 每条问题的首日、末日、天数、最近一次原文 | `money.perf_cases` | PO + 指标去重后的条数一样 |
| `ops.perf_problem_orders` | 首次发现日期、五字段、原文。和上一样合并，首日取早的 | `money.perf_cases` | 条数一样；合并后的首日不晚于任何一边 |
| `orders.settlement_lines` | 全部 | `money.settlement_lines` | 每店每期行数、净额合计一样 |
| `ops.store_settlements` | 每店每期应付总额 | `money.statements.payable` | 每店累计回款一样 |
| `ops.cursors` 里 recon_done:店铺 | 处理过的账期。这里有、上面两张没有的，也要建一行，不然会当成新账期重拉 | `money.statements.state` | 每店账期数一样。有账期没有应付总额的，趁沃尔玛还给就重下一遍 |
| 飞书“采购方” | 每一行，含没启用的 | `orders.order_rules` 第 1 版，每个团队一份 | 行数一样；抽 200 个到手成本，两边选出来的采购方一样 |
| 飞书“黑名单邮编” | 全部邮编，取前 5 位去重 | 同上 | 去重后个数一样 |
| 飞书“销售订单”的人工列：采购数量、币种、建议采购日期、采购方 | 按 order_line_id 对到新订单行 | `orders.purchases` | 每一列不空的格数一样。对不上订单的列清单，不许丢 |
| 飞书“采购信息”整张、“主订单表”的人工列 | 认得的列对进去，认不得的放 extra | `orders.purchases` | 行数一样；每列不空的格数一样；金额列合计一样 |
| `ops.feishu_sync_state` | 不搬 | 无 | 无 |

绩效的旧表一天一行，这里合成一条问题一行，核对用“PO + 指标”的条数、首日和末日，不用每天的行数。旧库整库备份要留着，合并错了能重做。

**在仓库里没看到旧系统有人工“通过、拒绝”这一列。** 所以搬的时候，填过实际采购方的订单行当成“通过”，写一条“导入：已采购”的决定。导入前请采购员看一眼对不对。

旧表里店铺存的是店名，新表存编号和团队。先要有“旧店名对新店铺”的对照表（搬迁那一块的 `shops.old_shops`），对不上的店名列清单，一个不清就不开始搬。

一家店改过名、旧库里留着两个店名的：订单、退货、账单明细在旧库按 PO 认，主键里没有店名（`refdata/schema.sql:895-927,1020,1079`），对到同一家店不会撞。`ops.store_settlements` 的主键带店名（`refdata/schema.sql:1632-1638`），同一个账期可能有两份应付总额：只留一份，**不加起来**；两份数不一样的，停下来列给人看。

**搬完必须重算订单头。** 按团队设好 `app.team_id`，分批调 `orders.recalc_orders`。不调的话，每张单状态都是“新”，金额是空，没有一张进“要你定”。重算之前先处理老单：下单超过 45 天、旧库状态还停在“新”或“已确认”的，先去平台只读查一次现在的状态，因为旧系统只重拉 45 天（`workflows/order_sync.py:75`），更早的状态可能早就变了；平台查不到的留着原状态，列清单。不用给它们补写结论：从没审过、下单又超过 3 天的，`orders.recalc_orders` 本来就不放进待审（3.9 最后一张表第 5 行）。

重算以后多核对一样：“要你定”的张数，等于旧系统当天早上飞书里还没处理的张数，差的逐张看。

旧系统审单按买家邮编采的价格也在 `catalog.snapshots` 里，由搬迁那一块搬：`for_team` 填这张订单的团队，**不许把买家邮编加进 `catalog.sites`**，那样所有团队都看得到。见 [move.md](./move.md) 第 2 节。

2026-07 以前的采购成本当初没有导进库，旧库里没有，还在原来那份汇总表格里（`workflows/order_history_import.py:9-12`）。要补的话，切换前另导一次，按 PO + SKU 对到历史行，写进 `orders.purchases`，来源写明是表格导的。

**这一块在切换里做什么，按先后。** 几点几分只看 [../13-cutover.md](../13-cutover.md) 第六节和 [move.md](./move.md) 第 6 节，这里不另写：

1. 历史先整份搬一遍，核对。之后只补变化。
2. 告诉采购员：从哪一刻起飞书不要再改，之后只在新系统填。
3. 停旧的 order_chain、order_daily、settlement 三个定时任务。
4. 手动跑最后一次拉订单、拉售后。
5. 飞书采购两张表设成只读，最后导一次，核对。
6. 补搬停机前最后一段，重算订单头，跑一次上表的核对。
7. 新系统的拉单、绩效、账单、售后改回第 5 节的正式时间。
8. 退回的办法：这一块不改店铺，退回时照 13-cutover 第七节的次序做完，旧的三个任务打开，旧系统会整段重拉 45 天，订单和退货自己补齐。补不齐的有三样，都要放进退回包：新系统里填的采购单、人审的结论、新拉到的账期和绩效（平台过期就没了）。退回包从换过去起每天凌晨生成一份，连着 14 天，只用来试装；真退的时候关了总闸现做一份，当天填的才不会丢。所以采购登记要能一键导出成飞书那张表的列。

---

要所有者定的事在 [../README.md](../README.md) 和 [../20-decide.md](../20-decide.md)，先按一种做法往下做的小事在 [../14-defaults.md](../14-defaults.md)。3.9 的第 1、4、5 条在 20 的“想改你原来规则的”那张表里：到第 4 步之前没说可以，就照旧系统做。
