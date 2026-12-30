# 旧系统盘点：店铺、通知、日报

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

旧系统里管店铺、每店规则、每天绩效、事件、提醒、报表、仓库、备份的每一样东西，在新系统里去哪、哪些规则必须照搬、怎么算做对，都在这一份；最后一节写 eBay 放在哪。主要给第 5 步用，建仓和清旧仓在第 9 步，eBay 在第 12 步。

怎么读：没有前缀的 `文件:行号` 是旧仓库 `WalmartAPI-Contral` 里的出处；“新：”是本仓库；“eBay：”是旧仓库的 PR #89；“PR #164”是旧仓库另一个还没合并的改动。写了“没核实”的就是没核实。

表的准确样子看 [schema/](../schema/)，表名以 [03-database.md](../03-database.md) 第十节为准。文中“本块”是店铺、通知、日报这一块，“小步”是本块自己的先后（第 6 节），和总方案的“第几步”不是一回事。

页面的旧叫法对新名字：店铺绩效页，是店铺页“绩效”那套列，点开一家店看每天一行；运行记录页，叫“记录”；上架页，叫“上新”。文中写的小模块，落在新系统这四块里：店铺、规则、事件、每天那一行，在 `shops`；报表，在 `listings`；提醒和日报的推送，在 `board`；备份、恢复检查、看门，在 `core`。

别的块在：[采集](./collect.md)、[订单](./orders.md)、[审核](./review.md)、[在线商品、维护、下架、提交](./upkeep.md)、[上架和选品](./listing.md)、[搬迁](./move.md)。

---

## 1. 做完能做什么

- **店铺页**：一家店一行。能不能连、从哪连出去（走自己的代理，还是走哪个登记过的出口）、平台说它在营还是暂停、最近一次拉订单和商品是几点，都在这一行。点进去能改凭证、代理、规则、仓库，能看这家店发生过什么。
- **店铺绩效页**：每家店每天一行，就是现在飞书“KPI看板”的 34 列。能看今天，能翻以前，能按店、按日期筛。不用再开飞书表。余额、回款、冻结这些数，先按“只给团队管理员看”做。
- **通知**：店被封、钱被冻、凭证坏了、该跑的没跑，系统一发现，两分钟内推到手机。封店和冻结和旧系统一样，每天早上查一次，也可以在店铺页点一下马上查。每天早上一条日报，里面写昨晚有没有事。这条没来，就说明系统本身出事了。
- **运行记录页**：每件后台的事，哪家店、几点、成没成、没成为什么、该去改哪里。
- **系统页**：最近一次备份、最近一次真的恢复成功是哪天、后台进程活着没有。

---

## 2. 旧系统的每一样去哪

“切换前”一列只有四种写法：**必须有**、**可以以后**、**只用一次**（切换时用完就不用了）、**不要**。和总表 [12-coverage.md](../12-coverage.md) 里的“必须、以后、一次、不要”是同一个意思。

### 2.1 工作流（15 条）

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `ping_stores.py` | 每家店换一次令牌，再调一个只读接口，看通不通 | 店铺列表勾几家点“测试连接”。模块 `shops`，任务 `shops.check_link`，一家店一个任务。单店的“测试连接”新系统已有。都由后台“人在等的”那份连，网页只排任务、等结果 | 必须有（批量测是切换当天要用的） | workflows/ping_stores.py:1-30；新：server/modules/shops/link.py |
| `egress_preview.py` | 列出每家店会不会连、从哪连出去。不碰沃尔玛 | 店铺列表的“连接”一列，写走自己的代理还是走哪个出口，能按它筛。新系统列表已有“这个代理几家店在用” | 必须有 | workflows/egress_preview.py:31-64；services/stores.py:360-395 |
| `store_watch.py` | 每小时 45 分：把没推过的高危事件合成一条推出去；顺便比对凭证表和限额表改了什么 | 不再每小时扫。事件落库的同一个事务里就排好推送，在 `board` 那一块，任务 `notices.send`。“改了什么”由网页保存那一刻直接记 | 必须有 | workflows/store_watch.py:57-194；registry/schedule.py:111 |
| `daily_report.py` | 每天 06:40：每店拉 8 项绩效、余额、冻结、单量，写一行；出看板；推日报。细项见 2.2 | 在 `shops` 那一块，任务 `stats.pull`（一家店一个）和 `stats.daily_message`；店铺页“绩效”那套列 | 必须有 | workflows/daily_report.py:1-65,586-648 |
| `kpi_history_import.py` | 一次性：把更早的飞书“店铺KPI”历史导进库，已有的行不覆盖 | 旧库里已经有结果，直接搬 `ops.store_kpi_daily`，这条不重写 | 不要 | workflows/kpi_history_import.py:1-20 |
| `yingdao_probe.py` | 体检影刀客户端能不能接任务 | 影刀不要了，这条跟着没有，理由见 2.2 | 不要 | workflows/yingdao_probe.py:1-20 |
| `node_create.py` | 人给地址，在沃尔玛给一家店建一个发货仓。手动，永不自动 | 店铺详情“仓库”页的“新建仓库”。先看要发什么，再点确定。建之前要过的五条见 [03-database.md](../03-database.md) 第十节。不写提交账（那张账每行要有商品），记录留在 `shops.ship_node_requests`：谁、几点、发了什么、沃尔玛回了什么。结果不明的只查，不重建 | 可以以后，第 9 步（切换前在沃尔玛后台建也行） | workflows/node_create.py:1-40；services/ship_nodes.py:1-60 |
| `node_clear.py` | 换仓以后把旧仓里的库存清成 0。手动 | 店铺详情“仓库”页的“清空旧仓”。清单由这里算，提交走改库存那条路 | 可以以后，第 9 步 | workflows/node_clear.py:1-50 |
| `node_probe.py` | 只读探四件事：虚拟仓在不在列表里、分仓库存长什么样、订单带不带仓号、新仓多久出现 | 四个答案已经写进规则（见 3.7）。命令留在 `server/cli.py`，开新仓时人工跑 | 可以以后 | workflows/node_probe.py:1-25；docs/multi_node_plan.md:78-93 |
| `item_id_sync.py` | 每天 05:00：在售商品缺沃尔玛编号的店，要一份 ITEM 报表补上。报表整份存下来，拉在线商品时拿它**补漏掉的在线 SKU** | 报表的“要、等、下载、记账”由本块写，放在 `listings` 那一块。补编号和补漏归在线商品块，任务 `listings.fill_item_ids` | **必须有** | workflows/item_id_sync.py:1-60；services/walmart_catalog.py:279-303 |
| `backup.py` | 每天 02:00 备份整个库，校验能读，留 14 天 | 任务 `system.backup`、`system.restore_check`；“系统”页看结果。比旧的多三样：异地一份、主密钥另存、每周真恢复一次 | 必须有 | workflows/backup.py:1-95；新：[02-tech.md](../02-tech.md) |
| `db_init.py` | 执行建表文件；可选建一个只读账号给外部看数工具 | `./dev setup` 和 `migrate`，已有。schema/ 里只读看全部的是 `eqe_g_all` 组，以后要给外部看数工具开口子就挂它。现在不开 | 必须有（已有）；外部看数口可以以后 | workflows/db_init.py:1-49 |
| `init_data_root.py` | 建数据目录，放一份空的密钥模板 | `./dev setup` 已经做了 | 必须有（已有） | workflows/init_data_root.py:1-40；新：server/cli.py |
| `launchd_install.py` | 把每小时那几条写成系统定时文件 | 时间表只有 `server/jobs/schedule.py` 一处。系统定时只负责把几个进程拉起来，崩了自动拉起 | 不要（换成“开机自启”，那个必须有） | workflows/launchd_install.py:1-32；新：[02-tech.md](../02-tech.md) |
| `skill_export.py` | 把每天跑的几条写成说明书，让智能体平台按点来跑 | 时间表在程序里，不再靠智能体平台按点叫 | 不要 | workflows/skill_export.py；registry/schedule.py:88 |

### 2.2 `daily_report.py` 里的每一件事

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 采集一步（phase=kpi） | 每店一行：8 项绩效、余额类、在线数、单量 | 任务 `stats.pull`，写 `shops.shop_daily` | 必须有 | workflows/daily_report.py:181-262,338-405 |
| 影刀抓“卖家名称” | 开前台页面抓店名 | 登记店铺时已经填了 `seller_name`，改名时人改 | 不要影刀 | workflows/daily_report.py:111-139；新：migrations/versions/0002_shops.py |
| 影刀抓“销售状态” | 开前台页面看可不可售 | 平台状态不在营就写“不可售”，在营就留空。旧系统对停用店就是这么推的 | 不要影刀 | services/kpi.py:110-120 |
| 影刀本地任务（run/fetch 两种模式） | 提交机器人、轮询、收结果 | 不要。依赖图形桌面、自动登录、每天有次数，换台机器就断。切换当天关掉每日任务，程序留 14 天只为退回，不给新系统供数 | 不要 | docs/production_cutover.md §3.1；workflows/daily_report.py:270-335 |
| 单量两边对拍 | 接口现拉的单数和库里数出来的比，差了点名 | 订单块每天 03:10 整段核对，已有。快照直接用库里的数，同一天再和接口总数比一次 | 必须有 | workflows/daily_report.py:214-224；services/order_reporting.py:28-45 |
| 近 7 天单量复核（phase=orders_reconcile） | 迟到的订单补进来以后，把前几天那两列改对 | 任务 `stats.recount`：每天重算近 7 天两列，跟着日报跑 | 必须有 | services/order_reporting.py:58-109 |
| 看板一步（phase=board） | 写飞书两张表 | 店铺绩效页直接读库 | 必须有页面 | workflows/daily_report.py:491-527 |
| 推送一步（phase=push） | 发一条日报 | 任务 `stats.daily_message` | 必须有 | workflows/daily_report.py:530-583 |
| 对账单排查（phase=settle_debug） | 打印余额接口原样，给人排查 | 平台原始数据存着（已定留 1 年），店铺详情里能看原样 | 可以以后 | services/kpi.py:193-213；新：[../20-decide.md](../20-decide.md) |

