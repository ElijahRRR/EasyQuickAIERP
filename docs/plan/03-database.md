# 数据库

**表的准确样子以 [schema.sql](./schema.sql) 为准**，这一篇用话说清每张表存什么、为什么这样分。schema.sql 是目标，不是迁移文件；它的每一处保护都有测试（`tests/schema/rules.py`，371 条，跟着 `./dev check` 一起跑）。改了结构，这三样一起改。

三个区域：

| 区域 | 放什么 | 团队隔离 |
|---|---|---|
| `app` | 团队自己的：店铺、订单、商品库列表、在线商品、提交账本、操作记录 | 有 |
| `shared` | 大家共用的：亚马逊商品、各邮编的价格、采集记录、规则数据、公共黑名单 | 商品资料没有；按买家邮编采的那部分有 |
| `jobs` | 后台任务，由 Procrastinate 自己管 | 没有，页面不直接读 |

数据按脾气分三种，不混在一张表里：

| 哪一种 | 例子 | 怎么存 |
|---|---|---|
| 现在的样子 | `product_offers`、`listings`、`orders` | 一个东西一行，原地改，值没变不写 |
| 发生过的事 | `offer_obs`、`collect_log`、`submission_events` | 只加不改。大的按月分开，到期整月拿掉 |
| 给网页看的 | `team_products`、`list_counts` | 又窄又小，从上面两种抄过来 |

通用规矩：

- 主键是自己的编号。PO 号、SKU、ItemID、ASIN 单独存一列，不当主键。
- 时间存 `timestamptz`。金额存整数的“分”（列名带 `_cents`），不用小数：有团队隔离时，小数比大小用不上索引，原因见 [11-queries.md](./11-queries.md)。账单这类只加总、不筛选的，用 `numeric(12,2)`。
- 没采到存空，不存 0。解析器自己补的默认值，在 `guessed` 里写明是哪几样。
- 平台给的状态和我们的决定不放在同一列。
- 历史类的表只加不改，程序账号没有改和删的权限。
- 团队表的外键带上 `team_id`，一家店的订单不可能挂到别的团队下面。
- 要“记得做”的事交给数据库自己做：价格变了记一笔要抄、标题变了改搜索的词、提交状态变了写流水。程序忘不了，因为不归它管。

## 一、团队、账号、操作记录（已写好）

**`app.teams`** 团队。只有名称，只能用命令行建。“机审拿不准的由用户看”是每家店的规则，存在 `haul_rules` 和 `shop_rules` 里。

**`app.users`** 账号。邮箱、姓名、密码哈希、是不是超级用户、属于哪个团队、身份（管理员或成员）、连续输错次数、锁到几点。超级用户不属于任何团队，其他人必须属于一个。

**`app.sessions`** 登录会话。只存令牌的哈希、过期时间。退出登录就删。

**`app.operations`** 操作记录。团队、谁、动作、对象、一句话说明、改前、改后、时间。只加不改。**`app.request_keys`** 同一个请求来两次，返回第一次的结果。

## 二、店铺（已写好，补几列）

**`app.shops`** 店铺，永不删，解绑改状态。

| 列 | 说明 |
|---|---|
| `team_id`、`platform`、`name`、`seller_name` | 同一团队内店铺名不重复 |
| `external_id` | 沃尔玛 Partner ID，或 eBay 用户编号。同一时间只能有一个团队在用；解绑了再登记，接回原来那一行 |
| `status` | 草稿、已启用、已暂停、已解绑。这是**我们定的** |
| `link_state`、`link_note` | 连接正常、凭证失效、代理不能用、连不上。这是**试出来的** |
| `platform_state`、`payment_state` | 在营、暂停、终止；能不能收钱。这是**平台说的**，两样分开存：店还在营、钱先停，多半是被投诉侵权。连得上不等于没被暂停：旧系统里出过店被终止了、接口照样能调的事 |
| `items_checked_from`、`items_checked_to`、`stock_checked_*` | 最近一次完整核对，从几点读到几点。判断“改没改成”“是不是真的没了”都要用它 |
| `ship_node`、`modes`、`categories` | 写库存用哪个仓库、运营模式、大类目 |
| `in_plan` | 参不参加选品分配。旧系统靠店名里的几个字判断，改个名就变了 |