### 2.3 `cli.py` 自己做的事

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 一个入口跑所有事 | 命令行带参数 | 网页按钮、时间表、上一件做完接下一件。留少量维护命令 | 必须有 | cli.py:267-286,394-447 |
| 执行锁 | 同一条工作流同一时间只跑一个，锁按工作流名；拿不到就退出 | 锁按“哪件事、哪家店”。队列的 `lock` 管排队，`work.runs` 的 `busy_key` 唯一索引管“已经在跑了” | 必须有 | cli.py:316-329；services/runlock.py；schema/ 的 `work.runs`；新：server/core/queue.py |
| 等锁 `lock_wait` | 撞上手动跑的，等一阵再跑 | 队列本来就排队，不用这个参数 | 不要 | cli.py:316-329 |
| 运行记录 | 每步开始结束写 `ops.runs`；写不进只告警，不拦业务 | `work.runs`，和排任务在同一个事务里，不会“跑了没记” | 必须有 | cli.py:199-228 |
| 四种结局：成功、失败、前提不成立、被锁 | 摘要以停止标记开头就是“什么都没做” | `runs.state` 加 `reason_code`。“前提不成立”单独一种，页面写“没做，因为……” | 必须有 | cli.py:342-368,388-391 |
| 通知：一条链一条 | 每条链跑完都发，成功的压成一行，失败的给全文 | 成功不推，去运行记录页看。失败和高危才推 | 必须有 | cli.py:429-447,557-584 |
| 错误正文最多 1200 字 | 太长截尾，写明截了 | 一样。全文留日志 | 必须有 | cli.py:231-256 |
| 前一步不成功就停 | 链上后面的不跑 | 上一件做完才排下一件；没做成就不排 | 必须有 | cli.py:416-427 |
| 链尾重赛 | 本轮缺席的店，整条链单独再跑一遍，只一次 | 一家店一个任务以后，单店失败 5 分钟后只补这家店。补还不行，记缺席，等下一轮 | 必须有 | cli.py:453-556；新：server/jobs/tasks.py:12-18 |
| 空跑 `--dry-run` | 只算不做 | 每个会改店铺的动作都先出清单，人点确定才做 | 必须有 | cli.py:32-40,303-311；新：[rules.md](../../rules.md) |
| 操作人 | 环境变量里写是谁跑的 | 登录账号；定时跑的写“系统” | 必须有（已有） | cli.py:412 |
| 防呆三条：重复的密钥键告警；参数粘进开关就拒跑；工作流名先全部验一遍 | 防手敲出错 | 没有手敲命令行，不需要。新系统用固定的表单和类型检查 | 不要 | cli.py:78-162,267-286 |
| 日志分文件 | 每条工作流一份日志 | 一份日志，每行带运行编号、店铺编号 | 必须有 | cli.py:165-196 |
| 数据库连接留 20 条余量 | 并发太高会把数据库挤满 | 各进程连接池写死大小，加起来不超过数据库上限减 20 | 必须有 | services/db_guard.py:18 |

### 2.4 14 条调度链

这张表同时是“切换要停哪些”的清单。哪一条几点停，看 [move.md](./move.md) 第 6 节。

| 旧的链 | 几点 | 跑什么 | 谁接 | 出处（registry/schedule.py） |
|---|---|---|---|---|
| backup | 每天 02:00 | `backup` | **本块** | :93 |
| blacklist | 每天 15:00 | `risk_sync`、`blacklist_push` | 审核块 | :95 |
| feed_poll | 每小时 00、30 分 | `feed_poll` | 提交块 | :101 |
| store_watch | 每小时 45 分 | `store_watch` | **本块** | :111 |
| item_id_sync | 每天 05:00 | `item_id_sync` | 在线商品块，报表由**本块**提供 | :122 |
| order_chain | 每小时 20 分 | `order_sync`、`order_audit`、`returns_sync` | 订单块 | :130 |
| product_ingest | 每小时 50 分 | `product_ingest` | 采集块 | :139 |
| daily_report | 每天 06:40 | `catalog_sync`、`daily_report` | 前一步归在线商品块，后一步归**本块** | :149 |
| order_daily | 每天 07:30 | `perf_problems`、`order_asin_normalize` | 订单块 | :156 |
| settlement | 每周三 08:00 | `settlement_sync` | 订单块。本块要它的“累计回款” | :163 |
| product_chain | 每天 13:00 | 8 步 | 在线商品块、维护块 | :196 |
| product_clear | 每天 15:00 | `product_clear` | 下架块 | :208 |
| audit_sheet | 每天 18:10 | `product_audit` | 审核块 | :223 |
| list_new | 每天 20:00 | `list_new` | 上架块 | :239 |

还有更早一代的定时，清单在旧仓库 `docs/legacy_schedules.md`，这里不抄。那份名单是看着代码整理的，当时就写明要到生产机上核对实际生效的，**现在到底还有哪些在跑，没核实**，第 8 节要当面核。更早一代的程序不看飞书的“启用”，停旧时要单独处理，见第 8 节。

### 2.5 共用零件

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `services/stores.py` | 谁启用、怎么连、排序 | `modules/shops`。排序照搬：字母开头、数字开头、其余 | 必须有 | services/stores.py:41-429 |
| 凭证本地快照文件 | 飞书挂了用上次的 | 凭证在自己库里，加密存 | 不要 | services/stores.py:432-453 |
| `services/store_limits.py` | 读限额表的每一列 | `modules/shops`（规则并进来以后） | 必须有 | services/store_limits.py:24-207 |
| `services/store_targets.py` 的店铺配置部分 | 渠道、类目、接不接货 | 数据归本块，判断归选品块 | 必须有 | services/store_targets.py:35-283 |
| `services/store_config.py` | 每小时拍快照，比凭证表和限额表改了什么 | 网页保存时直接写操作记录和事件，不用拍快照 | 必须有（换做法） | services/store_config.py:62-445 |
| `services/store_events.py` | 店铺事件账本，23 种事件 | `modules/shops`，表 `shops.shop_events`。23 个事件码照用，其中运营类 5 个只搬旧的，新系统不再写，见 3.6 | 必须有 | services/store_events.py:40-126 |
| `ops.v_store_timeline`、`ops.v_store_profile` 两个视图 | 一家店的时间线；一屏看完一家店 | 店铺详情的“事件”页和“概况”页 | 时间线必须有，概况可以以后 | refdata/schema.sql:1537,1576 |
| `services/store_retry.py` | 单店失败怎么补、怎么归类 | `jobs` 里一处写死的规矩，见 3.3 | 必须有 | services/store_retry.py:25-178 |
| `services/store_absence.py` | 哪家店这轮没拉成，下游避开它 | `shops.shop_syncs` 每店每件事一行；下游看 `shops.shops.items_checked_to` | 必须有 | services/store_absence.py:38-144 |
| `services/kpi.py` | 平台状态怎么认、窗口怎么算、余额怎么取 | `modules/shops` | 必须有 | services/kpi.py:37-320 |
| `services/kpi.py` 的历史表头对照 | 配 `kpi_history_import` 用 | 跟着不要 | 不要 | services/kpi.py:420-560 |
| `services/order_reporting.py` | 单量两列 | `modules/shops`，数由订单块算好交过来 | 必须有 | services/order_reporting.py:1-109 |
| `services/ship_nodes.py` | 建仓的参数检查、台账、反查 | `modules/shops` 的仓库部分 | 可以以后 | services/ship_nodes.py:31-273 |
| `services/item_reports.py` | 报表台账和解析 | `modules/listings` | 必须有 | services/item_reports.py:49-66,326-454 |
| `services/runlock.py` | 文件锁 | 队列锁和唯一索引 | 不要文件锁 | services/runlock.py |
| `services/notify_fmt.py` | 通知怎么写 | `modules/board` 的写法规矩，见 3.8 | 必须有 | services/notify_fmt.py:6-30 |
| `services/yingdao.py`、`api/yingdao.py` | 影刀 | 没有 | 不要 | api/yingdao.py |
| `services/launchd.py` | 生成系统定时文件 | 没有 | 不要 | workflows/launchd_install.py |
| `api/feishu.py` 的 `notify` | 先用应用发给人，不行再发群机器人，都不行只记日志 | `server/outside/feishu/`，只有“发一条”一个函数 | 必须有 | api/feishu.py:1172-1234 |
| `api/feishu.py` 的读表写表 | 所有飞书表格 | 本块不再读写飞书表 | 不要 | docs/feishu_tables.md |
| `ops.cursors` 的 `store_config` | 上次的配置快照 | 没有 | 不要 | services/store_config.py:51 |

### 2.6 飞书表：店铺凭证表（9 列）

| 旧列 | 新系统里是什么 | 切换前 |
|---|---|---|
| 店铺 | `shops.shops.name`，旧店名另存一份对照 | 必须有 |
| ClientId | `shop_keys.client_id` | 必须有 |
| ClientSecret | `shop_keys.secret_sealed`，加密存，页面只显示已填和哪天填的 | 必须有 |
| 代理类型 | `proxies.kind` | 必须有 |
| IP地址或域名 | `proxies.host` | 必须有 |
| 端口 | `proxies.port` | 必须有 |
| IP登录账号 | `proxies.username` | 必须有 |
| IP登录密码 | `proxies.password_sealed` | 必须有 |
| 启用 | `shops.shops.status`：勾了是 `active`；没勾但有凭证是 `paused`；没凭证但有历史是 `closed`。以切换当天取消“启用”之前最后导出的那一份为准；小店除外，它的勾 T 前 21 天就取消了，照旧是 `active` | 必须有 |

出处：registry/resources.py:1688-1703；新：migrations/versions/0002_shops.py。

### 2.7 飞书表：上下架限额表（店铺加 18 列）

| 旧列 | 新系统里是什么 | 没填时旧系统怎么做 | 搬的时候要注意 | 出处 |
|---|---|---|---|---|
| 店铺 | 店铺编号 | 分配链不给它分货 | 用旧店名对照 | registry/resources.py:1595 |
| fba区间1 | 定价区间 FBA 0 到 30 | **这一段不定价** | 见表下第 1 条 | services/pricing.py:28-36,99-109 |
| fba区间2 | FBA 30 到 1000 | 同上 | 同上 | 同上 |
| FBM区间1 | FBM 15 到 80 | 同上 | 同上 | 同上 |
| FBM区间2 | FBM 80 到 1000 | 同上 | 同上 | 同上 |
| 上架限制 | `list_max` | 按 999，等于不限。**填 0 也按没填** | 见表下第 2 条 | workflows/list_new.py:471-505,1626 |
| 下架限制 | schema/ 的 `submit.switches.daily_cap`，停用、删除各一个。规则页上的 `off_max` 改成读写它，不存两份 | 停用加删除合起来 300，**填 0 也按没填**。2026-08-28 起暂停执行，现在不封顶 | 不照搬旧数。每家店每天删除 200、停用 100，切换头一天各 50。人点的和自动的合在一起算。不留空 | services/store_limits.py:24-47,74-86；services/dispositions.py:116-118；workflows/problem_product_cleanup.py:60-70 |
| 库存特殊要求 | **新增** `shops.shops.sell_off`（整店停售，开关） | 不停售 | 只有“0”是停售，其余文字不起作用 | services/store_limits.py:156-176 |
| 目标销售额 | `gmv` | 点名补填 | 每天的数 | services/store_targets.py:257-283 |
| 目标订单 | `orders` | 点名补填 | 每天的数 | 同上 |
| 单店最大在线数 | `live_max` | 点名补填，不分货 | **0 是“不接新货”，现在新系统最小只能填 1，要放开** | services/store_targets.py:237-255；新：server/modules/rules/rules.py:39 |
| 配送限制 | `modes` 里的 FBA、FBM | 分配不给货；上架和维护不限 | 空的搬成“没定”，不要搬成“两样都做” | registry/resources.py:1603-1630 |
| 类目1、类目2、类目3 | `categories`，最多 3 个 | 三个都空就是不限 | 旧名字要换成新的 6 个大类名 | registry/resources.py:1631-1637；新：server/modules/shops/rules.py:10-18 |
| 配送时长限制 | `days` | 按 7 天，上架、维护、分配都是 | 写成 7，不留空。新系统必填 1 到 30 | services/store_limits.py:50-66；services/store_targets.py:217-235 |
| 维护仓库 | `ship_node` | 用默认仓，编号等于 Partner ID | 空的要**明写成 Partner ID** | registry/resources.py:1653-1660；docs/multi_node_plan.md:78-81 |
| 商品上限 | **新增** `shops.shops.setup_limit` | 按 5000 | 是沃尔玛的硬上限，不是我们定的目标 | services/store_limits.py:88-105 |
| 最大库存 | `stock_max` | 不限。填 0 也是不限 | 0 搬成空。“有货但几件不知道”时也写这个数，没设写 10 | services/store_limits.py:107-119；services/amz_source.py:67-71 |