凭证 `shop_keys`、代理 `proxies`、仓库 `ship_nodes`、搬砖规则 `haul_rules` 和 `shop_rules`：照已经写好的。有四处不补会把价改错或把店停错。规则里两处还没补，做到那一步时补：某个价格区间可以写“这一段不做”（旧系统没填倍率就是不定价，现在的代码会按 300% 算）；最大在线数可以填 0（不接新货）。店铺上两处已经写进 schema.sql：整店停售的开关 `sell_off`；沃尔玛给这家店的商品上限 `setup_limit`。这两样不放在规则里，因为规则是几家店共用的，改一次会停掉好几家。代理的类型、地址、端口都不许空，所以不可能存进“只填一半”的代理。

> 为什么状态分三列：你没停它、凭证坏了、平台把它停了，是三件事。旧系统混在一个字段里，凭证坏了看起来像店没启用。

## 三、亚马逊商品和采集

**`shared.products`** 一个亚马逊商品一行，窄：站点、ASIN、标题、品牌、类目、主图。“来源、站点、ASIN”合起来唯一，以后加别的站点不用改结构。

**`shared.product_details`** 同一个商品的大块资料：全部图片、卖点、描述、规格。只有详情页和审核读，单独放，不拖慢列表。

**`shared.product_offers`** 一个商品送到一个邮编，现在什么样，一行：价格、运费、到手成本、库存、几天送到、发货方式、卖家、几点采到的。每次采集原地换掉。

- 到手成本由数据库算，价格和运费有一样没采到，它就是空，不会当成免运费。
- 默认邮编的大家共用。审单按买家邮编采的填上团队号，别的团队看不到，因为“谁在往哪个邮编寄什么”是那个团队的事。
- 晚到的旧结果盖不掉新的。
- “亚马逊上没有了”单独记从几点起。被拦、没采到都不算“又有了”。

**`shared.offer_obs`** 采了一次，看到什么，一行。成功和失败都留，按月分开。走势图、断货多久、争议查证都读它。所有团队都能读，所以不写是谁要采的。

> 原来的方案是“变了才加一行”。算过以后改成每次都加：一行 144 字节，每天 10 万次一年约 5GB；换来的是“采了没变”和“没采到”分得开。旧系统断货满几天就删，靠的就是这个区别。

**`shared.product_search`** 标题搜索专用：一个商品的词，和哪些团队有它。网页不能直接读，见 [11-queries.md](./11-queries.md)。

**`app.collect_batches`** 一批采集，归团队。谁先谁后看 `lane`：审单永远最先；其余的，人点的占七成，每天例行的占三成，见 [07-collect.md](./07-collect.md)。收尾看计数够不够总数。

**`app.collect_queue`** 还没采完的，一个“这一批的这个商品加邮编”一行。采完就删，所以一直很小，领活一直快。

**`app.collect_log`** 采完的，结果和没采到的原因。按批次号查的就是它。每天例行的只写没采到的，不然太大。

**`app.collect_searches`** 关键词、卖家：一行一个要搜的，搜到的 ASIN 再排进 `collect_queue`。**`app.collect_found`** 搜到的每一个：第几页第几个，是不是广告。

**`app.collect_shots`** 一批里一个商品的截图。审单要看的就是它。

**`shared.product_signals`** 评分、评论数、排名，常变，单独一张。每天的排名另外跟着 `offer_obs` 留着：判断过季要看几周的排名，过后补不回来。

## 四、商品库列表

**`app.team_products`** 一个团队的一个商品一行。成员只看得到自己团队有的。

| 哪些列 | 从哪来 | 什么时候改 |
|---|---|---|
| 加进来的时间 | 商品第一次进这个团队的排队，或随登记簿同步进来，由网页或后台加行。采集接口碰不到这张表 | 以后不变，默认按它排 |
| 品牌、类目、到手成本、比上次涨多少、货源库存、几天送到 | 共用的商品资料，默认邮编 | 一变数据库就记一笔，后台几秒内抄过来 |
| 审核状态、一句原因 | 商品审核 | 审完时 |
| 几家店在卖、30 天卖几件 | `listings`、`order_lines` | 每次拉完一家店的商品或订单，由那个任务只重算涉及的商品 |

跟卖的填 GTIN，自建的填自己的货号，也在这张表里，占 `own_key` 那一列。

**`app.list_counts`** 每个标签页有几个，数好存着。后台每 30 秒重数有变化的团队。

标题、品牌、制造商、类目、卖点、描述有一样变了，数据库也记一笔。后台抄价格时顺手和上次审的比，不一样就排进重审。采集接口不用管，它也碰不到团队的表。

## 五、在线商品，也是 SKU 登记簿

**`app.listings`** 一家店的一个 SKU 一行，永不删。旧系统把待上架、在线商品、货源登记分在三张表，因为它们原来是三张飞书表；查一个商品要对三处，对不上时不知道信哪个。

| 哪些列 | 说明 |
|---|---|
| 货源：`product_id` 或 `own_key`、`source_by` | 这个 SKU 是哪个商品，凭什么知道的。不按 SKU 长得像不像 ASIN 去猜 |
| 码：`minted`、`replaces_id`、`dead_at`、`dead_reason` | 是不是系统发的 12 位码；换过码；作废了没有、为什么。作废的码不能复活，也不许别的店再用 |
| 我们的决定：`want` | 只看、要卖、要停。缺省是**只看**：知道货源不等于可以动它的价格 |
| 人锁住的：`locked_at`、`locked_by` | 锁住以后，自动维护不碰它的价和库存。和上一行分开：锁住的照样在卖，断货、违规该删的照删 |
| 平台说的：`seen_state`、`item_id`、价格、库存、从什么时候起见不到 | 没变就不写 |
| 平台的原话：`published`、`lifecycle`、`reasons`，和归好类的 `problem_codes` | 原因原文全部留着。删不删要看全部原因，只看第一条会删错 |
| 刚交上去的：`set_price_cents`、`set_stock` | 平台收下了、还没拉回来的那段时间，预览和自动维护先看它，不然会重复交 |

同一家店、同一个货源，同时只能有一个活着的码，由数据库拦。

**`app.listing_nodes`** 一家店有几个仓时，每个仓各有多少。**`app.listing_changes`** 平台说的状态变一次加一行。**`app.variant_groups`** 同款组号，一家店里一族商品一个号，发出去就不能变。**`app.upcs`** 一个 UPC 一行，全系统唯一，先进先用，用过的不删，作废的写原因。领给了哪家店的哪个商品也记着，自建和跟卖的记自己的货号：同店同商品再上，必须用回原来的号，换新号沃尔玛必拒。

## 六、订单

**`app.orders`** 一张采购单（PO）一行。列表要的几样都存在这一行：走到哪一步、待审分到哪一类、合计金额。它们只由 `app.recalc_orders` 一处算，订单行一变，同一个事务里跟着算。机审只审最近 3 天的单；更早、一行都没审过的不进待审页，不然启用一家店拉回 180 天，几百张老单会一直挂在“等资料”。

> 已经写好的代码是打开页面时现算的，100 万单时要 0.8 秒；这样改以后是几毫秒。

**`app.order_lines`** 一个订单行一行，用沃尔玛给的行号当身份。机审说的（`verdict`）和人定的（`decision`）是两列，机审重跑动不到人定的。

> 旧系统用“PO 加 SKU”当身份，因为绩效报表只给 SKU 不给行号。代价是 SKU 改过名的订单会变成两行，销量算两次。新系统里 SKU 只是一列，绩效报表来的时候按“PO 加 SKU”去找这一行。

**`app.order_audits`** 每次机审一行：结论、依据、哪一版规则、哪一次采集。**`app.order_decisions`** 人做的决定，一次一行。**`app.order_rules`** 审核设置，整份存，一个团队一份，改一次加一版：采购方、黑名单邮编、几个数。都照已经写好的。

## 七、批量操作

**`app.runs`** 你点的一次，或系统发起的一次：进度、状态、谁点的。点下去那一刻生成编号，断网重发用同一个，只做一次。

**`app.run_items`** 这一次里的一个商品：预览时是什么、要改成什么、做成了没有、为什么没成。点确认时就存好，后台照着一段一段做，断了从没做的接着做。

## 八、往平台提交的账本

这一块出错会直接伤到店，所以规矩写在数据库里，不靠程序自觉。细节见 [09-batches.md](./09-batches.md)。

**`shared.submit_gate`** 总闸，一行。恢复过备份就把代次加一，所有店自动变成“没放行”，核对完一家放一家。

**`app.submit_switches`** 一家店的一个动作一行，默认关。没写明旧系统已经停了同一个动作，打不开；删除和停用没填每天上限，打不开。

**`app.submissions`** 交给平台的一批。先存“准备提交”，再调接口。状态只能按画好的路走；可能到过平台的，永远不能改成“没发”。