表里还有两列（SourceID、店铺状态）旧程序没有登记，也没有代码读，不搬（services/store_config.py:149-190）。

三处新旧算法不一样，**不改会把价改错或把店停错**：

1. **没填倍率的区间**：旧系统“不定价”，不上架也不改价。新系统 `price_for` 会按“其他价格的倍率”300% 算（旧：services/pricing.py:99-109；新：server/modules/rules/rules.py:149-156）。要给区间加一种“这一段不做”。
2. **填了 0 的上架限制**：旧系统只收大于 0 的数，0 等于不限。新系统 0 就是一个都不上。导入时把这种格子列出来让人确认，不自动搬。
3. **倍率**：旧系统收小数，也收低于 1 的；新系统只收 100 到 1000 的整数。导入时有不合的就停下点名。

### 2.8 飞书看板和通知

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| KPI看板-总览 | 每店最新一天，一店一行，34 列 | 店铺绩效页“最新” | 必须有 | registry/resources.py:665；workflows/daily_report.py:491-512 |
| KPI看板-历史 | 近 90 天，先店铺后日期 | 店铺绩效页“历史”，不止 90 天 | 必须有 | registry/resources.py:672 |
| 店铺KPI（旧的一本，一店一页） | 更早一代的历史 | 数据已经在旧库里，跟着快照一起搬 | 不要 | registry/resources.py:631 |
| 发给某个人（`FEISHU_NOTIFY_TO`） | 应用身份直发；收人编号、群编号、邮箱、手机号 | 提醒只留群机器人这一种。按人发要多一个应用和一项权限 | 不要 | registry/resources.py:80-98 |
| 群机器人地址（`FEISHU_WEBHOOK_URL`） | 备用的一条路 | 唯一的一条路，每个团队填自己的。对照期发到单独的测试群，已经交给新系统的店发到正式群 | 必须有 | registry/resources.py:69-77 |

34 列是：店铺、日期、卖家名称、partnerId、sellerId、店铺状态、支付状态、销售状态、在线商品、有库存、无库存、昨日出单、昨日销售额、准时送达、取消率、有效追踪、卖家回复率、退款率、差评率、退货率、未收到、账期销售额、佣金、退款金额、期末余额、迄今备用金、回款、回款日、收款方、结算周期、无Hold、等待回款、回款等待期、累计回款（workflows/daily_report.py:408-417）。

### 2.9 接口

| 接口 | 谁在用 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| `POST /v3/token` | 全部 | `platforms/walmart/` 里现成的换令牌那一段 | 必须有 | api/_client.py:516-580 |
| `GET /v3/token/detail` | `ping_stores` | 不要。换到令牌再读 Partner ID，已经能证明通了 | 不要 | workflows/ping_stores.py:27 |
| `GET /v3/settings/partnerprofile` | 登记、上架 | 已有 | 必须有 | api/settings.py:25-52 |
| `GET /v3/settings/shipping/shipnodes` | 仓库校验 | 已有 | 必须有 | api/settings.py:55-125 |
| `GET /v3/settings/shipping/carriers` | 建仓前校验 | 建仓时加 | 可以以后 | api/settings.py:177-196 |
| `POST /v3/settings/shipping/shipnodes` | 建仓 | 建仓时加，照 03 第十节的五条 | 可以以后 | api/settings.py:199-230 |
| `GET /v3/report/payment/statement` | 平台状态、余额 | 另放一个小文件夹，`platforms/walmart/payments/read.py` | 必须有 | api/reports.py:315 |
| `GET /v3/insights/performance/{项}/summary`，8 项 | 绩效 | 另放一个小文件夹，`platforms/walmart/performance/read.py` | 必须有 | api/insights.py:47-60 |
| `GET /v3/insights/performance/{项}/report` | `perf_problems` 问题单明细 | 接口由本块写，业务归订单块 | 必须有，跟订单块走 | api/insights.py:71-90 |
| `POST /v3/reports/reportRequests` | 要报表 | 本块 | 必须有 | api/reports.py:95-137 |
| `GET /v3/reports/reportRequests` | 等报表（列表） | 本块 | 必须有 | api/reports.py:140-190 |
| `GET /v3/reports/reportRequests/{编号}` | 等报表（单查） | 本块 | 必须有 | api/reports.py:192-206 |
| `GET /v3/reports/downloadReport` | 取下载地址 | 本块 | 必须有 | api/reports.py:209-225 |
| `GET /v3/report/reconreport/availableReconFiles`、`reconFile` | 结算 | 订单块 | 必须有，跟订单块走 | api/reports.py:327,350 |
| `POST /v3/feeds`，类型 `MP_INVENTORY` | 清旧仓 | 提交块的改库存 | 可以以后 | workflows/node_clear.py:64 |
| 影刀本地任务接口（探活、版本、登录、应用列表、提交、查结果） | 日报两列 | 没有 | 不要 | api/yingdao.py:140-211 |
| 飞书 `POST /open-apis/im/v1/messages` | 发给人 | 不做，只留群机器人 | 不要 | api/feishu.py:1188-1193 |
| 飞书群机器人地址 | 发到群 | `server/outside/feishu/` | 必须有 | api/feishu.py:1215-1234 |
| 飞书 `contact/v3/users/batch_get_id` | 手机号换编号 | 不做，同上 | 不要 | registry/resources.py:87-91 |

### 2.10 还没合并的 PR #164

`store_review`、`traffic_sync`、`season_sync` 归选品块，第 8 步做。它们向本块要两样东西：每天每店的在线数、单量、店铺状态、支付状态的历史（`shops.shop_daily`）；要报表的台账和同一份小时额度（`listings.report_requests`）。三条都是手动跑，不在调度表里。

### 2.11 不要的，合在一处看

| 不要的 | 为什么 |
|---|---|
| 影刀整套（`yingdao_probe`、`services/yingdao`、`api/yingdao`） | 只为两列。一列登记时已填，一列能从平台状态推出来。留着就得一直有一台开着桌面的机器 |
| `kpi_history_import` | 一次性工具，结果早在旧库里 |
| `skill_export`、`launchd_install`、智能体平台按点叫 | 两个平台各管一半定时，停旧时最容易漏。时间表只留一处 |
| `GET /v3/token/detail` | 换令牌加读 Partner ID 已经够 |
| 凭证本地快照、限额表读不到时的各种退路 | 数据在自己库里，没有“飞书挂了”这回事 |
| 每小时比对两张飞书表 | 改动在网页上发生，当场就记 |
| 每条链成功也发通知 | 一天几十条，没人看。改成只推出事的，加每天一条日报 |
| 飞书看板 | 页面替代 |

---

## 3. 必须照搬的业务规则

### 3.1 店能不能连、怎么连

1. **先看启用，再看怎么连。** 没启用的店一次都不连。没填过就是不启用（services/stores.py:67-99）。
2. ClientId 是空或“0”，当没填，不连（services/stores.py:411-414）。
3. **代理三种情况**：类型、地址、端口齐，必须走这个代理；五格全空，旧系统从本机的网络直接连，**新系统不这样：要先选一个登记过、核对过的出口，不选就不能测试连接，也不能启用**；只填一半，**整店不跑并点名**。类型、地址、端口填的是“0”，也算没填（services/stores.py:302-357）。
4. **代理连不上就停，不许换别的路**（services/stores.py:328-332）。
5. 几家店可以共用一个代理。每次都让人看得见，只提醒不拦（services/stores.py:360-395）。
6. 代理类型只认 socks5、http、https，别的当 http（services/stores.py:351）。
7. 代理账号密码要做网址编码；两样都有才带上。三样都齐的，账号密码填的是“0”**也要原样带上**，摘掉就等于改坏了那家店的配置（services/stores.py:334-356）。
8. 日志里摘掉账号密码（services/stores.py:360-364）。
9. 点名某几家店跑，有一家对不上就整次报错，不许少跑一家还报成功（services/stores.py:193-266）。
10. 换凭证后 Partner ID 和原来不一样，拦住（新：server/modules/shops/operations.py:370，已有）。
11. 取 Partner ID，不是 partnerStoreId。取错会让上架的发货仓失效（api/settings.py:36-41）。

### 3.2 平台状态挡什么，每条链不一样

“启用”是我们定的，“平台状态”是沃尔玛说的，两件事，分开存。

| 动作 | 平台状态是 ACTIVE | SUSPENDED | TERMINATED | 没拿到过 |
|---|---|---|---|---|
| 上架 | 做 | 不做，写明原因 | 不做 | **当 ACTIVE** |
| 推采集（在线商品要的） | 做 | 不推 | 不推 | **当 ACTIVE** |
| 改价、改库存 | 做 | **照做** | 不做 | 做 |
| 按沃尔玛下架原因、审核判拒来的停用删除 | 做 | **照做** | 不做 | 做 |
| 按采集结果来的删除：亚马逊上没有了 | 做 | 照做 | 不做 | 做 |
| 按采集结果来的删除：采到别的款、连续 15 天卖不了 | 做 | **不做** | 不做 | **当 ACTIVE** |
| 拉订单、商品、绩效 | 做 | 做 | 做 | 做 |
| 选品（PR #164） | 店铺和支付都要 ACTIVE | 不做 | 不做 | 当 ACTIVE |

出处：上架 workflows/list_new.py:29,319-322,1618-1626；推采集 workflows/product_refresh.py:68-97；维护 workflows/maintenance_scan.py:28-36、services/stores.py:124-190；问题商品 workflows/problem_scan.py:42-52；按采集结果删除的后两种 services/maintenance_intents.py:262-288,330-345，第一种 services/maintenance_intents.py:1230-1245（取数那条不看平台状态）；选品 PR #164 services/kpi.py:103。

停用删除这三行不许合成一行。照“暂停的店照做”去做第三种，会删掉暂停店里本来不该删的商品，删了回不来。“连续 15 天卖不了”包括断货、二手、渠道不符三种。改标题不在表里：旧系统 2026-09-05 起整路停着，切换时照样关着（services/maintenance_intents.py:418-439）。

这张表在新系统只写一处：`modules/shops` 的一个函数，进去是店铺和动作（停用删除还要带上来源），出来是“能”或“不能，因为……”。谁都不许自己判。

判断顺序也照搬：先看启用，没启用到此为止；启用了再看平台状态。名单读不到的时候不许当成“全都没启用”（services/stores.py:142-163）。

### 3.3 一家店失败了怎么办

1. 一家店出错不影响别的店（docs/conventions.md §四，134-173）。
2. 补试一次。**凭证被拒不补**（services/store_retry.py:25-64）。
3. 失败的店多于 max(3，总数除以 5) 家，当成大面积故障，**一家都不补**，合成一条说（services/store_retry.py:37-47）。
4. 归类只用六个词，每个词对应一个该做的事（services/store_retry.py:75-113）：

| 词 | 什么情况 | 该做什么 |
|---|---|---|
| 凭证失效 | 换令牌回 400、401、403 | 改凭证 |
| 代理无效 | 代理明确拒绝：报错里有 username/password、auth、407 | 改代理账号密码 |
| 代理波动 | 代理别的毛病 | 找代理商，多半自己会好 |
| 沃尔玛加状态码 | 沃尔玛回了错误码 | 看额度或等沃尔玛 |
| 网络未达 | 没打到；或走的那个出口不通、没核对过、对不上 | 看代理，或看“系统”页的“出口” |
| 其他 | 都不是 | 看日志 |

5. 拿不准的归“代理波动”，不归“代理无效”，免得让人去改一个没错的配置（services/store_retry.py:67-72）。
6. **缺席不等于停用**。缺席的意思是“这家店的数据不新”，下游要跳过它（services/store_absence.py:1-24）。
7. 缺席的算法：和全部店里最新的那家比，落后超过 **4 小时**算缺席。不用“离现在几小时”，那样每天早上全部店都会误判（services/store_absence.py:28-38,69-92）。
8. 落后超过 **72 小时**是长期缺席，不再每天重试，只点名（services/store_absence.py:40-45,129-144）。
9. 只看在营的店；在架是 0 的店不算缺席（services/store_absence.py:47-56）。
10. 查“谁缺席”这一步自己失败了，不许拦住整轮，但要写出来（services/store_absence.py:95-126）。
11. 重跑完要再看一眼数据真的新了没有。步骤都成功但数据没动，仍按缺席算（cli.py:524-553）。
12. 一次最多单独重跑 **5** 家缺席店，再多就是大面积故障（cli.py:453,497-502）。

### 3.4 换令牌和限速

1. 换令牌回 400、401、403 都是凭证坏了（api/_client.py:568-572）。令牌提前 60 秒当过期（:578）。
2. **所有连接 90 秒没动静就断**。走 SOCKS 代理时，网络库自己的超时不管用，旧系统实测卡过 2.5 小时（api/_client.py:46-51）。
3. SOCKS 的报错不在网络库的异常树上，要单独接（api/_client.py:69-81）。
4. 重试等待 2、4、8、16、32 秒，乘 0.5 到 1 的随机数（api/_client.py:118-129）。
5. 429 按平台回的时间等，最多 300 秒；没写、或者写的时间比 300 秒还远，就按 60 秒（api/_client.py:602-639）。远的那种新系统要把真时间记进 `shops.holds`，到点再来，不要 60 秒撞一次。
6. 没登记上限的接口直接报错，不许放行（api/_client.py:381-382）。
7. 时间窗 600 秒以上、或者上限 10 次以下的，计数放数据库里，几个进程一起数。数据库连不上就停，不许退回各数各的（api/_client.py:316-371）。
8. 一小时一次的接口，没额度就这轮放弃，不许睡着等。旧系统出过“等待 3595 秒”（api/_client.py:389-401）。
9. 本块用到的上限（每店，api/_client.py:268-310）。这是换过去以后的数；对照期只用旧系统剩下的那一点，数看 [13-cutover.md](../13-cutover.md) 第二节和 [move.md](./move.md) 第 4 节：

| 接口 | 上限 |
|---|---|
| 要报表 | 每小时 1 次。PR #164 改成 3660 秒，并写明隔了这么久第二份仍被 429，真实间隔不知道（PR #164 api/_client.py:269-273） |
| 查报表（列表和单查共用） | 每小时 18 次 |
| 取报表下载地址 | 每小时 18 次 |
| 余额 `payment/statement` | 每分钟 12 次 |
| Partner ID、仓库列表 | 每分钟各 40 次 |
| 承运商、建仓 | 每分钟各 8 次 |
| 绩效，每一项 | 每分钟 1 次，比率和明细各算各的 |

10. 店和店之间最多同时 24 家（services/stores.py:36）。大面积 429 或代理超时，先降这个数（docs/production_cutover.md §二）。

### 3.5 每天那一行（绩效、余额、单量）

1. **一天从哪算到哪**：团队设的时区 06:30 往前 24 小时。所以不能早于 06:35 跑（services/kpi.py:37,123-136；registry/schedule.py:149）。
2. **单数** = 这段时间内下单的 PO 数，去重。**销售额** = 订单行商品金额合计，不含运费和税。取消的单**没有剔除**，要照旧数才对得上（services/order_reporting.py:20-28）。
3. 拉到的总数、行数、不重复的 PO 数要对得上，对不上就报错，**不许写 0**（services/order_reporting.py:31-45）。
4. 近 7 天的单数和销售额每天重算；库和接口一致了才改；改的时候带上旧值，别人刚改过就不覆盖（services/order_reporting.py:58-109）。
5. **在线、有库存、无库存**：只数已发布、还见得到的；库存没读到算“无库存”（workflows/daily_report.py:156-167）。
6. 出日报之前，先把全部在线商品核对一遍，不用昨天 13:00 的数。旧系统每天 06:40 那条链第一步就是它（registry/schedule.py:143-154）；新系统是每天 06:00 那次整店核对。当天没拉全就不用旧数出报。旧系统是有一家没拉全就整份不出；新系统改成**那几列空着并点名**，别的店照出（workflows/catalog_sync.py:312-318；registry/schedule.py:149）。
7. **8 项绩效**：准时送达 `otd`、取消率 `cancellations`、有效追踪 `vtr`、卖家回复率 `srr`、退款率 `refunds`、差评率 `negativeFeedback`、退货率 `returns`、未收到 `itemNotReceived`（workflows/daily_report.py:240-244）。
8. 比率按这个次序取：`sellerAccountableRate`、`cumulativeRate`、`overallRate`，留两位小数（api/insights.py:23）。
9. 回 204 是“没有数据”，不是出错，写空（api/insights.py:55）。
10. 一项没拉到只空那一项，不影响整行（workflows/daily_report.py:193-204）。
11. 退款率那一组官方已经标了停用，旧系统照拉（api/insights.py:9-12）。哪天拉不到了写空，不算故障。
12. 明细接口要声明收二进制，不然回 406（api/insights.py:78-85）。
13. **回款** = 期末余额减冻结金额，**不减备用金**，因为期末余额里已经扣过（services/kpi.py:225-266）。
14. 支付状态不是 ACTIVE，或算出来是负数，回款写 0（services/kpi.py:271-273）。
15. 备用金取绝对值（services/kpi.py:267）。
16. 冻结金额的字段线上叫 `holdAmount`，官方文档写的是别的名字（services/kpi.py:235-237）。
17. “回款等待期”是一段文字，不是日期（workflows/daily_report.py:413-416）。
18. sellerId 从店铺网址里取，要先解码再找（services/kpi.py:255-262）。
19. **累计回款** = 每个账期实付之和，不是把每天的回款加起来。没有账期数据就空着，不写 0（workflows/daily_report.py:253-256；refdata/schema.sql:1625-1632）。
20. 店铺状态为空是“不知道”，不是“停用”（services/kpi.py:58-72）。
21. 卖家名称可以沿用旧的；**销售状态绝不沿用昨天的**（workflows/daily_report.py:111-152）。

### 3.6 店铺事件

1. 事件码共 23 个，分三类，照用原来的名字（services/store_events.py:40-121）。风险 7 个：`store_status_changed`、`payment_status_changed`、`sales_status_changed`、`tro_brand_hit`、`tro_brand_exposure`、`phishing_order`、`phishing_brand_exposure`。设置 11 个：`store_limits_changed`、`store_limits_columns_changed`、`store_limits_row_added`、`store_limits_row_removed`、`store_enabled_changed`、`store_registered`、`store_deregistered`、`store_scope_changed`、`claim_created`、`claim_released`、`ship_node_created`。运营 5 个：`list_round`、`maint_round`、`cleanup_round`、`clear_round`、`match_round`。其中 `store_limits_columns_changed` 说的是飞书表多了一列，新系统不会再产生，只为看旧记录留着。运营 5 个也只搬旧的，新系统不再写：每家店每轮做了几样，只记在 `work.runs` 的 `stats`，店铺详情“事件”页把 `work.runs` 里这家店的几行并着显示。
2. **轻重**：变成 TERMINATED，高；店铺或支付从 ACTIVE 掉下来，高；销售状态掉下来，中；恢复成 ACTIVE，只记不推；其余，中（services/store_events.py:232-242）。
3. **第一次看到不算变化，没拿到也不算变化**（services/store_events.py:251-268）。
4. 和上一次**非空**的值比，不是和昨天比。中间缺几天也不漏（services/store_events.py:325-340）。
5. 同一家店、同一天、同样的从什么变成什么，只记一次（services/store_events.py:310-323）。
6. **疑似 TRO**：支付从 ACTIVE 掉下来，而店铺**现在**还是 ACTIVE。店也停了的不算。店铺状态没拿到的不算（services/store_events.py:271-307）。
7. 运营类每店每轮一条，**绝不按 SKU 记**；全是 0 的不记（services/store_events.py:85-100,177-192）。新系统里这一条管的是 `work.runs`：一家店一轮一行，几个数写进 `stats`。
8. 记事件失败不许拖垮业务，但要让人看见（services/store_events.py:195-219）。
9. 事件只加不改，只有“推没推”能改。
10. **改设置的轻重**（services/store_config.py:62-135）：