**`app.submission_items`** 一批里的一个商品。平台怎么说的（`receipt`）和店里实际变没变（`effect`）分两列：平台说成功，不等于真生效。谁让交的、哪张单，也记在这里。**`app.submission_errors`** 平台的报错，一条一行。

**`app.submission_events`** 流水，只有数据库自己能写。

**`app.pending_changes`** 待交清单。一个商品、一种动作，最多一条等着、一条在路上，所以不会两批同时改同一个。

**`app.removals`** 待删清单：该删谁、该停用谁，为什么，谁提的。几个来源说的是同一个商品就合成一条。`pending_changes` 落定就删行，说不清当初为什么删，所以单独一张，一直留着。标了“要人看”的占着位子，人没说话之前，自动的不会再删它一遍。

**`app.destroy_days`** 每店每天发出去多少个删除和停用，超过上限发不出去。

**`shared.platform_calls`、`shared.platform_holds`** 沃尔玛的次数，网页和后台合起来数，关掉重开也记得。网页只在“测试连接”“换凭证”时连沃尔玛，用 `shared.take_link_call()` 领名额，只领得到这两种、只能是自己团队的店。

## 九、每一步还要加的表

schema.sql 里已经有的，是最容易错、改起来最贵的：隔离、列表、采集、登记簿、订单、提交。下面这些到那一步再建，都用同一个模板：团队的表调 `app.team_table()`，共用的放 `shared`，金额存分，没采到存空。每张表有哪些列、谁写、留多久，在 `old/` 那几份的第 4 节。**名字以这里为准。**

| 步 | 表 | 一行是什么 |
|---|---|---|
| 3 | `app.collect_plans` | 一条定时采集 |
| 3 | `shared.collect_settings` | 一项采集设置，带版本号。换之前多一行 `old_export_cursor`：旧采集器的导出读到哪了，采集接口的账号能改这一行 |
| 3 | `shared.move_checks` | 搬一张旧表的核对结果 |
| 3 | `shared.collector_keys`、`shared.collectors` | 一个采集机口令；一个采集进程，几点来过 |
| 3 | `shared.collect_minutes` | 一分钟采了多少、多少被拦，报警用 |
| 4 | `app.purchases` | 为一个订单行买的一笔。一个订单行可以有几笔 |
| 4 | `app.shop_events` | 一家店发生的一件事：状态变了、规则改了、黑名单邮编命中、疑似被投诉 |
| 4 | `app.loose_rows` | 一条接不上的：没有行号的订单行，找不到订单的售后、绩效或账单。订单来了自动接上 |
| 5 | `app.shop_syncs` | 一家店的一件定时的事，几点成的、几点该跑。已经写好的 `order_marks` 这时并进来，之前照用 |
| 5 | `app.shop_daily` | 一家店一天：绩效、余额、单量、在线数 |
| 5 | `app.notify_targets`、`app.notices` | 一个团队的提醒发到哪；一条要发的提醒，发没发出去 |
| 5 | `shared.system_notify_targets`、`shared.system_notices` | 同上，给不属于任何团队的：备份失败、磁盘满、后台停了、采集机掉线。团队的表里放不进“没有团队”的行，所以单独两张 |
| 5 | `app.report_requests`、`app.item_report_rows` | 向沃尔玛要过的一份报表；最近一份在线商品报表的一行 |
| 5 | `shared.backups` | 一次备份，或一次恢复检查 |
| 5 | `app.compare_days`、`app.compare_diffs` | 新旧对照一天里的一项；不一样的一条，为什么 |
| 5 | `app.old_shops` | 旧系统的一个店名对应哪家店 |
| 6 | `app.review_queue` | 一个团队的一个商品在等审 |
| 6 | `shared.product_reviews`、`app.product_audits` | 一份资料按一版规则审出来的共用结论；一个团队的一个商品审了一次 |
| 6 | `app.audit_decisions` | 人对一个商品做的决定，和机器的分开 |
| 6 | `shared.product_types` | 一个商品算沃尔玛哪一类，谁说的 |
| 6 | `shared.blocklist`、`app.blocklist`、`shared.block_candidates` | 大家都要守的一条黑名单；一个团队自己的；等人过目的品牌 |
| 6 | `shared.rule_releases`、`shared.rule_sources` | 第几版规则；一样规则数据最近谁更新的 |
| 6 | `shared.policies`、`shared.walmart_types`、`shared.walmart_type_changes`、`shared.walmart_specs` | 沃尔玛的一篇政策；一个类目的准入；准入改了一次；官方规范里的一个类目 |
| 6 | `shared.category_map`、`shared.category_aliases`、`shared.category_suggestions` | 亚马逊类目对沃尔玛类目；改过名的路径；一条建议 |
| 6 | `shared.amazon_categories`、`shared.amazon_category_paths` | 一个亚马逊类目；它的一条路径，一个类目可以有几条 |
| 6 | `shared.ai_cache`、`shared.ai_usage`、`shared.ai_settings` | 同一段话问过一次；一天花了多少；价格和上限。上架填字段也用这一套 |
| 6 | `shared.audit_exams`、`shared.audit_exam_results` | 考卷的一道题；一次考试的一道题 |
| 6 | `shared.notice_marks` | “这件事报过了”的记号，防止同一件事天天提醒 |
| 8 | `app.list_tasks` | 一家店要上的一件货。商品库的“待上架”就是它 |
| 8 | `app.claims` | 一个品牌或一个商品归哪家店 |
| 8 | `app.alloc_plans`、`app.alloc_shops`、`app.alloc_lines` | 一次分配；里面的一家店；里面的一件货分给谁、没分到为什么 |
| 8 | `app.sku_moves` | 换了一次 SKU，走到哪 |
| 8 | `app.weekly_reviews`、`app.weekly_shops`、`app.weekly_yields`、`app.weekly_items` | 每周复盘：一次、一家店、一个方向、一个商品。最后这张按月分开，留 7 个月，记得加进两个分区函数 |
| 8 | `app.listing_traffic`、`shared.rank_weekly`、`shared.season_terms`、`shared.season_dates` | 浏览量；每周排名；季节 |
| 8 | `app.selection_weeks`、`app.selection_rounds`、`app.selection_layers`、`app.selection_items` | 每周选品：一周、一轮、一层查询、一个候选 |
| 8 | `shared.fit_checks`、`shared.category_rules` | 一件货适不适合这个做法；类目标准 |
| 9 | `app.returns`、`app.return_lines` | 一张退货单；里面的一行 |
| 9 | `app.perf_pulls`、`app.perf_cases` | 一家店一项拉了一次；一条绩效问题，首次和最近哪天见到 |
| 9 | `app.statements`、`app.settlement_lines` | 一家店一个账期；一个订单行在这一期里的合计 |
| 9 | `app.ship_node_requests` | 一次建仓 |
| 9 | `app.old_events`、`app.old_feeds`、`app.old_problems` | 旧系统的历史，只读，只为查得到 |
| 12 | `app.ebay_apps`、`app.ebay_listings`、`shared.ebay_*` | eBay 应用；刊登；类目 |