| 改了什么 | 轻重 |
|---|---|
| 类目三格、配送限制 | 高 |
| 单店最大在线数、库存特殊要求：在 0 和非 0 之间变 | 高；只是数变了，中 |
| 最大库存：从没设到设、从设到没设 | 高；只是数变了，中 |
| 上架限制、下架限制、配送时长、四个区间倍率、维护仓库、商品上限 | 中 |
| 目标销售额、目标订单 | 只记 |
| 停用一家店 | 高；启用只记 |
| 删掉一家店 | 高；新登记只记（services/store_config.py:338-360） |

11. 推送的规矩（workflows/store_watch.py:57-194）：只推高的；超过 48 小时的不再推，但要报有几条压着；一条消息最多装 50 件；发失败不打“已推”，下次再发；**第一次上线先把旧的全部标成已推**，不然第一条消息是几个月的旧事。

### 3.7 仓库、报表、备份

1. 填的仓库必须被沃尔玛认过。认过的 24 小时内不再问；问不到可以沿用 30 天内认过的；沃尔玛**明确说不认识**，抹掉记录并**整店跳过**，绝不回落默认仓（services/store_limits.py:250-340）。
2. 默认仓（虚拟仓）在仓库列表里，编号等于 Partner ID（docs/multi_node_plan.md:78-81）。
3. 建仓：先按名字查有没有；先记账再发；4xx 是没成；5xx、没回应、读不出仓号是**不知道成没成，不许重发**；下次先反查，过了 10 分钟还查不到才许再建（services/ship_nodes.py:18,31,243-273）。
4. 建仓必填：名称、地址、城市、州、国家、邮编、时区；时区只能从官方那份名单里选；工作日和截单时间要一起给；两样空的字段要发空数组，不能发空值（services/ship_nodes.py:54-66,111-180）。
5. 建完仓，运费模板要人工在沃尔玛后台配，等 4 小时再填进店铺（docs/multi_node_plan.md；workflows/node_create.py 文件头）。
6. 清旧仓：现用仓以外有货就清，不看现用仓有没有这个商品。仓号没拿到的那份不碰。一批只装一家店一个旧仓。先跑完维护、等第二天拉完商品再清。第一次只清一家店，看完回执再清别的（workflows/node_clear.py:1-50）。
7. ITEM 报表的坑（services/item_reports.py:49-66；workflows/item_id_sync.py:14-60；api/reports.py:95-137）：
   - 类型和版本必须放在网址参数里，正文必须是一个 JSON 对象，空的也行。
   - 不带日期只回 1 行。默认要近 365 天，最多 729 天。日期要带毫秒。
   - 被拒绝的请求也吃掉那一小时的额度，创建不许自动重试。
   - 先睡再查，每 5 分钟一次，最多等 60 分钟。等不到就把编号留着，下一轮接着等。官方留 30 天。
   - 列表里找不到，每第 5 次才用单查。
   - SKU、Item ID、Item Page URL 三列缺一列就停。
   - Item ID 和网址末尾那串对不上的不写。和库里不一样的以报表为准。
   - 在售行 20 行以上、配上的不到 95%，点名“疑似不全”。
   - 有请求没编号、过了 15 分钟的，当成孤行收掉。
   - 拉在线商品时拿报表补漏，只认 48 小时以内的报表（workflows/catalog_sync.py:61,113）。
8. 备份：先写临时名，查一遍能读再改成正式名；留 14 天；只删自己命名的，不删本轮刚写的；半截文件要清掉（workflows/backup.py:34-95）。

### 3.8 通知怎么写

1. 第一行是结论加最重要的一个数。手机上只看得到第一行（services/notify_fmt.py:8-11）。
2. 主要的数是 0 也要写；例外的数是 0 就不写（services/notify_fmt.py:12-20）。
3. 每条提醒都写该怎么办（services/notify_fmt.py:21-23）。
4. 数字带千分位，金额带货币符号和两位小数（services/notify_fmt.py:24-26）。
5. 缺席的店写在**第一行**，不能藏在后面（services/notify_fmt.py:184-209）。
6. **没发出去就说没发出去**，不许写“已推送”（workflows/daily_report.py:575-583；docs/production_cutover.md §三）。
7. 通知失败不许拖垮正事（api/feishu.py:1198-1234）。
8. 对照期的提醒发到单独的测试群，不和旧系统的混在一起。已经交给新系统的店例外（考试的小店从第 1 天起），进正式群；别的店不推、不进待办的数。

---

## 4. 表

### 4.1 已有的表要补什么

[schema/](../schema/) 的 `shops.shops` 和已经写好的迁移（migrations/versions/0002_shops.py）各有对方没有的列，第 3 步改表时合成一张。

| 表 | 补什么 | 为什么 | schema/ 里 |
|---|---|---|---|
| `shops.shops` | 已经写好的迁移里那几列：`seller_name`、`link_state`、`link_note`、`link_checked_at`、`proxy_id`、`ship_node`、`modes`、`categories`、`enabled_at` | 现有页面要用 | 没写，它只写要紧的列。合的时候别丢 |
| `shops.shops` | `payment_state`（支付状态）、`payment_state_at` | 判疑似 TRO 要和平台状态两个一起看 | 已补 |
| `shops.shops` | `in_plan`（参不参加分配和占用，缺省参加） | 代替旧系统按店名里的字样判断（registry/resources.py:51-66） | 已补 |
| `shops.shops` | `seller_id` | 旧看板有，来自余额接口 | 还没有 |
| `shops.shops` | “启用必须有仓库”只管沃尔玛 | 现有约束会让 eBay 店启用不了（新：migrations/versions/0002_shops.py） | 没有这条约束，合表时照这句写 |
| `shops.shops` | `partner_id` 改名 `external_id` | 照 schema/ | 已改 |
| `shops.ship_nodes` | `confirmed_at`（沃尔玛最近一次认它是几点） | 3.7 第 1 条的 24 小时和 30 天要用 | 整张表没写，照已经写好的加一列 |
| `shops.shops` | `setup_limit`（沃尔玛的商品上限，缺省 5000）、`sell_off`（整店停售，缺省关） | 都是一家店自己的事，放进几家店共用的规则模板里，改一次会停掉好几家 | 已补 |
| `shops.haul_rules`、`shops.shop_rules` 的内容 | 定价区间允许“这一段不做”；`live_max` 允许 0；`off_max` 挪到 `submit.switches.daily_cap` | 见 2.7 | `daily_cap` 已有；规则两张表没写，照已经写好的改 |
| `work.runs` | `shop_id`（可空）、没做成的原因、`reason_code`（原因归哪一种）、`stats`（做了几样） | 运行记录页要靠它们写“为什么” | 已补 |

### 4.2 新增的表

都在第 5 步建，两张除外：`shops.shop_events` 第 4 步就建，因为审单命中黑名单邮编要写它；`shops.ship_node_requests` 在第 9 步。schema/ 里还没有，名字已经登记在 [03-database.md](../03-database.md) 第十节。

| 表 | 一行是什么 | 主要的列 | 谁写 | 留多久 | 连哪张表 |
|---|---|---|---|---|---|
| `shops.shop_syncs` | 一家店的一件定时的事 | `team_id, shop_id, kind`（订单、在线商品、余额、绩效、退货、结算、报表），`synced_to`（拉到哪一刻，订单和售后用），`ok_at, tried_at, fail_code, fail_note, fails_in_row, next_due_at`。已经写好的 `app.order_marks` 并进来，不留第二份 | 后台 | 一直只有这几行，原地改 | `shops.shops` |
| `shops.shop_daily` | 一家店一天 | `team_id, shop_id, day`，34 列里除店名外的每一列（金额存成分），`pulled_at`，`missing`（哪几列没拉到） | 后台 | 长期留。一年每店 365 行，很小 | `shops.shops`；单量来自 `orders.orders`、`orders.order_lines`；在线数来自 `listings.listings` |
| `shops.shop_events` | 一件事 | `team_id`，`shop_id`（空是整个团队的事），`event, kind`（风险、设置、运营；运营只有搬来的旧事件），`severity`（高、中、只记），`source, detail, happened_at, day` | 后台、网页（改设置时）。只加，不改不删 | 高和中长期留；只记的 2 年 | `shops.shops`；`detail` 里放订单行编号、品牌名 |
| `board.notify_targets` | 一个团队的一个推送出口 | `team_id`（不许空），`channel`（飞书群机器人），`url_sealed, kinds`（收哪几类），`on, tested_at` | 网页 | 一直 | `core.teams` |
| `board.notices` | 一条要发的消息 | `team_id`（不许空），`kind, level, merge_key, title, body, event_id`（可空），`state`（等着发、发了、没发出去、太旧不发了），`tries, last_error, created_at, sent_at` | 后台、网页 | 6 个月 | `shops.shop_events` |
| `board.system_notify_targets` | 系统消息推到哪个群 | 和 `board.notify_targets` 一样，少 `team_id` | 只有超级用户能改 | 一直 | 不连。没有团队数据 |
| `board.system_notices` | 一条不属于任何团队的消息：备份失败、磁盘满、后台停了、采集机掉线 | 和 `board.notices` 一样，少 `team_id` 和 `event_id` | 只有后台（`eqe_g_worker`）能写 | 6 个月 | 不连。没有团队数据 |
| `listings.report_requests` | 向沃尔玛要过的一份报表 | `team_id, shop_id, report_type, version, request_id, state`（准备要、要了、好了、用了、坏了），`counts, note, requested_at, ready_at` | 后台 | 2 年 | `shops.shops` |
| `listings.item_report_rows` | 最近一份 ITEM 报表里的一个 SKU | `team_id, shop_id, sku, item_id, life_state, publish_state, request_ref, reported_at` | 后台。一家店换一份就整店换掉 | 只留每店最新一份 | `listings.report_requests`、`listings.listings` |
| `shops.ship_node_requests` | 一次建仓 | `team_id, shop_id, name, body, state`（准备、成了、没成、不知道），`node_code, note, asked_by, created_at, ended_at` | 网页建，后台改 | 长期留，很少 | `shops.shops`、`shops.ship_nodes` |
| `shops.old_shops`（搬迁块建，见 [move.md](./move.md) 第 1 节） | 旧系统的一个店名对应新系统哪家店 | `old_name, team_id, shop_id, matched_by, checked_by` | 搬迁程序 | 旧库删掉以后再留 2 年 | `shops.shops` |
| `core.backups` | 一次备份或一次恢复检查 | `kind, started_at, ended_at, ok, file, bytes, checks`（恢复后各主表行数），`note` | 备份程序 | 2 年 | 不连。没有团队数据 |

约束：

- `shop_daily` 主键是店铺加日期。`shop_events` 对状态类事件用“店、码、日期、旧值、新值”做唯一，防重复。
- `notices` 对同一个 `merge_key` 同时只许有一条“等着发”。
- `report_requests` 同一家店、同一类型，同时只许有一条没结束的。
- 有 `team_id` 的表都用 schema/ 的 `core.team_table` 建隔离，`team_id` 不许空。它的规则是“团队等于当前团队”，空的永远不等，写不进去也读不出来，所以系统消息单独放两张没有团队的表：读给 `eqe_g_all`，网页的团队账号看不到。发送的程序是同一个，先发系统的。
- `item_report_rows` 一家店的在卖商品一个一行，不分区。

### 4.3 给别的块什么，要别的块什么

| 给谁 | 给什么 |
|---|---|
| 全部 | 店能不能做某个动作（3.2 那张表）；凭证和代理；每店规则；失败归类；领平台次数的函数 `shops.take_call`；记事件、发通知两个函数 |
| 在线商品块 | 报表台账、最近一份 ITEM 报表的行 |
| 选品块 | 每天每店的在线数、单量、状态历史；目标和上限；`in_plan` |
| 维护块、上架块 | 现用仓库、最大库存、商品上限、整店停售、每日上下架上限 |

| 问谁要 | 要什么 |
|---|---|
| 订单块 | 按时间段数 PO 数和商品金额的函数；结算账期表 `money.statements` 的“累计实付”；黑名单邮编命中的事件；当天新增问题单按店计数 |
| 在线商品块 | 每店完整拉完的时间；在线、有库存、无库存三个数 |
| 审核块 | TRO 品牌命中和波及哪些店两种事件 |
| 提交块 | 总闸和每店开关；整批被拒、结果不明两种通知。每店每轮做了几样，从 `work.runs` 的 `stats` 读 |
| 选品块 | 占用建立和释放两种事件 |

有几样要等后面的步，先空着，页面写“还没接”：审核块的 TRO 两种事件在第 6 步，提交块的两种通知在第 7 步，占用的两种事件在第 8 步，累计回款和当天新增问题单在第 9 步。

---

## 5. 后台任务和触发

时间都按团队设的时区，是换过去以后的钟点。对照期各种拉取几点跑，只看 [move.md](./move.md) 第 4 节。时区在设置里改（新：server/core/settings.py）。

| 任务 | 什么时候 | 做什么 | 失败怎么办 |
|---|---|---|---|
| `shops.check_link` | 人点；改凭证代理后；凭证坏了的店每天 09:00 试一次 | 换令牌、读 Partner ID、读仓库 | 店铺标六个词之一。坏凭证的店停掉所有定时拉取，只留每天这一次 |
| `stats.pull` | 每天 06:00 在线商品块把每家店整店核对一次（[upkeep.md](./upkeep.md) 第 5 节），一家店完整成功就接着做它的，最早 06:35；没核对完的 07:20 也做，那三列空着 | 余额、8 项绩效、单量，写一行 | 5 分钟后补一次。再不行记缺席 |
| `events.from_daily` | 写那一行的同一个事务 | 和上一次非空值比，记事件，更新店铺的平台状态 | 随事务 |
| `stats.recount` | `stats.pull` 做完接着做 | 近 7 天两列重算 | 保留旧值，点名 |
| `stats.daily_message` | 全部店做完就发；最晚 08:00 | 发日报 | 见推送 |
| `notices.send` | 有新消息就排，等 60 秒把同一团队的合成一条 | 推飞书群 | 5 分钟后再发；一直不成的，待办页顶上写“几条提醒没发出去”；超过 48 小时标“太旧不发了”并计数 |
| `reports.request`、`reports.wait` | 每天 05:00，在售商品缺编号的店 | 要报表；每 5 分钟看一次，最多 60 分钟 | 没额度或没等到都不算失败，编号留着，第二天接着等 |
| `shops.refresh_nodes` | 每天一次，跟着 `stats.pull` | 读仓库列表，更新 `confirmed_at` | 沿用 30 天内的 |
| `system.backup` | 每天 02:00；**每次改表之前** | 备份、校验、复制一份到别处 | 发系统消息 |
| `system.restore_check` | 每周日 03:30 | 恢复到一个临时库，数主表行数，删掉 | 发系统消息 |
| `system.watch` | 每分钟，**不经过后台进程**，由系统定时单独拉起，用看门自己的账号 | 查三件事：`core.health` 里后台、写入者、采集接口有没有两分钟没报到的；`core.health` 里 `orders_pull` 那一行，后台每拉成一家店的订单就报一次，30 分钟没报到就发（对照期订单每小时只拉两次，先放宽到 90 分钟，不然天天误报）；备份和磁盘那两样报的是不是“好” | 自己直接发，不走队列。群的地址放在看门自己的设置文件里，数据库停了也发得出去 |
| `system.missed` | 每 10 分钟 | 看 `shop_syncs.next_due_at`，同一件事连着两次没成就提醒 | 同一店同一件事一天最多提醒一次 |
| `system.unstick` | 每分钟 | “正在做”但 5 分钟没动静的，标“中断”，把位子让出来 | 不然这家店这件事永远排不进去 |

几条规矩：

- **一家店一个任务**，店和店互不等。
- **大面积失败合成一条**：10 分钟内同一种原因失败的店多于 max(3，总数除以 5)，只发一条“疑似代理商或网络故障，共几家”。
- **哪些要推，哪些不推**：

| 推 | 不推，只在页面看 |
|---|---|
| 高危事件：店铺或支付掉下来、终止、疑似 TRO、黑名单邮编命中、停用或删除店铺、改类目、整店停售 | 中和只记的事件 |
| 凭证失效、代理无效：第一次出现推一次，之后写进每天的日报 | 代理波动、网络未达，一次就好的 |
| 该跑没跑、后台停了、30 分钟没有一家店拉成订单 | 单次失败、补试救回来的 |
| 整批提交被拒、结果不明超过时限 | 单条被拒 |
| 备份失败、恢复检查失败、磁盘不够 | 备份成功 |
| 每天一条日报 | 每件事跑完的“成功” |

- **日报里写什么**：第一行是几家店、几单、销售额、几件要处理的事。下面依次是高危变化、其余状态变化、连不上的店、该跑没跑的、今日新增问题单前 5 家店、昨晚备份成没成。都没事就写“昨晚一切正常”。
- 一个团队一条日报，只写自己的店。系统的事不进团队的日报，发到系统消息那个群。

---

## 6. 怎么做

下面的“小步”是本块自己的先后。“归哪一步”是总方案的步号，见 [01-steps.md](../01-steps.md)。

| 小步 | 归哪一步 | 做什么 | 依赖 | 单独验收看什么 |
|---|---|---|---|---|
| **小步 1 店铺和连接** | 合表在第 3 步，其余第 5 步 | 两份 `shops.shops` 合成一张；代理改成三种明写的选法“不动、用这个、改走登记过的出口”，改走出口多确认一次；90 秒断开；坏凭证的店停拉；批量测试；凭证由 `./move shops` 加密送来，`erp move load` 写进加密的列，不做从表格导入的工具；换凭证先测通再换上，不通留旧的；`old_shops` | 第 2 步写好的店铺块 | 第 7 节 A |
| **小步 2 规则补齐** | 补列在第 3 步，其余第 5 步 | 4.1 里规则和店铺的几处补充；从限额表导入的工具；导入前先出“这几格要人看一眼”的清单 | 小步 1 | 第 7 节 B |
| **小步 3 失败怎么办这一套** | 第 5 步 | `shop_syncs`；六个词；补试一次；大面积判断；卡住让位；3.2 那张表写成一个函数 | 小步 1 | 第 7 节 C |
| **小步 4 每天那一行** | 第 5 步 | 三个接口、`shop_daily`、绩效页、近 7 天重算、旧历史导入 | 小步 1、3；订单块的计数；在线商品块的三个数 | 第 7 节 D |
| **小步 5 事件** | 第 5 步 | `shop_events`；状态对比；改设置时记事件；店铺详情“事件”页；旧事件导入 | 小步 4 | 第 7 节 E |
| **小步 6 通知** | 第 5 步 | 飞书群机器人；合并、重发、太旧不发；日报；单独的看门程序；待办页顶上“几条提醒没发出去”那一句 | 小步 3、5 | 第 7 节 F |
| **小步 7a 报表** | 第 5 步 | 报表台账和 ITEM 报表（切换前必须有）。在线商品块要用它补漏，所以不和建仓绑在一起 | 小步 1、3 | 第 7 节 G 第 1、2 条 |
| **小步 7b 仓库** | 第 9 步，切换以后再做 | 建仓、清旧仓（可以以后） | 小步 7a | 第 7 节 G 第 3、4 条 |
| **小步 8 备份、部署、权限** | 第 5 步 | 备份加异地加主密钥加恢复检查；改表前自动备份；开机自启；邀请同事、改密码、成员看得到什么；搬到正式机器 | 小步 1 | 第 7 节 H |

先后：小步 1 做完，小步 2、3、8 可以同时做。小步 4 要等 3。小步 5 等 4，小步 6 等 5。小步 7a 等 1 和 3，7b 等 7a 和提交块的总闸。

权限照已经写好的：团队管理员能登记店、改凭证、改规则、启停店铺；成员不能（新：server/core/permissions.py:8-19）。要加的动作：填推送地址、看余额和回款、建仓、清旧仓，只给团队管理员；看系统页、看备份、改系统消息的推送地址，只给超级用户。建团队只在命令行，不做进网页（schema/ 的权限就是这么收的）。

**切换前新系统对真店能做什么**

| 能 | 不能 |
|---|---|
| 换令牌、读 Partner ID、读仓库列表 | 建仓、清旧仓 |
| 读余额、读绩效 | 任何提交。例外只有一家：换之前拿来考 21 天的那家小店 |
| 读旧系统已经下载好的 ITEM 报表；自己只拿一家店在 22:00 试通一次 | 向别的店要报表。每家店每小时只能要一份，新系统要了，旧系统当天就要不到 |

沃尔玛按店算次数，两套系统加在一起数。所以对照期几点拉、每分钟几次，只看 [move.md](./move.md) 第 4 节，这里不另写。每天那一行按固定的时间段算（3.5 第 1 条），晚拉不影响单数和销售额。切换当天改回第 5 节的钟点。对照期的推送发到单独的测试群，免得和旧系统的混在一起。

两套系统各自换令牌，会不会让对方的作废：**没核实**。第 5 步接第一家真店那天，先拿它试 5 分钟，做法在 [move.md](./move.md) 第 4 节。会互相踢，就不能两边同时读，改成只比副本。

---

## 7. 怎么算过关

新旧对比的办法：在新机器的副本库 `old_copy` 上比，它每天补一轮差量。不连旧系统正在用的库。

**A. 店铺和连接**