SKU 锁死要等 24 小时才能换码，用 `app.removals` 的 `wait_until` 记，不另建表：停用成功以后这一行一直留在“在路上”，到点才了结。旧系统里等着核对的删除、等着这 24 小时的停用，搬过来时要先补记那一笔提交，数据库不收没有提交的“在路上”。

已经有的表，到那一步还要加几列：

| 步 | 表 | 加什么 |
|---|---|---|
| 4 | `app.orders` | 采购走到哪、下单时间存不存疑（最晚发货时间不用加，就是已有的 `ship_by`，第 3 步随照旧的列补上） |
| 4 | `app.order_lines` | 机审原因的代码、行号是不是我们补的、采购实付 |
| 5 | `app.shops` | 卖家编号 |
| 5 | `app.ship_nodes` | 沃尔玛最近一次认这个仓是几点 |
| 9 | `app.order_lines`、`app.orders` | 账单净额、结清没有、利润 |

谁能写，也有几条不能照模板来：

- `app.product_audits`、`shared.product_reviews` 只有审核后台能加行，`shared.ai_cache` 审核后台和上架用的后台都能加行（上架填字段也用它）。网页只能看结论。不然网页账号自己就能写一条“审过了”。`shared.ai_cache` 连看都不给网页看：团队自己拉黑的词会出现在问话里。
- 公共黑名单上“命中几个、几个在卖”按团队分开算。把全部团队合起来的数放在大家都能读的行上，等于告诉别人你有几个在卖。
- 每天停用、删除的上限只存一处，`app.submit_switches.daily_cap`。规则页上现在的 `off_max` 改成读写它，不存两份。
- 建仓不走提交账本，那本账只记商品。它只看总闸，记在 `app.ship_node_requests`。
- eBay 的次数按开发者应用算，不按店算，第 12 步 `take_call` 要多一种数法。

## 历史留多久

2026-12-29 定的：

| 留多久 | 数据 |
|---|---|
| 2 年 | 订单、采购、退款、账单、操作记录 |
| 2 年 | 店铺设置的旧版本，SKU 和货源的对应关系 |
| 2 年 | 商品内容，改价和改库存的明细 |
| 1 年 | 平台返回的原始数据、采集记录 |
| 6 个月 | 运行日志 |

从“不再用了”那天开始算，正在用的永远不删：

- 订单从下单那天算。还有退款或账没对完的，等结了再算。
- 店铺设置，从被新设置换掉那天算。解绑的店从解绑那天算。
- 平台原始数据满一年清空，整理好的列留着。

有两样想改，等所有者点头，见 [README.md](./README.md)，没点头之前清理程序先不碰它们。一样是订单、售后、账单、采购不清，只在送达 180 天后清掉买家姓名、电话、街道和邮箱。另一样是 **SKU 登记簿（`listings`）、同款组号、用过的 UPC 永远不删。** 原来写的都是 2 年。删了以后，同一个码或 UPC 可能再发一次，沃尔玛会把两个商品当成一个；这几张表加起来也就一两百万行，留着不碍事。

按月分开的五张表，到期整月拿掉，程序想提前拿会被数据库拦住。别的表每天清一次，后台没有直接删的权限：给那张表写一个受控的函数，只删得掉够旧的，和按月拿掉是同一个做法。切换之前什么都不删。

## 已经写好的三个迁移要改什么

`0001` 到 `0003` 还没有合并，也没有装过真数据，直接改它们，比再叠一层改表的文件干净。改完以后，**以前建过的库都要丢掉重建**，因为版本表里已经记着 0003，不会再跑一遍，也不会有新账号：演示库用 `./dev demo --reset`；开发库先删 `eqe_dev` 和它的账号，再删 `~/EasyQuickData/.env`，再跑 `./dev setup`。只有里面全是虚构数据才能这样做。第 3 步动手前改完：

| 现在 | 改成 |
|---|---|
| 一个程序账号 `<库名>_app` | 网页、后台、采集三个账号，见 [02-tech.md](./02-tech.md) |
| `jobs` 的表和函数只给 `eqe_app` | 重新授权：网页能排任务，后台全部。采集接口看不到任务表，只能调一个函数 `shared.collect_next(批次)`，任务名写死在函数里。漏了这一条，会排任务的按钮都会报没有权限 |
| 每张团队表“读”“写”两条规则，读那条带“或者看全部”，强制 | 换成 `app.team_table()` 那个模板 |
| `users`、`sessions` 靠 `app.signing_in()` 放行 | 这两张不套模板。`sessions` 的规则照旧，授权从 `eqe_app` 换成 `eqe_g_team`。`users` 的读规则里用着下一行要删的 `app.reads_all_teams()`，拆成两条：本团队的或正在登录的，给 `eqe_g_team`；看全部的，给 `eqe_g_all`。`app.signing_in()` 留着，单独授权给 `eqe_g_team`。登录时还不知道是哪个团队，套了模板谁也登不进来。逐张检查隔离的测试里把它们单列 |
| 看全部靠 `app.all_teams` 这个开关 | `core/db.py` 的 `tx()` 改成事务第一句 `set local role eqe_g_all`，`app.reads_all_teams()` 删掉 |
| `products` 用 ASIN 当主键 | 自己的编号，站点加 ASIN 唯一 |
| `product_offers` 用 ASIN 加邮编当主键，金额是小数 | 自己的编号，金额存分，加 `for_team`、`guessed`、`tried_at` 这几列 |
| `collect_items` 一张表 | 分成 `collect_queue` 和 `collect_log` |
| 订单的状态和金额打开时现算 | 存在 `orders` 上，`recalc_orders` 一处算 |
| `listings.source_kind`、`source_asin` | `product_id`、`own_key`、`source_by`，加上码的那几列 |
| `listings.source_kind` 的 `unknown`、`follow` | 空、`match`。店铺页“不知道货源几个”改成数 `source_kind is null`，不改会永远是 0，不报错 |
| `listings.last_seen_at` 每轮都写 | 去掉。一轮拉完，拿这一轮见到的 SKU 去比，没见到的写 `missing_since` |
| `listings.price`、`product_type`、`node_stock`、`stock_seen_at` | `price_cents`、`walmart_type`、`listing_nodes` 表、店铺上的 `stock_checked_from` |
| 订单行 `status` 存沃尔玛原文，可以空 | 小写：new、created、acknowledged、shipped、delivered、refund、cancelled。平台这次没给状态的，保留原来的，不许写 new 盖掉 |
| `line_no` 可以是空字 | 不许空。没行号的先挑出来，放进 `app.loose_rows` 并提醒，不让它拖垮整页 |
| `order_lines.source_asin`、`machine_verdict`、`amount`、`shipping`、`refund` | `product_id`、`verdict`、`goods_cents`、`ship_cents`、`refund_cents`。`shop_id`、`audit_id`、`decision_id`、`price_after` 照旧 |
| `runs` 没有逐个商品的清单 | 加 `run_items` |
| `runs.started_by`、`reason` | `by_whom`、`why`。`stats`、`reason_code`、`started_at`、`finished_at` 照旧。`click_id` 由后台拿“请求号、店铺、种类”三样合起来算出一个 uuid；没有请求号的（系统排的，和现在“现在拉一次”“重新启用”两个按钮）自己生成。只用请求号不行：启用一家店，一次点击要排拉订单、拉在线商品两张单，第二张会撞唯一约束，店铺启用不了 |
| 店铺“启用必须有仓库” | 只管沃尔玛的店。eBay 没有仓库 |
| 订单审核的结论写 `pass`、`reject`，人的决定也写这两个词 | 人的决定改成 `approved`、`rejected`、`undo`，两样不会看混 |
| `partner_id` | `external_id` |