1. 导入后，新系统店铺数等于凭证表行数，加上不在凭证表里、按历史建成“已关”的那几家；启用的店数相等。
2. 每家店算出来的完整代理网址，新旧各取指纹比（指纹是一串只能比对、反推不出原文的字），全部相同。没填代理的店名单相同，每家都选了登记过的出口。半配的店名单相同，而且新系统里启用不了。
3. 共用代理的分组和 `egress_preview` 的输出一组一组对得上。
4. 批量测试：每家店拿到的 Partner ID 和旧库最近一条快照里的相同。
5. 假平台演练：换令牌回 400，店铺标“凭证失效”，24 小时内这家店只再试 1 次。
6. 假代理连上后不出声：90 秒内断开，标“代理波动”，没有换别的路。
7. 改店名时不带代理字段：代理不变。选“改走登记过的出口”：要多点一次确定。两样都没选：测试连接点不动，也启用不了。
8. 日志、接口返回、错误正文里搜不到任何一个凭证原文。

**B. 规则**

1. 限额表每家店每一格，按“旧系统实际怎么用”换算以后，和新系统读出来的一样。18 列乘店数，全部相等。“下架限制”那一列例外：删除 200、停用 100 是新定的数，不和旧表比，只核对每家店两个数都填了。
2. 拿全部在线商品算一遍售价，新旧逐条比，0 差。对照时新系统照旧系统的浮点取整算；换成十进制是切换稳定以后的事，单独做、单独比。没有倍率的那一段，两边都是“不定价”。
3. 库存换算：有没有货都没采到，写 0；写着有货但几件不知道，写本店最大库存，没设写 10；4 写 0；5 写 5；上限 3 时 5 写 3；停售的店全是 0。上架和维护共用这一处函数（旧：services/store_limits.py:127-153；services/amz_source.py:67-71）。旧采集器把“几件不知道”填成 999，旧函数遇到空会写 0，所以这一种和旧系统对照时单列一类，不算差错。
4. 填了 0 的上架限制、下架限制、配送时长，都列出来由人看过。

**C. 失败怎么办**

1. 假平台让 50 家店里 1 家失败：别的 49 家照做，这家 5 分钟后补一次。
2. 让 11 家同时失败（多于 50 除以 5）：一家都不补，只有一条通知。
3. 六种故障各造一次，归的词全对。
4. 做到一半杀掉后台进程：5 分钟内那条运行变成“中断”，下一次能排进去。
5. 3.2 那张表每一格一个测试。

**D. 每天那一行**

1. 旧历史导入：行数相等；每列非空的个数相等；金额合计相等。
2. 新旧两边同一天的行逐列比。小步 4 做完先连续比 3 天；正式对照看 [13-cutover.md](../13-cutover.md) 第三节，最后 14 天要连续全过。分两层：
   - 算法：拿旧库副本里当天的数算，除影刀那两列外逐列 0 差。“累计回款”和“新增问题单”第 9 步才有数，之前写“还没接”，不写 0，接上那天起单独再数 14 天。
   - 自己拉的：单数、销售额必须完全一样（同一个时间段）。余额类也必须一样，除非这家店正好在两次之间出了结算。绩效 8 项和在线、有库存、无库存三列，两边拉的时刻不同，允许差，差的要重拉一次核对。每一处不一样都写出原因，说不清的按新系统错了算。
3. 拉绩效时让其中一项失败：只空那一项。
4. 在线商品没拉全的店：三列空着，页面写“今天没拉全”，不是 0。
5. 绩效页在旧数据全部搬进来以后，打开和筛选都在 1 秒内。

**E. 事件**

1. 旧事件搬完，按码、按轻重分别数，个数一样（运营类 5 个码也在内）。
2. 把旧的每日快照从头放一遍，新程序算出的状态事件和旧账本里的逐条比。旧账本开始记之前的那些天除外。
3. 疑似 TRO 四种情形（services/store_events.py:278-283 的表）各一个测试。
4. 改类目、改倍率、停用、把最大在线数改成 0，各产生一条事件，轻重和 3.6 第 10 条的表一样。

**F. 通知**

1. 造一个高危事件，60 到 120 秒内测试群收到；造在已经交给新系统的店上，正式群收到。同一分钟 5 个，只收到一条。
2. 把推送地址改错：事件显示“没发出去”，待办页顶上写着几条没发出去；改对以后自动补发。
3. 杀掉后台进程、停掉数据库，各试一次：10 分钟内收到看门程序发的提醒。
4. 停掉全部订单拉取：40 分钟内收到。
5. 日报的店数、单数、销售额等于绩效页当天的合计。
6. 切换前 7 天，新系统推到测试群的高危事件，旧系统也推了；旧系统推的，新系统没有漏。

**G. 报表和仓库**

1. 拿 1 家店要一份 ITEM 报表（对照期只许这一次），补出来的编号和旧库这家店的一致。
2. 等的过程中重启后台：不会要第二份，接着等原来的编号。
3. 假平台：库没认过，或者旧系统还在管这家店，建不了仓。都满足了，建仓时断线，状态是“不知道”，再点一次先反查，不会建出两个。
4. 清旧仓的清单和旧命令 `node_clear --dry-run` 的清单逐条比，一样。这条命令由同事在旧机器上跑。切换以后才做的话，旧命令已经不能跑，改成拿旧库副本算同一份清单来比。

**H. 备份、部署、权限**

1. 在另一台机器上，只用异地那份备份和单独存的主密钥，能把库恢复出来，并且解得开一家店的凭证。计时，写下来。
2. 恢复以后没敲 `erp confirm`：平台、采集、提醒、AI 一样都发不出去。敲过以后：总闸是关的，代次加了一，备份里装好没发的那几批发不出去。
3. 成员账号调每一个新接口，看不到别的团队，也看不到余额和回款（先按“只给团队管理员看”做）。
4. 重启机器，不登录、不开终端，网页和后台都能起来。

---

## 8. 切换当天这一块要搬什么状态

几点停旧、几点搬、几点开新的，只看 [13-cutover.md](../13-cutover.md) 第六节和 [move.md](./move.md) 第 6 节，这里不另写。次序是：先停旧调度，等旧系统手上的做完，导飞书最后一次差异，再取消“启用”，做最后一次备份（只归档），用搬家工具的最后一轮差量搬。切换前每天那一轮就是试搬。

| 搬什么 | 旧表、旧字段 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| 旧店名对照 | 凭证表的“店铺”，加旧库里出现过的所有店名（`ops.store_kpi_daily.store`、`orders.order_lines.store`、`catalog.walmart_items.store` 等） | `shops.old_shops` | 旧库每一个店名都对得上一家店，剩 0 个。**这一步不过，别的都不许搬** |
| 店铺 | 凭证表的店铺、启用；最近一条快照的 `partner_id`、`seller_id`、`seller_name` | `shops.shops` | 启用、停用、已关三种各几家，和**取消“启用”之前最后导出的那一份**凭证表相等，小店除外：它在那一份里没勾，新系统里照旧启用，所以启用的家数要多一家。取消以后不许再从凭证表导“启用”：那时每家店都是没启用，照着搬会把全部店变成停用，核对还显示通过。已经不在凭证表里但有历史的，建成“已关” |
| 凭证 | 凭证表 ClientId、ClientSecret，只走 `./move shops` 那条加密的路，不进导出的文件，也不由人一家一家填 | `shops.shop_keys` | 每家启用的店实际测通一次 |
| 代理 | 凭证表五列，同上 | `shops.proxies` 和 `shops.shops.proxy_id` | 完整网址的指纹全部相同；没填代理的店名单相同，每家都选了登记过的出口 |
| 规则 | 限额表 18 列（“下架限制”不搬旧数，填新定的两个上限） | `shops.haul_rules`、`shops.shop_rules`、`submit.switches.daily_cap`，和 `shops` 的 `modes`、`categories`、`ship_node`、`setup_limit`、`sell_off` | 第 7 节 B 第 1 条，当天重比一遍 |
| 不参加分配的店 | `ALLOC_EXCLUDE_STORES`，没配时用代码里的缺省字样（registry/resources.py:51-66） | `shops.shops.in_plan` 关 | 名单逐个念给所有者确认 |
| 写在环境变量里的业务数 | `ALLOC_EXCLUDE_STORES`；`AMZ_IN_STOCK_QTY`，有货但几件不知道时写几件（services/amz_source.py:71）；`MATCH_INVENTORY_QTY`，跟卖铺几件（services/maintenance_intents.py:788）。后两个代码缺省都是 10，生产上是不是 10 没核实 | 店铺规则、分配设置 | T 前 14 天在生产机上只读抄下真值，和新系统的数逐个对。不同的以生产为准 |
| 每日快照 | `ops.store_kpi_daily` 全部列，`prev_payout` 已经不用，存进备注列 | `shops.shop_daily` | 行数、每列非空数、金额合计。一家店改过名、同一天有两份的，留现用店名那份，另一份只留在归档里 |
| 平台状态 | 每店最近一条非空的 `store_status`、`payment_status` | `shops.shops.platform_state`、`payment_state` | 每店一致。**这个不搬，切换当天停用的店会照样上架** |
| 店铺事件 | `ops.store_events` 全部，含 `notified_at` | `shops.shop_events` | 按码、按轻重、按推没推三样分别数。推没推要一起搬，不然推过的会再推一遍 |
| 还没推的高危 | `notified_at` 为空、48 小时内的 | 让旧系统停之前推完。没推完的在新系统标“等着发” | 停旧之前这个数是 0 |
| 认过的仓库 | `ops.node_validations` 的 `validated_at` | `shops.ship_nodes.confirmed_at` | 行数相等 |
| 没有结果的建仓 | `ops.ship_node_requests` 里 `pending` 的 | `shops.ship_node_requests`，状态“不知道” | 个数相等；逐个去沃尔玛看有没有建成 |
| 建仓历史 | 同一张表其余的行 | 同上 | 行数 |
| 没等到的报表 | `ops.report_requests` 里 30 天内没结束的 | `listings.report_requests` | 个数相等。不搬的话当天要不出第二份 |
| 最近一份 ITEM 报表 | `catalog.item_report_rows`，只搬 48 小时以内的，更旧的没人认 | `listings.item_report_rows` | 每店行数相等。不搬也能开，但头一两天拉在线商品没有补漏 |
| 一小时内用过的次数 | `ops.rate_events` | 不搬。停旧到开新隔 1 小时以上，小时额度自然清零 | 不用 |
| 推送地址 | `.env` 的 `FEISHU_WEBHOOK_URL`。旧系统如果用的是 `FEISHU_NOTIFY_TO`（发给人），搬不过来，要新建一个群机器人 | `board.notify_targets`；系统消息的进 `board.system_notify_targets` | 各发一条测试，人收到。对照期就填好两个：测试群和正式群，旧系统还在管的店进测试群，交给新系统的进正式群 |
| 运行历史 | `ops.runs` | 不搬，留在旧库备份里 | 能查到就行 |
| 配置快照 | `ops.cursors` 的 `store_config` | 不搬，新系统不用 | |
| 去重表 | `ops.dedupe` | 不归本块，由提交块和维护块认 | |