订单上的收货信息、时间，订单行上的物流、取消原因这些列照旧。schema.sql 现在只写了要紧的列，第 3 步先把照旧的补进去，再改迁移。**照旧的索引一起补**：`runs` 的（团队、店、种类、编号倒序）已经写进 schema.sql，店铺页每次都用；还差照旧那 13 张表各自的索引。另外给订单行新加一个（团队、物流单号）的索引，搜单号要用。两边一起漏的，互相比还是差 0 条，比不出来。

上表没提的旧列这样定：`listings` 的 `shelf` 放进 `extra`，`currency` 不存（见 [old/upkeep.md](./old/upkeep.md) 2.2 节），`updated_at` 不要；`product_offers` 的 `availability` 改名 `stock_state`，`seller`（卖家名）没有了，只剩 `seller_id`，订单详情里“卖家”那一格跟着改成编号；`products.updated_at` 换成 `content_changed_at`。

改表以后会坏、要跟着改的：

- 账号拆三个：`server/core/` 的 `settings.py`、`queue.py`、`db.py`，`server/cli.py`，`migrations/helpers.py`，`tests/conftest.py`、`tests/demo.py`、`tests/fakes/collector.py`，还有 `CLAUDE.md` 里写着 `eqe_app` 的那一句。`drop_database` 要连新账号和旧的 `<库名>_app` 一起删，不然演示库重建第二次就报账号已存在。
- 操作单：`server/core/runs.py`。
- 店铺：`server/modules/shops/` 的 `operations.py`、`service.py`、`link.py`，`server/api/shops.py`。
- 在线商品：`server/modules/listings/` 的 `operations.py`、`service.py`，`server/platforms/walmart/items.py`（字段名就是列名）。
- 采集：`server/modules/collect/` 的 `operations.py`、`service.py`。
- 订单：`server/modules/orders/` 的 `operations.py`、`decisions.py`、`review.py`、`service.py`、`judge.py`（`Offer` 的字段名就是列名），`server/platforms/walmart/orders.py`（状态原文、空行号、字段名就是列名），`server/api/orders.py`。
- 网页：`web/src/api/orders.ts`，`web/src/views/orders/` 的 `data.ts`、`list/index.vue`、`review/index.vue`、`modules/order-drawer.vue`（现在发的是 `pass`、`reject`，比的是 `Cancelled`）。
- 规则测试：`tests/schema/rules.py` 里插店铺、订单行的地方，补回不许空的列以后要跟着填。

订单行 `status` 不许空以后，不能再用“插空，撞上了用 `coalesce` 留旧值”的写法，数据库先查空，会直接报错。没给状态的：新行写 new，老行更新时不带这一列。