**停旧的清单**，每一条都要有人在生产机上看着做。几点做看 [move.md](./move.md) 第 6 节：

1. 系统定时 `launchctl list`，旧的全部卸掉。至少有 feed_poll、store_watch、order_chain、product_ingest 四条。
2. 智能体平台的定时任务列表，2.4 表里其余 10 条全部关掉。
3. 更早一代的定时和常驻进程，照旧仓库 `docs/legacy_schedules.md` 的 A、B、C 三节逐条核对都已经停了，写着“没启用”的也要复核一次。**取消飞书的“启用”挡不住它们**：它们不看飞书，也不读旧仓库的 `.env`。所以它们自己的店铺密钥要挪走，并且进程列表里没有它们。那份清单里写着不属于旧仓库的先别动，见 [move.md](./move.md) 6.2 节和 [../14-defaults.md](../14-defaults.md)。
4. 影刀的每日任务切换当天关掉。程序留 14 天只为退回，不给新系统供数。
5. 旧系统的 `.env` 改名，防止有人手动跑命令。等搬完、核对全部通过才改：导飞书最后一次差异还要靠里面的密钥。

只取消“启用”不算停。旧程序读到一家启用的都没有，会当成读表出错，照样给全部店推采集、写建议（services/stores.py:142-163）。定时停不掉的，先结束它的进程，没停干净不往下走。

停完满 1 小时，看三样：除了最后那次备份，`ops.runs` 没有新行；旧采集器没有新批次；沃尔玛那边没有新的提交。三样都对，才许打开新系统的总闸。总闸几点开、先开哪个动作，看 [13-cutover.md](../13-cutover.md) 第六节。

**要退回旧系统**：这一块退得回去，T 后 14 天以内。先照 [13-cutover.md](../13-cutover.md) 第七节那六样按顺序做完，次序只看那里，这里不另写。退回包要关了总闸现做，不能用凌晨自动生成的那份。做完了，才照切换前导出的那一份勾“启用”、刷新店铺快照、开旧调度。本块要放进退回包的四样：

| 带回什么 | 写回哪里 | 不带回会怎样 |
|---|---|---|
| 新系统期间改过的凭证、代理、每店规则 | 飞书店铺凭证表、上下架限额表，按操作记录抄 | 旧系统用旧的连、按旧的算 |
| 每日快照 | `ops.store_kpi_daily` | 日报缺天，月销售额和累计都少 |
| 店铺事件，连同推没推 | `ops.store_events` | 推过的提醒再推一遍 |
| 新建的仓，包括没结果的 | `ops.ship_node_requests`，没结果的写成 `pending` | 再建一个 |

**清密钥**：T 后 14 天，不再可能退回了，把飞书凭证表里的密钥列清掉，店铺密钥和代理密码全部换一遍。在这之前同一份密钥有两个地方存着。表本身 T 后 90 天删。

---

## 9. 要所有者定的

要所有者定的事在 [../20-decide.md](../20-decide.md) 的“到那一步再问你”和“想改你原来规则的”两张表里，先按一种做法往下做的小事在 [../14-defaults.md](../14-defaults.md)。本文里这两条在“想改你原来规则的”那张表里，到第 5 步之前所有者没说可以，就照旧系统做：日报不要影刀那两列（2.2 节）；跑成功的不推（第 5 节）。

---

## 10. eBay 放在哪

### 10.1 不挡切换

- eBay 现在**没有在生产跑**。PR #89 没合并，10 条工作流一条都没进调度表，没连过真的 eBay（eBay：registry/schedule.py 里没有 eBay 的条目；docs/ebay_design.md §十二 的进度写着“等密钥到位后在沙箱验收”，那份文档自己列的最后一件事“真账号试跑”没开始）。
- 所以切换那天没有 eBay 的状态要搬，也没有 eBay 的旧程序要停。
- 结论：**全部重写完再切换**的“全部”不包括 eBay。建表时给它留好位置，功能放第 12 步，在切换稳定以后做。

### 10.2 10 条工作流去哪

| 旧的 | 它做什么 | 新系统里是什么 | 出处（eBay 仓库） |
|---|---|---|---|
| `ebay_authorize.py` | 卖家点授权，换长期令牌，约 18 个月 | 店铺页登记 eBay 店的第 1 步，和沃尔玛的“测试连接”同一个位置 | workflows/ebay_authorize.py:1-23 |
| `ebay_account_health.py` | 看授权还在不在、快到期没有、额度多少 | 任务 `ebay.check_link`，每天一次，状态写在店铺列表 | workflows/ebay_account_health.py:1-24 |
| `ebay_bootstrap_account.py` | 开通业务政策，建付款、退货、物流三份政策和一个发货地 | 登记的第 2 步。先查后建，要发什么先给人看 | workflows/ebay_bootstrap_account.py:1-37 |
| `ebay_taxonomy_sync.py` | 拉 eBay 类目树和属性要求 | 任务，每周比一次版本，变了才拉 | workflows/ebay_taxonomy_sync.py:1-23 |
| `ebay_catmap_suggest.py` | 让模型建议“亚马逊类目对应哪个 eBay 类目” | 类目对照页的“出建议” | workflows/ebay_catmap_suggest.py |
| `ebay_catmap_promote.py` | 人逐条放行对照 | 同一页的“通过” | workflows/ebay_catmap_promote.py |
| `ebay_catmap_promote_file.py` | 把已认可的整份对照一次装进去 | 一次性导入，核对文件指纹 | registry/ebay.py:400-412 |
| `ebay_list_new.py` | 按上架表点名上架：占位、建商品、建报价、发布 | 上架页选 eBay 店。提交走同一套总闸和台账，三步各一条流水 | workflows/ebay_list_new.py:1-60 |
| `ebay_reconcile.py` | 结果不明的去 eBay 查清楚 | 提交块“结果不明”的收口，加一个 eBay 的查法 | workflows/ebay_reconcile.py:1-31 |
| `ebay_sync.py` | 价格和库存跟着亚马逊 | 任务，有新采集结果就算，变了才发 | workflows/ebay_sync.py:1-59 |

### 10.3 4 张飞书表去哪

| 旧表 | 去哪 | 出处 |
|---|---|---|
| eBay 应用表（应用、环境、AppID、CertID、RuName、代理五列） | 新表 `shops.ebay_apps`，密钥加密；代理用已有的 `shops.proxies` | eBay：registry/ebay.py:240-255 |
| eBay 账号表（账号、应用、环境、启用、站点、刊登容量） | `shops.shops`，平台写 ebay；容量用规则里的“产品数上限” | eBay：registry/ebay.py:259-271 |
| eBay 定价表（账号、落地价起、落地价止、倍率） | 规则里的定价区间，从 0 起、首尾相接、末段不封顶 | eBay：registry/ebay.py:278-288 |
| eBay 上架表（人填店铺和 ASIN，程序写其余列） | 上架页和在线商品页 | eBay：registry/ebay.py:541-570 |

库表 11 张：令牌 `ebay_auth.ebay_tokens` 那边没有加密，新系统里一律**加密**存；`ops.ebay_api_usage`、`ops.ebay_calls` 由 schema/ 的计数和提交台账接；`catalog.ebay_accounts` 并进店铺；`catalog.ebay_listings` 并进 `listings.listings`，另加一张 `listings.ebay_details` 放 offerId 和政策编号；`catalog.ebay_brand_claims` 并进占用；四张 `audit.ebay_category_*` 加 `audit.ebay_categories`，共五张，是公共资料，放进 `review.ebay_types`（eBay：refdata/schema.sql:2236-2472）。

### 10.4 接进来时必须照搬的

1. 审核通过的才能上（eBay：docs/ebay_design.md §一 D6）。类目对照要人放行（D7）。九个亚马逊大类不上（D19）。
2. 有货写 5，没货写 0，**不下架、不删除**（D9）。
3. 价格 = 到手价乘倍率，运费写 0（D10、D11）。差不到 1 分不发（eBay：registry/ebay.py:139）。
4. 每个账号 1000 条（D8）。一个产品、一个品牌各只归一个 eBay 账号；和沃尔玛不互相占（D5）。
5. UPC 从同一个池领，但**不和沃尔玛共用同一个号**（D12）。结果不明的号永不回收（§十 第 11 条）。
6. 一条刊登 24 小时最多改 200 次，官方上限 250（eBay：registry/ebay.py:146-151）。一批最多 25 条（:144）。可重试的失败最多试 3 次（:138）。
7. 短期令牌提前 300 秒换；长期令牌剩 30 天提醒，剩 7 天当失败（eBay：registry/ebay.py:227-228；300 秒那条在 :226）。
8. 上架三步每一步先记账再发，结果不明不许重发。改价改库存发的是绝对值，结果不明可以下一轮照目标再发（§十 第 3 条）。
9. 发给 eBay 的任何字段里不许出现 ASIN（§十 第 6 条）。
10. 48 小时没采到的整条不动。没读到不是没货（eBay：workflows/ebay_sync.py:20-32）。

### 10.5 先决条件

**要所有者做的**（eBay：docs/ebay_design.md §十三）：注册开发者账号，拿沙箱密钥，建 RuName 和一个沙箱卖家；申请正式密钥前先处理“用户注销通知”；定每个账号的定价区间和倍率。

**要系统先有的**：

1. 商品库和审核结论（审核块）。
2. 提交总闸、台账、结果不明的收口，已经在沃尔玛上跑稳。
3. UPC 池能记“这个号用在哪个平台”。schema/ 的 `listings.upcs` 记着领给哪家店、哪个商品，店分平台，够用。
4. 采集能按“在线的 eBay 商品”推。只在 eBay 上的商品没有别的任务替它采。
5. 一个公网能访问的 HTTPS 地址。**拉 eBay 订单之前必须有**，而新系统只开给虚拟内网（[../18-deploy.md](../18-deploy.md) 第二节），到时只对公网放开 eBay 要的那一个路径。只上架、不拉订单，可以先申请豁免。
6. 限速能按“开发者应用”数。eBay 每天的总量是按应用算的，领名额时写 `app:应用名`，沃尔玛写 `shop:店铺编号`，按哪种数登记在 `shops.platforms` 的 `counts_by`（eBay：registry/ebay.py:82-91）。
7. `shops.shops` 的“启用必须有仓库”只管沃尔玛。

### 10.6 要改正的三处说法

- 过关里没有“下架一个”这一项。PR #89 没有下架，所有者定的是不下架只改 0。[01-steps.md](../01-steps.md) 第 12 步已经写成“上架一个、改价一次、库存改成 0 再改回 5”，照它验收。
- “eBay 不用填密钥”只对一半。卖家不用填，但应用要三样：App ID、Cert ID、RuName。
- PR #89 缺省就真跑（§十 第 10 条）。新系统反过来：总闸缺省关，先看清单再点。
