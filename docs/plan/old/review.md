# 旧系统盘点：商品审核和规则数据

> 库表已经按 15 篇拆成 14 块，这里去处一栏写的都是新名字，准确样子看 [../schema/](../schema/)。旧系统也有叫 `catalog.` 的表：带出处行号、或者写在“旧”那一栏的是旧库的。页面叫什么、点几下，以 [../16-pages.md](../16-pages.md) 为准，这里留着旧叫法只为对得上旧代码。

这一份写三件事：旧系统怎么审商品、怎么拉黑、怎么管沃尔玛政策和类目这些规则数据；每一样去新系统的哪里；每条业务规则在旧代码的哪一行。范围是商品库里和审核有关的部分、商品审核、黑名单、禁售政策、类目对照、沃尔玛官方规范、亚马逊类目树。

做第 6 步时照着搬。第 7 步接待删清单、第 8 步接上架前的闸、第 10 步和第 11 步搬数据时，再翻一次对应的几节。“第几步”都是 [README.md](../README.md) 里的步号；本篇自己内部的先后叫“小步”，在第 6 节。

出处写法：没写仓库名的都是旧仓库 WalmartAPI-Contral 里的相对路径（main 52ac3d3），后面是行号。`P165:` 开头的是旧仓库 PR #165 那份代码。采集仓库写全名 `amazon-scraper-v4:`。标“新定”的是这份方案里新加的做法，旧系统没有。表的准确样子看 [schema/](../schema/)，里面还没有的，名字看 [03-database.md](../03-database.md) 第十节。

页面的旧叫法对新名字：“规则数据”页、对照页，是规则页的“公共规则”一栏；黑名单页，是规则页的“黑名单”一栏；“待过目的品牌”，进待办“品牌等过目”；“等你决定”，现在写“要你定”。程序全在 `server/modules/review/` 里，下面写的 `audit`、`blocklist`、`rulebook` 是它里面的三个小文件夹。

**审核规则照 PR #165 那版写**（规则版本 `c.2026-12-24.1`，P165:registry/resources.py:1049-1100）。它还没合并，也还没用生产模型验过（P165:docs/audit_step3_spec.md §8.15、§8.16）。所以新系统要能同时装下 main 那版（`c.2026-09-03.6`）和 PR #165 那版，第 6 节小步 3 用同一套考卷把两版都跑一遍。换之前它一直没合，对照和换过去以后都用旧系统正在用的那一版，它先装着不启用。

---

## 1. 做完能做什么

1. 商品库里每个商品都有一个审核状态：等审核、等你决定、可以上架、不能上架。不能上架的写明停在哪一关、哪一类原因、原文哪一句。点开“审核依据”，一关一行，看得到按第几版规则、当时读到的标题和卖点是什么。
2. 黑名单一页管四种：品牌、ASIN、卖家、亚马逊类目。加之前先看会影响几个在卖的。沃尔玛因为侵权、禁售删掉的，商品自动进来，写着原话；品牌先进“待过目”，人点了才拦。TRO 品牌（品牌方已经向美国法院申请了临时禁令的，卖了会被冻结店铺和货款）有自己的来源标记，撞上了当天提醒。
3. 新增“规则数据”一页，只有超级用户能改：沃尔玛政策 44 篇、沃尔玛类目准入表、亚马逊到沃尔玛的类目对照、亚马逊类目树、沃尔玛官方规范。每一样写着第几版、谁哪天更新的、多久没更新了。过期没更新会提醒。
4. 审核用的 AI 花了多少钱，按天、按用途看得到。到了上限就停下等人，不会一夜烧光。
5. 关掉旧系统以后，不开飞书也能把上面这些规则更新下去。

---

## 2. 旧系统的每一样去哪

“切换前必须”分三档：**必须**是没有它不能切换；**以后**是切换后再做，不影响每天跑；**不要**是一次性的，或者只为飞书存在。

### 2.1 审核的工作流

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| product_audit（跑法一：从上架表） | 每天 18:10 领“审核结果”为空或待定的行，没数据的先补采（最多等 60 分钟），审完写回六列 | 后台任务 `review_products`。不再有表可领，商品进了 `review.review_queue` 就会审。上架那一块要上谁，就把谁提到队伍前面 | 必须 | registry/schedule.py:223-238；workflows/product_audit.py:851-1040、1043-1521 |
| product_audit（跑法二：在架重过） | 每天 13:00 那一串的第 4 步，只跑黑名单和字面硬规则，扫全部在架且没判拒的商品。判拒的同一轮就删 | 后台任务 `recheck_on_sale`，在每家店每天维护那一轮里，接在重采之后、`maintain.compute` 之前。判拒的由同一轮的 `problems.scan` 写进 `submit.removals`，当天就删。整串次序见 [upkeep.md](./upkeep.md) | 必须 | registry/schedule.py:175-207；workflows/product_audit.py:481-516 |
| product_audit（跑法三：按批） | 手动：按版本落后重审（mode=stale，缺省只取近 90 天卖出过的，`active_days` 改天数，0 是不限）、按命中的规则重审（rerule）、按类目准入改动重审（repts=1）、点名 ASIN 强审（asins、force_rerun）、待定重审（mode=pending）、没过的重审（mode=nonpass）、采用历史结论（mode=backfill，`adopt_only` 是只采用、不新审）、通过的重过一遍（mode=pass）、只跑到第几关（stages、l3、l4）、数量（limit、workers）、点名的先重采再审（refresh）、上架表里已有结论的也重审（force）、补采最多等几分钟（gap_wait，缺省 60） | 商品库勾选后点“重新审核”，或者在“规则数据”页发布新版规则时选“要重审哪些”，“近多少天卖出过的”是其中一项，缺省 90 天。点“重新审核”时可以选“先重采再审”。都走 `work.runs`，先预览几个、预计花多少钱 | 必须（mode=backfill 和 adopt_only 不要，搬数据时做一次） | workflows/product_audit.py:234-237、259-381、452-471、1698-1701、1714-1724、1925-1949 |
| audit_why | 只读，给一个 ASIN 或一个沃尔玛类目，摊开整条判定链 | 商品详情“审核依据”，和“规则数据”里沃尔玛类目的详情 | 必须 | workflows/audit_why.py 文件头；docs/audit_pipeline.md:682 |
| audit_replay | 拿沃尔玛已经裁决的商品回头考审核，有该拦的，也有该放的，同一个标签重放同一批；PR #165 加了一份固定考卷 | “规则数据”页的“考一考”：选考卷、选规则版本、看拦住几成、误伤几成 | 必须（换提示词前靠它把关） | workflows/audit_replay.py；P165:workflows/audit_replay.py；P165:refdata/audit/labeled_2026q4.tsv |
| audit_calibrate | 新旧审核双跑对比，已经完成使命 | 不搬程序。它的比法用在本篇第 7 节 | 不要 | workflows/audit_calibrate.py 文件头 |
| audit_import | 更老的审核库搬进中心库，一次性 | 不搬。它搬过来的数据已经在旧库里，第 8 节一起导 | 不要 | workflows/audit_import.py 文件头 |
| audit_history_fold | 全部历史审核折成“结论变过几次”，一次性 | 不搬程序。折好的事件随商品事件一起导（由搬迁那一块做，见 [move.md](./move.md)） | 不要 | workflows/audit_history_fold.py 文件头 |
| audit_reason_backfill | 把“理由未留存”刷成当年真实命中，一次性 | 不搬 | 不要 | workflows/audit_reason_backfill.py 文件头 |

### 2.2 黑名单的工作流

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| risk_sync | 每天 15:00 把飞书四张表（沃尔玛类目、品牌、卖家、亚马逊类目）抄进库，带“突然少一大截就停手”的保护，类目准入改了就记一笔 | 黑名单页和“规则数据”页直接改，不再抄。这道保护和改动记录搬到“批量导入”和 `review.walmart_type_changes` | 必须 | workflows/risk_sync.py:85-231；services/risk_gate.py:55、134-136 |
| blacklist_push | 每天 15:00 把库里的 ASIN 黑名单、报错品牌抄回飞书 | 不要。页面直接看库。页面上留“导出表格” | 不要 | workflows/blacklist_push.py 文件头 |
| blacklist_route | 一次性：删掉当年拉黑理由站不住的 ASIN（已删完） | 不搬。以后靠黑名单页按原因筛、批量移出 | 不要 | workflows/blacklist_route.py；workflows/error_reclass_report.py 文件头 |
| asin_blacklist_import | 一次性：导入更老系统的 ASIN 黑名单（现存的有一批没有事件记录，要保留） | 不搬程序。黑名单页有“贴一列进来” | 不要 | docs/db_schema.md:1062、1100 |
| category_blacklist_import | 应急灌入类目黑名单种子 | 不搬程序。同上，“贴一列进来” | 不要 | workflows/category_blacklist_import.py 文件头 |
| brand_scrape | 手动：侵权、品牌类被删的商品里缺品牌的，推去补采（单批 1,000，等 30 分钟，推过一次不再推），采到后品牌入账 | 后台任务 `fill_missing_brand`：缺品牌的自动送采集，采到了进“待过目的品牌” | 必须 | workflows/brand_scrape.py:1-53 |
| feed_reject_backfill（PR #165） | 一次性：把历史上架回执里的明确拒绝补进事件和黑名单 | 不搬程序。在旧系统跑过就随旧库导过来；没跑过，导入时用新系统的归类函数补一遍（提交记录由 [upkeep.md](./upkeep.md) 那一块给，入选规则按 3.7） | 必须（做一次） | P165:workflows/feed_reject_backfill.py 文件头 |
| error_reclass | 手动：历史报错和黑名单按新码重新归类 | 不搬。旧库里已经是新码 | 不要 | workflows/error_reclass.py 文件头；workflows/error_reclass_report.py 文件头 |
| error_reclass_report | 只读：看报错归类的分布和认不出的措辞 | 规则页“公共规则”一栏的“看不懂的下架理由”：原文、几件、第一次见到是哪天，新出现一种进一次待办。归每天维护那一块，第 7 步做，见 [upkeep.md](./upkeep.md)。对照报告本身不要 | 必须（见 3.7 第 6 条） | workflows/error_reclass_report.py 文件头 |

### 2.3 禁售政策

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| policy_sync | 手动：44 份英文转录件入库，只写机器列，对不上的只报不删 | “规则数据 / 沃尔玛政策”的“导入新版”：上传文件，先看每篇改了什么，确认后发布 | 必须 | workflows/policy_sync.py；docs/policy_sync.md §二、§八 |
| .claude/skills/policy-refresh | 智能体技能：总览页核对、逐页转录、另派校验、所有者审、翻译、入库 | 技能搬进新仓库，最后一步改成“上传到规则数据页”。转录件不进新仓库（见 3.8 第 9 条） | 必须 | .claude/skills/policy-refresh/SKILL.md |

### 2.4 类目对照

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| catmap_mine | 不用 AI，数“沃尔玛真认过的类目”票数，够票就升成高 | 后台任务 `mine_category_map`，每天 03:00 | 必须 | workflows/catmap_mine.py:44-76、175-267 |
| catmap_suggest | 用 AI 给没对照的亚马逊类目出建议，缺省 50 条 | 对照页“让 AI 出建议”按钮，一次最多 50 条，结果进 `review.category_suggestions` | 以后 | workflows/catmap_suggest.py 文件头 |
| catmap_promote | 把建议收进对照表，缺省写“中”，写“高”要点名 | 对照页的“采用”，缺省采用为“中”，“高”要逐条点 | 必须（人定归类要用） | workflows/catmap_promote.py 文件头 |
| catmap_fix | 人圈定一个亚马逊类目，把错的降成低，写入对的 | 对照页的“改成”，旧行留着、标低 | 必须 | workflows/catmap_fix.py 文件头 |
| catmap_gap | 只读：四类缺口清单，按商品数排序 | 对照页的“还没对上的”筛选，每晚算好 | 以后 | workflows/catmap_gap.py 文件头 |
| catmap_prune | 删掉指向“官方规范里不存在的类目”的行 | 导入新版官方规范时自动列出，点一下停用。只停用不删 | 必须 | workflows/catmap_prune.py 文件头 |
| catmap_align | 亚马逊中间层改名造成的路径漂移，折到标准路径 | 后台任务随对照表重算，写 `review.category_aliases` | 必须（数据搬；重算以后） | workflows/catmap_align.py:140-177；services/catpath.py |
| catmap_export | 整张抄到飞书给人看 | 不要。页面直接看 | 不要 | workflows/catmap_export.py 文件头 |
| catmap_import | 从飞书补回库，一次性补救 | 不要。页面有“批量导入” | 不要 | workflows/catmap_import.py 文件头 |

catmap_mine 的手动参数：`min_support`（几票算够，缺省 5）、`min_dominance`（首选要占几成，缺省 0.8）、`min_write_dominance`（低档至少占几成才写，缺省 0，全写）写成规则数据里的三个数，超级用户能改。`promote` 不要：每天挖完就按档位写进对照表，升档自动做，降档人来做。`key=path`（没有类目号的老行按路径挖）不要，以后每次采集都带类目号（workflows/catmap_mine.py:3-15、272-280）。旧系统没给它排定时，人想起来才跑（registry/schedule.py:24-28）。

### 2.5 沃尔玛官方规范和类目准入

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| spec_split | 450MB 的官方规范单文件按类目拆开，不整份读进内存；新旧两版对比新增必填 | 后台任务 `import_walmart_spec`：上传文件，拆成一类目一行进 `review.walmart_specs`，新旧并排，点“启用”才换 | 必须（上架靠它） | workflows/spec_split.py 文件头；services/spec_split.py |
| pt_spec_sync | 读本地规范，算出每个类目的准入建议，导出飞书粘贴表 | 同一个任务的下一步：算出“建议改动”，在类目准入页逐条看、批量确认。人手填并锁定的不动 | 必须 | workflows/pt_spec_sync.py:401-406；services/pt_admission.py |
| pt_census | 只读：规范、准入表、模板、对照表四份对账 | 导入规范后自动出的对账结果：准入漏了、已经没有了、没人用 | 必须 | workflows/pt_census.py 文件头 |
| pt_backfill | 一次性：历史实证类目回填到商品 | 不搬程序。结果随旧库导 | 不要 | workflows/pt_backfill.py 文件头 |

### 2.6 亚马逊类目树

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| taxonomy_import | 导入类目树文件（三万多个节点），一个节点可以挂在几个上级下 | “规则数据 / 亚马逊类目树”的“导入新版”，先看和商品、对照表对得上几成 | 必须（类目黑名单的预览、类目筛选都用） | workflows/taxonomy_import.py 文件头、:372 |
| taxonomy_derive | 从商品自己的类目链反推树里没有的节点 | 后台任务 `derive_amazon_categories`，每周一次，只补不改 | 以后 | workflows/taxonomy_derive.py 文件头 |
| node_backfill | 从历史快照回填商品的类目号，只填空的 | 不搬。导数据时已经是填好的；以后每次采集都带类目号 | 不要 | workflows/node_backfill.py 文件头 |

### 2.7 相邻的（归属写明）

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| product_query | 两种查法，都出 csv。一种拿 ASIN、UPC、关键词去沃尔玛公开目录查；一种（mode=catalog）查一家店自己的目录，必须指定店 | 商品库搜索框旁“去沃尔玛查一下”，两种查法都有。只读 | 以后 | workflows/product_query.py:1-18、136-150 |
| catalog_health | 只读：标题、类目、类目号、图片各缺多少，审核结论分布，规范文件齐不齐 | “规则数据”页底部的体检卡，每晚算好 | 以后 | workflows/catalog_health.py 文件头 |
| scrape_missing | 库里有行但没有亚马逊数据的，分四类补采 | 归采集那一块，见 [collect.md](./collect.md)。这一块只提需求：审不了是因为缺数据的，进采集队列 | 必须（上架前补采那部分） | workflows/scrape_missing.py 文件头 |

### 2.8 飞书表

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| 黑名单品牌总表 | 人填：品牌、来源。TRO 品牌靠来源列以 tro 开头认 | `review.shared_blocklist` 种类 brand | 必须 | registry/resources.py:1538-1556 |
| 黑名单卖家店铺ID | 人填：卖家编号 | `review.shared_blocklist` 种类 seller | 必须 | registry/resources.py:811 |
| 黑名单亚马逊类目 | 人填：5 列，分子树、顶级名、路径三种 | `review.shared_blocklist` 种类 category | 必须 | registry/resources.py:823 |
| 沃尔玛类目表 | 人填：10 列，每个沃尔玛类目的准入状态、按卖家类型分的那一列、必需认证 | `review.walmart_types`，在“规则数据”页改 | 必须 | registry/resources.py:1524 |
| 黑名单ASIN | 程序写：库里 ASIN 黑名单的镜子 | 不要。黑名单页 | 不要 | registry/resources.py:583 |
| 黑名单品牌(后台报错集成) | 程序写：沃尔玛报错里拿到的品牌 | `review.block_candidates`，黑名单页的“待过目” | 必须 | registry/resources.py:595 |
| 类目映射明细 | 程序写：对照表的镜子，11 列 | 不要。对照页 | 不要 | registry/resources.py:835 |
| PT上传模板_汇总 | 人维护，程序只读：官方模板里有哪些类目 | 不要。`review.walmart_specs` 就是凭据 | 不要 | registry/resources.py:856 |
| 上架表(新) 的六列（标题、沃尔玛类目、审核结果、类别、具体内容、审核日期） | 审核写，上架读 | 上架表归上架那一块，见 [listing.md](./listing.md)。六列的内容由商品库列表和详情取代 | 必须 | services/listing_sheet.py:445-516 |
| 沃尔玛禁售政策 | 只设计过，没建，往回同步也取消了 | `review.policies` 的中文列 | 不要 | docs/policy_sync.md §8.2 |

黑名单邮编表归订单那一块，不在这里，见 [orders.md](./orders.md)。

### 2.9 外部接口

| 旧的 | 它做什么 | 新系统里是什么 | 切换前 | 出处 |
|---|---|---|---|---|
| DeepSeek `/chat/completions` | 归类和政策两关 | `server/outside/ai/deepseek.py` | 必须 | api/llm.py:22-248 |
| DeepSeek `/models` | 核对模型名还在不在 | 同上，每天查一次，不在就提醒 | 必须 | api/llm.py:26 |
| 火山方舟豆包视觉 | 看图那一关 | `server/outside/ai/doubao.py` | 以后 | api/llm_vision.py:38 |
| 亚马逊图片地址 | 看图时下载图片，一次 30 张并发、单张 8 秒 | 同上 | 以后 | api/llm_vision.py |
| 沃尔玛公开政策站 | 政策原文。公开网页，不走店铺的代理和出口，不带店铺密钥 | 技能里用；新系统每周只读总览页比日期 | 必须 | .claude/skills/policy-refresh/SKILL.md |
| 沃尔玛 `GET /v3/items/walmart/search` | 去沃尔玛目录查商品 | 归上架那一块的接口，这里只用。按 ASIN、UPC 查的那种一天只有 1,000 次（docs/api_blueprint.md:121） | 以后 | workflows/product_query.py；docs/api_blueprint.md 矩阵 #5 |
| 沃尔玛 `POST /v3/items/catalog/search` | 查一家店自己的目录，按 SKU、UPC、GTIN、标题 | 商品详情里“去沃尔玛核对这一件”，只读。限速 180 次/分，和查同款关系的接口合用一份额度。按 itemId 查不了，实测 404 | 以后 | api/items.py:362-380；api/_client.py:257；docs/api_blueprint.md:122 |
| 沃尔玛 `POST /v3/items/spec` | 蓝图里登记了，旧系统没用，用的是手工下载的文件 | 可以拿来核对规范是否滚版。限速按 3 次/分钟算，一次最多 20 个类目，约 7,000 个类目要 2 小时左右 | 以后 | docs/api_blueprint.md:23、123；workflows/pt_spec_sync.py:16 |
| 采集器“按 ASIN 建批次” | 审核前补采（批次名 audit_gap_ 开头，单批 5,000）、品牌补采 | 调 `catalog.public.want()`，用途写 `audit`。`order_check` 只给待审订单用，不混在一起。先后跟着用途走，不自己填 | 必须 | workflows/product_audit.py:1043-1521；schema/ 的 `collect.purposes` |

### 2.10 程序文件

旧仓库没有 `services/audit/` 这个目录，是 11 个 `services/audit_*.py` 文件。

| 旧文件 | 内容 | 新位置 |
|---|---|---|
| services/audit_phase0.py（连同 P165 的 services/pfas_claims.py、services/profanity.py） | 黑名单、字面硬拒和品牌软证据 | `review/audit/rules.py`，纯函数 |
| services/audit_rules.py | 装规则、解出沃尔玛类目、串起五关 | `review/audit/service.py` |
| services/audit_l1_llm.py | 归类的候选和提示词 | `review/audit/classify.py` |
| services/audit_l2.py | 类目准入 | `review/audit/rules.py` |
| services/audit_l3.py | 政策关的提示词和解析 | `review/audit/policy.py` |
| services/audit_l4.py | 看图 | `review/audit/images.py`，切换以后再搬 |
| services/audit_pool.py | 第一条先跑、再并发 | `jobs/` 里的审核后台 |
| services/audit_models.py | 数据结构 | 随各文件 |
| services/audit_reason.py | 类别和中文理由 | `review/audit/reasons.py`，逐字搬 |
| services/audit_stopwords.py | 停用词表，很长 | 数据文件，逐字搬 |
| services/audit_store.py | 落库 | `review/audit/service.py` |
| services/category_blacklist.py、services/blacklist.py、services/brand_key.py、services/risk_gate.py、services/risk_trace.py | 黑名单匹配、收录、波及 | `review/blocklist/` |
| services/policy_feed.py、services/policy_names.py | 政策喂给 AI 前的清洗、政策名对齐 | `review/rulebook/policies.py` |
| services/catpath.py、services/pt_spec.py、services/pt_admission.py、services/spec_split.py | 路径归一、规范读取、准入判定、拆分 | `review/rulebook/` |
| services/llm_cache.py、services/llm_cost.py、api/llm.py、api/llm_vision.py | AI 缓存、计费、调用 | `server/outside/ai/` 和 `review/audit/cost.py` |
| services/blacklist_sheet.py | 只为飞书投影 | 不要 |

### 2.11 更老仓库里的 TRO 和商标线

清单照旧仓库 `docs/legacy_schedules.md:25-29`，这里不抄。去向一样：切换前不搬，还在跑的先别动，结果每周导进黑名单页一次，见 [../14-defaults.md](../14-defaults.md)。审核里没有哪一步读商标库，那一条不用接。

边界是所有者定的：“采集链不进本仓”（docs/audit_migration_plan.md:217；docs/backlog.md:24、115）。它进系统只有一个口：所有者手工归拢到飞书“黑名单品牌总表”，来源列以 tro 开头（registry/resources.py:1548-1556）。飞书表没了，这个口也没了。所以新系统必须接住三样：
- 黑名单有“来源”列，TRO 是一种来源，可以带案件号和立案日期（没有就空着）。
- 能贴一列或上传表格批量导入，导入时先看新增几条、重复几条。
- 撞上 TRO 品牌的提醒和波及展开（3.7 第 9 条）。

---

## 3. 必须照搬的业务规则

### 3.1 整条链的顺序

1. 五关按顺序走：资料、黑名单和字面硬规则、归类、类目准入、政策全文。前面判死，后面不跑、不花钱（docs/audit_pipeline.md §0）。看图是第六关，缺省关。
2. **判不了不等于过了。**任何一关给不出确定答案，就待定，绝不默认放行。唯一例外是看图关：接口坏了维持原结论（docs/audit_pipeline.md §0；services/audit_l4.py:22-26）。
3. 哪几关不用 AI：资料、黑名单和字面硬规则、归类的前几级（查实证、查对照表）、类目准入。哪几关用 AI：归类查不到时、政策关、看图关。
4. 没有标题的不审，写“没有标题”，去补采（workflows/product_audit.py:2069-2071）。
5. 审核读亚马逊原文，不读上架时清洗过的文案（P165:services/listing_copy.py；P165:docs/audit_step3_spec.md §8.17）。

### 3.2 第二关：黑名单和字面硬规则（不用 AI）

命中任何一条就是不能上架，后面不跑。顺序如下。

| 序 | 判什么 | 准确口径 | 类别写什么 | 出处 |
|---|---|---|---|---|
| 1 | 卖家黑名单 | 购买按钮那家的卖家编号，整个相等 | 内部黑名单 | services/audit_phase0.py:90-182 |
| 2 | ASIN 黑名单 | 整个相等。旧系统大小写敏感，录小写的永远不中；新系统统一大写存 | 内部黑名单。具体内容写收录时的原因 | services/audit_phase0.py:95-96 |
| 3 | 亚马逊类目黑名单 | 三种匹配，取最先中的：类目号的上级链里有它（取最细的那个）；顶级类目名相等（去掉空白和逗号、不分大小写）；整条路径归一后相等（上级不自动盖住下级）。只看启用的 | 这一条写了对应政策就写政策名，没写就写“内部黑名单” | services/category_blacklist.py:85-173；services/audit_phase0.py:63-87、165-175 |
| 4 | 商标符号 | 大写开头、至少 3 个字母的词，紧跟 ®、™、℠、©，中间最多 2 个空格。前面是 the、a、an、this、our、my、your、new 的不算。扫标题、前 5 条卖点、描述前 1,000 字符。自己的牌子也不豁免 | 知识产权 | services/audit_phase0.py:202-277 |
| 5 | 专利字样 | 出现 patent、patented、patents 就算，patent leather 不算。扫描范围同上 | 知识产权 | services/audit_phase0.py:281-320 |
| 6 | 美国制造 | 扫标题、全部卖点、全部描述。命中处前 40 字符里有 not、isn't 加 made 或 manufactured 的不算 | Product claims | services/audit_phase0.py:324-380 |
| 7 | 品牌黑名单 | 品牌字段规整后整个相等：小写、多个空白并成一个、不去标点。不做包含。占位写法不查：n/a、na、none、null、nil、unbranded、no brand、no brand name、no name、不详、无品牌、无、-、--、--- | 知识产权 | services/audit_phase0.py:384-457、404-419 |
| 8 | “不含氟化物”宣称（PR #165） | 禁的是 PFAS、PFOA、PFOS、PTFE 后面跟 free 这类宣称本身。只写材质是 PTFE、滤芯能去除、测试纸、反过来说“不是无氟的”都不算。逐个字段扫，不拼在一起扫 | PFAS Chemicals | P165:services/pfas_claims.py 文件头；P165:services/audit_phase0.py:388-408 |
| 9 | 粗口（PR #165） | 四个词族，明写、打码、省字母都算。有正经意思的词、较轻的词、谐音缩写交给 AI 判。书和影音 7 个顶级类目跳过 | Offensive Content | P165:services/profanity.py 文件头；P165:services/audit_phase0.py:416-441 |

另有一条**只留证据、不判死**：标题里出现黑名单品牌的词，连前后各 40 个字符交给政策关判“是不是真在说这个牌子”。只扫标题；按词边界，中文日文和全角字符紧挨着也算边界；和商品自己的品牌完全相同的跳过；同一个牌子报一次；短于 2 个字符的和停用词跳过（services/audit_phase0.py:472-570；services/audit_rules.py:122-139）。停用词表很长，逐字搬，不许手工清理（services/audit_stopwords.py）。

补充：
1. `generic`、`oem`、`various` 从 2026-08-23 起不再当占位词，交给黑名单决定（services/audit_phase0.py:404-410）。
2. 分配那一块“哪个品牌归哪家店”用的占位词表相反，要保留 generic、oem、various、unknown。两张词表方向相反，不许合成一张（services/brand_key.py:15-41）。归一函数可以合成一套，现在有三套（services/risk_trace.py:33-39）。
3. 卖家黑名单可能一直没起作用：卖家编号是采集约定之外的字段，可能常年是空的，旧系统只在摘要里写“缺了几个”（workflows/product_audit.py:1900-1906）。新系统把它列进采集必给的字段，缺的超过一半就提醒。
4. 类目路径归一：先把 `->` 换掉再换 `>`，`/` 也是分隔，每段里的空白全删，大小写敏感（services/audit_phase0.py:63-87）。

### 3.3 第三关：归到沃尔玛哪一类

先命中先用（services/audit_rules.py:338-417；docs/audit_pipeline.md §3.1）：

| 级 | 依据 | 把握 |
|---|---|---|
| 1 | 沃尔玛在线商品里这个 ASIN 的类目，几家店说法一致才用 | 高 |
| 2 | 商品自己记着的类目：沃尔玛认过的算高，我们推断的算中，都直接用 | 高或中 |
| 3 | 亚马逊类目号查对照表 | 高 |
| 4 | 亚马逊完整路径查对照表，查不到先折一次别名 | 高 |
| 5 | 从对照表和类目字典里召回候选，交给 AI 选 | AI 自己报 |

1. 对照表直接用的条件：把握是高、不是“无对应”标记、类目在准入表里、筛完以后只剩一个。**先筛死类目再数剩几个**，反过来数白丢过 105 条路径（services/audit_rules.py:240-272）。第 1 级相反：先看几家店是否一致，再看在不在准入表（同处注释）。
2. 解出来的类目不在准入表里，一律不用，转待定（services/audit_rules.py:338-417）。
3. “无对应沃尔玛类目”的标记只留痕，不判死（services/audit_rules.py:399-408）。
4. 沃尔玛认过的类目，不许被我们的推断盖掉。2026-08-14 大批盖掉过（workflows/product_audit.py:216-232；services/audit_store.py:66-75）。
5. AI 猜的类目不许当成沃尔玛认过的，不许喂回去挖对照表（services/audit_store.py:167-179）。
6. 出版物 5 类直接不能上架：Books、Manuals & Guides、Comics、Sheet Music、Autographed Collectibles。Planners、Record Books 不在内（services/audit_l1_llm.py:89-131）。
7. AI 归类：温度 0.1，最多输出 2,048，不缓存；卖点前 3 条各 120 字符，描述 400 字符，候选最多 20 个；召回上限 15，标题字面最多 10，往上找最多 6 层，类目字典 10 个（services/audit_l1_llm.py:36-45、386-391、580-601）。
8. 候选是空的：先让 AI 选 1 到 3 个大类，再从大类里取 20 个（services/audit_l1_llm.py:645-703）。候选有但 AI 全否掉：换开放选法再给一次机会，只给一次。AI 坏了不走这条（docs/audit_pipeline.md §3.2）。
9. AI 答的类目不在字典里：退回候选里第一个能用的，记数（services/audit_l1_llm.py:730、825）。要不要改掉还没定（P165:docs/backlog.md §20.9 第 6 条），先照搬。
10. AI 自己说把握低的归类也照样采用，没有门槛（services/audit_l1_llm.py:734）。
11. 解不出来就待定，隔天再试（services/audit_l1_llm.py；workflows/product_audit.py:259-263）。

### 3.4 第四关：类目准入（不用 AI）

1. 只有一条：准入状态是“普通商品”或“附条件允许”，并且按卖家类型分的那一列是“是”或以“需评估”开头，才过（services/audit_l2.py:82、163-206）。
2. 不过的有四种：要沃尔玛审批、禁售、已废弃、按卖家类型分的那一列不过（services/audit_l2.py:75-78）。
3. 类目没归出来，或者不在准入表里，待定，不拒（services/audit_l2.py:130-161）。
4. 前面已经判死的不再走这关（同上）。
5. **上架前还有一道不一样的闸**：只拦“禁售”和按卖家类型分的那一列以“否”开头的；品牌同时查品牌和制造商两个字段，因为亚马逊上大量商品品牌写 Generic，真牌子在制造商里（services/risk_gate.py:189-220）。新系统合成一个函数：类目用本节第 1 条，品牌两个字段都查。第二关照旧只查品牌字段（3.2 第 7 条），不查制造商：在卖的每天重过这一关，多查一个字段就会比旧系统多删一批。
6. 规范算出的准入分三档：“否”“需评估”“是”，取最严的一档。哪些字段归哪一档，照旧代码 services/pt_admission.py:25-81 逐字搬，这里不抄。
7. 只有无条件必填的字段才算硬判据。有条件才必填的最多算“需评估”。只列在属性里的不算。几乎每个类目都有的字段不算判据：无条件必填超过 90% 的类目都有，或有条件必填超过 50% 的都有（services/pt_admission.py:31-42、154-155）。
8. 准入状态这一列规范里没有，换规范时沿用现有的，不许洗空（workflows/pt_spec_sync.py:401-406）。
9. 旧系统允许规范把以前手填的“否”翻回来（workflows/pt_spec_sync.py:89、185），包类、手表类手填判否会被翻掉（P165:docs/backlog.md §20.4）。新系统给每行加“锁定”，锁了的规范只提建议，不改。新定。沃尔玛落在包类的 3 个类目（Handbags、Messenger & Shoulder Bags、Backpacks）上架就被拦，先查过没有在卖的，再写“否”并锁住；首饰手表、服饰鞋包两个大类先不动，看切换后一个月被拒的数再定（P165:docs/backlog.md §20.4）。

### 3.5 第五关：政策全文（AI）

1. 只对类目准入过了的跑。模型 `deepseek-flash`，温度 0.1，最多输出 1,500（services/audit_l3.py:60-69；api/llm.py:46）。
2. 系统提示词 = 指令 + 政策名清单 + 分隔 + 44 篇官方英文全文，按编号排，约 21 万字符、6.1 万 token。同一轮必须一个字节都不变，不然缓存价没有了（services/audit_l3.py:336-474；docs/audit_step3_spec.md:87）。缺全文的篇跳过并点名。
3. 商品部分给：标题、品牌、亚马逊类目、沃尔玛类目、卖点最多 10 条、描述最多 3,000 字符、类目备注 200、准入要求 500、标题里撞到的黑名单品牌最多 10 个（services/audit_l3.py:489-494、674-696）。
4. 卖家前提写死在指令里，原句从旧代码逐字搬（services/audit_l3.py 指令段），这里不抄。
5. 先说清商品本体是什么，再判。政策管本体，不管部件、兼容对象、使用场景、图案。面向谁做的算本体（services/audit_l3.py:140 起）。
6. 命中分五类，记成 A 到 E。每一类怎么判，照旧代码的指令段逐字搬（services/audit_l3.py；D、E 在 P165 的同一个文件）。
7. 缺省是过。政策原句和商品原文两样都拿得出才拒。政策把范围推给原文以外的清单，判不出，过（services/audit_l3.py:140 起）。
8. PR #165 里两条容易做反的：部落名当花纹名也拒；“给体重大的人用”不拒，上架时改字（P165:docs/audit_step3_spec.md §8.15、§8.17）。什么时候拒、什么时候改字再上，通用的判法还没定，照 PR #165 那版各条的写法做，不自己归纳（P165:docs/backlog.md §20.2、§20.9 第 1 条）。
9. 输出七项：本体、结论、政策名、政策原句、具体内容、每个品牌是不是真的、把握。**只要有一个品牌判成真的，AI 自己说过也改成拒**，类别写知识产权（services/audit_l3.py:810-904）。
10. 答得不成样子、结论不认识、政策名对不上清单、接口坏了，都是待定，不猜，也不写缓存（services/audit_l3.py:810-904、945-986）。
11. 政策名对齐只做三级：完全一样、不分大小写、词形变化。对不上就是空，不做意思相近的合并（services/policy_names.py:40-114）。
12. 喂给 AI 的那份在读取时清洗：去链接、去导航、去一句已知的免责声明，三张多行表原样留（33、27、26 号）。清洗结果不落库（services/policy_feed.py）。

### 3.6 看图关（缺省关，切换以后再搬）

1. 只看前面都过了的，只能把过改成拒，永远不产生待定（services/audit_l4.py:1-26）。
2. 最多 5 张图，温度 0，最多输出 1,024，PR #165 改成 2,048 并先抄出图上的字（services/audit_l4.py:53-55；P165:services/audit_l4.py）。
3. 定向档：只看“能印图案的类目”和“标题在暗示图上有料”的，花一小部分钱盖住大部分只有图才看得出的（P165:services/audit_l4.py:498-519）。
4. 已知毛病：把握要写成小写 high 才算，大写漏拦（services/audit_l4.py:442 起）。新系统先转小写再比。
5. 模拟里误拒和拦下一样多，所以排最后（P165:docs/backlog.md §20.6）。

### 3.7 黑名单

1. 自动进 ASIN 黑名单的只有 7 种原因：最终禁售、政策、知识产权、品牌、召回、被标记、要预审批；另加两句原话：business decision、trust & safety。别的都不进（services/error_taxonomy.py:212-219、262-266）。
2. 类目选错、文案不合格、信息缺失、UPC 撞了、正在审核，都不是“这件商品不能卖”，不拉黑（services/error_taxonomy.py:216-224）。有一个漏洞：原话里同时有“要预审批”和“正在审核”的，会按要预审批删除并永久拉黑，有商品这样没了（P165:docs/backlog.md §17.1）。新系统改成：沃尔玛说“正在审核”的，等 7 天再看，不删不拉黑；那些放出来重审。等待怎么做见 [upkeep.md](./upkeep.md)。
3. 一次入选，不再改。原因存全文，不截断（services/blacklist.py:74-133）。同一个 ASIN 多次够格，标签按这个顺序取：品牌、知识产权、政策、最终禁售、召回、被标记、要预审批、其他（registry/resources.py:340-343）。
4. 查不出原因的历史行继续禁，没有事件记录的历史导入要保留（docs/db_schema.md:1100；services/blacklist.py:462-468）。
5. 上架被拒也收（PR #165）：只收正式上架的回执，跟卖和改码的不收。改码被拒若收了，会把正在卖的商品永久拉黑（P165:services/feed_track.py:589-600）。
6. 沃尔玛给的理由里认不出来的措辞，必须列出来提醒，不许当普通失败吞掉（P165:services/feed_track.py:645-668）。
7. 品牌收集只看知识产权和品牌两类；商品资料里没有品牌的先不算处理完，采到后补上（services/blacklist.py:213-274）。
8. 旧系统把收到的品牌**直接**写进拦截表。人工核过一批：确是自己牌子的很少，一大半看不出是谁惹的（P165:docs/backlog.md §19.2）。新系统改成先进“待过目”，人点了才拦；ASIN 照旧自动进。
9. TRO 提醒：标题撞到的黑名单词，来源以 tro 开头，并且 AI 判它真是那个牌子，三样都满足才算（services/audit_store.py:311-330）。一个品牌只报一次。展开看哪几家店在卖这个牌子也只做一次，每店最多列 10 个。先占住“报过”的记号再写提醒。政策关没跑成的只记“没判”（workflows/product_audit.py:1530-1655）。占位品牌不许展开（services/risk_trace.py）。
10. TRO 来源行数变成 0 必须报警。来源列改个写法，提醒就会永远不响，还看不出来（services/audit_rules.py:199-208）。
11. 旧系统飞书里删掉一个品牌，库里照样拦，因为品牌只增改不删（services/risk_gate.py:7-9、163-186）。新系统移出就是移出，留一行谁哪天移的。
12. 整表替换式导入：读到 0 条不动；卖家和类目比原来少 50% 以上（原来至少 20 条）停手；沃尔玛类目少 20% 以上停手；要放行得人点（workflows/risk_sync.py:85-191；services/risk_gate.py:55、134-136）。

### 3.8 规则数据

1. 政策更新只许抄原文：不翻译、不概括、不修正，官方自己写错的照抄；拿不到就空着，不编（.claude/skills/policy-refresh/SKILL.md 第 1 步）。
2. 浏览器自动翻译的页面不能当依据，它吞过“禁止”那半句（同上“合规边界”）。
3. 两篇在登录后面：General-Use Products 和 Content standards: Overview，只能所有者登录后复制（refdata/policy_pages/README.md 第 2、5 条）。
4. 抄的人和校对的人分开，所有者看完才翻译、才入库（同上第 2、3 步）。
5. AI 只读英文。中文给人看（同上第 4 步）。
6. 官方有、库里没有：新增。库里有、官方没有：不删，只报。解析失败的整篇不动（docs/policy_sync.md §二）。
7. 政策改一个字，AI 缓存全部作废，跟着重审的全部重新花钱（.claude/skills/policy-refresh/SKILL.md 第 5 步）。
8. 对照表：数据库说了算（docs/category_mapping.md）。自动挖只认沃尔玛认过的类目，按亚马逊类目号计票：5 票以上且首选占 80% 以上写高；2 到 4 票且首选占 80% 以上写中；票分散、首选不到 80% 的写低；1 票不收；和现有的高打架（首选 5 票以上、占 80% 以上，却不是现在那一类），旧的不动，挖出来的另写一条中，两条都留；对照表自己就有两条打架的高，只报不写；只升不降，降级必须人来（workflows/catmap_mine.py:24-31、44-76、175-267）。中和低只当候选递给 AI 参考，不会绕过 AI 直接定类目（workflows/catmap_mine.py:33-39）。
9. **政策全文、考卷、关键词、类目树、官方规范都不能放进新仓库。**新仓库是公开的，其中两篇政策在登录后面，考卷是真实商品。它们由同事随搬家的第一轮一起打包送来，只由 `server/move` 导进数据库，另进备份。新仓库里的测试用编出来的几篇。限速表、时限表可以进。新定。
10. 官方规范大约 4 到 6 周滚一版（registry/resources.py:152）。提交时写的版本号和拆字段用的规范必须是同一版，错开就错（registry/resources.py FEED_SPEC_VERSIONS）。换版前必须看“新增了哪些必填”，我们给不出的会让上架量静静地掉（workflows/spec_split.py 文件头）。
11. 官方规范有、准入表没有：是真类目，补准入，不许删对照。准入表有、规范没有：沃尔玛已经不要了，停用（workflows/catmap_prune.py 文件头）。
12. 亚马逊类目一个节点可以有几个上级，几条路径都要留，不许按节点号去重（workflows/taxonomy_import.py 文件头）。整表重灌比原来少 50% 以上停手（workflows/taxonomy_import.py:372）。

### 3.9 重审

1. 旧系统：判过的商品资料变了翻回待审；判拒的永远不自动重审（services/product_ingest.py:59-70；workflows/product_audit.py:259-263）。[06-products.md](../06-products.md) 写的是变了就重审，不分过没过。新系统这样做：判拒的资料变了，不花钱的关马上重过；卡在 AI 那两关的，30 天内最多自动重审一次。新定。
2. 资料“变没变”只看采集给的一个指纹，指纹是空的不触发，空值不盖掉旧值（services/product_ingest.py:39-73）。旧指纹有 21 项，尺寸重量、上架日期变了也会触发重审（采集仓库 amazon-scraper-v4:common/slowhash.py）。
3. 新的 `catalog.products.review_hash` 只算审核真会看的：标题、品牌、制造商、亚马逊类目号、卖点、描述。描述和制造商不能漏：第二关扫描述，政策关读描述 3,000 字符。[06-products.md](../06-products.md) 写的是同样六样。图片只在看图关打开以后才算进去，不然换张图就重新花钱。**采集仓库里已有一个同名的 review_hash，只有 7 项，也没有描述，不能直接拿来用**（同上文件 REVIEW_HASH_FIELDS）。新定。
4. 类目准入那三列（准入状态、按卖家类型分的那一列、要求）改了，当年因此被拒的要能找出来重审（workflows/product_audit.py:362-381）。
5. 在卖的每天全扫第二关，不许限数量，不然每天都从头扫前几个（workflows/product_audit.py:500-516；registry/schedule.py:192-195）。
6. 在卖扫中了就删，不加“先出清单等人看”。所有者 2026-12-24 定：“L0扫到自动删即可”（P165:docs/backlog.md §20.0）。例外是成员自己加的黑名单和成员定的“不能上”：先把库存写 0，管理员点了头才删。店铺被沃尔玛暂停（SUSPENDED）的也照删，旧系统这里不看店铺状态（workflows/problem_scan.py:725-770）。
7. 旧系统上架只看“通过”两个字，不看按哪版规则审的。拿几个月前的旧结论直接提交的，差不多一半出了真报错（P165:docs/backlog.md §20.1）。新系统改成：**规则版本是现在这版、资料没变过，才算可以上架。**
8. 采用历史结论时不许盖上现在的版本号，要写当年那次的（同上）。
9. 审核把当时读到的标题和卖点留一份。旧系统没留，事后查不清（P165:docs/backlog.md §20.1）。

### 3.10 AI 的调用、重试、费用

1. 要求只回 JSON，关掉思考；模型不认“关思考”时去掉重发一次（api/llm.py:224-236；registry/resources.py:976-979）。
2. 连接 10 秒、总共 180 秒。一共试 3 次，中间等 1 秒、2 秒（注释写着 1/2/4，第 3 次失败就不再等），只对限流、服务器错误、断网、坏 JSON 重试，其余直接报错（api/llm.py:198-248）。
3. 不自动换别家模型。调不通就待定（api/llm.py:198-248）。
4. 高峰是供应商的钟点，工作日 9 点到 12 点、14 点到 18 点，其余和周末是空闲价，减半（registry/resources.py:901-908）。
5. 单价（元，每百万 token，缓存命中 / 没命中 / 输出）：高峰 0.04 / 2.0 / 8.0，空闲 0.02 / 1.0 / 4.0（registry/resources.py:916-924）。价格要自己存，接口查不到。没登记价格的模型只报用量并点名（services/llm_cost.py:44-63）。
6. 一轮的第一条单独先跑，跑完再并发，好让后面的吃到缓存价（services/audit_pool.py:21-46）。并发缺省 128、上限 256（registry/resources.py:1351-1352）。
7. 连续 5 个商品失败就停这一批（workflows/product_audit.py:2180）。
8. 取候选不许一次全读进内存。把全部商品带描述一次读完，把生产机内存撑爆过；一块取 2,000 个（workflows/product_audit.py:625-640）。
9. **旧系统没有费用上限**，只在开跑前写候选有多少（workflows/product_audit.py:161-164、1679-1696）。空跑也真花钱（workflows/product_audit.py:186-192）。

按上面单价估算（不是实测）：政策关每千件约 4 到 11 元，加上归类约 5 到 15 元。100 万件全部重审约 5,000 到 15,000 元。

---

## 4. 表

这一节的表第 6 步建，[schema/](../schema/) 里还没有。名字以 [03-database.md](../03-database.md) 第十节为准。都放 `review` 这一块。团队的用 `core.team_table()` 那个模板，带 `team_id` 和行级隔离；共用的没有团队那一列。规则数据只有超级用户经过后台动作能写。

审核后台单独一个登录账号，和网页、提交分开，挂三个组：

- `eqe_g_audit`：写共用审核表。schema/ 里这个组已经有了，现在一点权限都没有，第 6 步建表时逐张给。
- `eqe_g_team`：带着当前团队读写团队的表。`eqe_g_audit` 自己没有团队身份，写不进 `review.product_audits`。
- `eqe_g_all`：只读，照别的后台写 `with inherit false, set true`，只用来看哪些团队有活。

不挂 `eqe_g_worker`：那个组能写提交账本，审核用不着。

第 6 步逐张授权：

- `grant select, insert on review.product_reviews to eqe_g_audit`
- `grant select, insert, update on review.product_types to eqe_g_audit`
- `grant select, insert, update on review.ai_cache to eqe_g_audit, eqe_g_worker`，因为上架填字段也用这张表。更新只为记“最近一次用到”。
- `review.product_audits` 建成 `core.team_table('review.product_audits', '')`，再单独 `grant insert on review.product_audits to eqe_g_audit`。网页只能看，不能自己写一条“审过了”。
- 网页账号对 `review.product_reviews`、`review.product_types` 只有 select。`review.ai_cache` 网页一点权限都没有，因为团队自己拉黑的词会出现在问话和回答里。
- 测试加三条，都必须报错：网页账号写 `review.product_reviews`；网页账号写 `review.product_audits`；审核账号写 `submit.submissions`。

### 4.1 审核结论

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 和 schema/ 怎么连 |
|---|---|---|---|---|---|
| `review.review_queue` | 一个团队的一个商品在等审 | team_id、product_id、lane（0 审单要、1 人点的、2 新商品和资料变了、3 整批重审）、why、tries、next_at、claimed_at、run_item 编号 | 采集、网页动作、规则发布；后台领走 | 审完就删 | 接 `library.team_products`。车道 0、1 和 `collect.batches.lane` 一个意思；那边只有 0 到 2，2 是每天例行 |
| `review.product_reviews` | 一个商品的一份资料，按一版规则审出的共用结论 | product_id、review_hash、rules_version、words_hash（交给 AI 的品牌词）、walmart_type、type_source、verdict、stage、category、detail、policy_quote、brand_verdicts、confidence、title、bullets、reviewed_at。前四列合起来唯一 | 审核后台 | 同一商品留最近 3 份，其余 12 个月后清 | 接 `catalog.products.review_hash` |
| `review.product_audits` | 一个团队的一个商品审了一次 | team_id、product_id、verdict、stage、category、detail、hits（jsonb，每关一条）、rules_version、review_hash、shared_review_id、花了多少、by、at | 审核后台 | 每个商品最近一次永远留，其余 24 个月后清，每晚删，一次最多 1 万行。不按月分区，因为最近一次可能是很久以前的 | 接 `library.team_products`，结论同时写进它的 state、state_at、state_reason，从 `library` 的 `public.py` 进，不直接写它的表 |
| `review.audit_decisions` | 人对一个商品做的一次决定 | team_id、product_id、决定（可以上、不能上、归到哪一类）、原因、谁、什么时候、当时的 review_hash、作废时间 | 网页动作 | 不清 | 和审单的“人的决定单独存”同一个写法 |
| `review.product_types` | 一个商品现在算沃尔玛哪一类 | product_id、walmart_type、source（沃尔玛认过、对照表、AI、人）、confidence、set_at | 审核后台。沃尔玛认过的由它从各店在线商品汇总 | 不清 | 汇总读 `listings.listings.walmart_type`（已补），只认沃尔玛返回的 |

说明：
1. **AI 坏了不落结论行**，商品留在队列里，写下次几点再试。
2. 团队自己黑名单里的词撞到标题时，这一关按团队单独审，只写 `review.product_audits`，不写共用表。写了，别的团队就能看出它拉黑了什么。
3. `words_hash` 只算公共黑名单撞到的词。这样公共黑名单每天加几条，不会让几百万条共用结论一起作废，只有标题里真有那个词的才重审。新定。
4. `review.product_reviews` 值不值得留，看两个团队选中的商品重合几成，用真数据数。重合不到 20% 就不用它，只用 `review.product_audits`，AI 结果靠 `review.ai_cache` 省钱。旧系统的店先全部归一个团队，现在数不出来，先照 03-database.md 建。
5. `library.team_products.state` 用四个值，schema/ 的约束里已经写好：`waiting` 等审核、`decide` 要你定、`pass` 可以上架、`reject` 不能上架。缺省 `waiting`。
6. `decide` 先只给三种：归类三次都归不出来；AI 判不能上，但自己说把握低；归出来的类目是新类目，不在准入表里。其余照旧。旧提示词里没有“拿不准”这个答案，拿不准是放过。新定。

**向采集那一块要的列**：`catalog.product_details` 除了卖点、描述、规格、图片，审核还要三列，schema/ 已补：类目号链 `category_ids bigint[]`（从最细到最粗）、完整类目路径 `category_path`、制造商 `manufacturer`。它们各是一列，不塞进 `specs`。没有类目号链，类目黑名单的子树匹配做不了。`catalog.products.category_id` 就是链上最细的那个号。

### 4.2 黑名单

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 和 schema/ 怎么连 |
|---|---|---|---|---|---|
| `review.shared_blocklist` | 所有团队都要守的一条 | kind（brand、asin、seller、category）、value（归一后）、raw、match（只有类目用：子树、顶级名、整条路径）、walmart_policy、source（TRO、沃尔玛删除、沃尔玛拒绝上架、人工、历史）、source_detail（案件号、日期）、code、reason 全文、some_sellers（只拦一部分卖家的写真）、added_by、added_at、removed_at、removed_by | 超级用户；自动收录的后台 | 不清，移出只写时间 | brand 和 `catalog.products.brand_key` 比；asin 和 `catalog.products.code` 比；seller 和 `catalog.offers.seller_id` 比 |
| `review.blocklist` | 一个团队自己的一条 | team_id 加上面同样的列，再加三列：命中在卖的能不能删、谁点的头、几点点的 | 加，成员就能做；移出和点头，只有管理员 | 不清 | 同上 |
| `review.block_candidates` | 一个等人过目的品牌 | brand_key、brand、从哪个商品哪句话来的、商品品牌和理由里的牌子一不一样、状态（等看、已拉黑、不是它）、谁看的 | 自动收录的后台；超级用户 | 看过的 12 个月后清 | 看过拉黑就写 `review.shared_blocklist` |
| `review.done_marks` | “这个品牌报过了”的记号 | scope、key、at | 审核后台 | 不清 | 只记审核这一块自己做过没有。推没推过手机，记在 `board.pushes` |

命中几个、几个在卖，按团队分开算，每天一次，从 `core.put_counts` 存进 `core.list_counts`，页面写“截至几点”。不存在公共黑名单那一行上：那一行大家都能读，把全部团队合起来的数放上去，等于告诉别人你有几个在卖。`catalog.offers.seller_id` 在 schema/ 里有意不建索引（每天会变的列不建），所以按卖家预览要后台扫一遍，页面先显示“正在算”。

### 4.3 规则数据

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 | 和 schema/ 怎么连 |
|---|---|---|---|---|---|
| `review.rule_releases` | 第几版规则 | number、改了哪几样、说明、要重审哪些（都不、只重过不花钱的关、受影响的、近多少天卖出过的、全部）、程序里提示词的版本、考试成绩、谁、什么时候启用 | 超级用户点“发布” | 不清 | `review.product_audits.rules_version` 指它 |
| `review.rule_sources` | 一样规则数据 | 名字、现在第几版、上次更新、谁更新的、提醒天数 | 各导入动作 | 不清 | 首页提醒读它 |
| `review.policies` | 一篇政策的一版 | code、name_en、name_zh、text_en、text_zh、url、official_date、version、active、login_wall、人工中文 9 列 | 导入动作 | 不清（一版约 21 万字符，很小） | 无 |
| `review.walmart_types` | 一个沃尔玛类目 | type（唯一）、大类、中类、准入状态、按卖家类型分的那一列、要求、备注、字段总数、必填数、locked、in_spec、source、updated_by | 超级用户；规范导入只写没锁的 | 不清 | `product_types.walmart_type`、店铺规则里的类目指它 |
| `review.walmart_type_changes` | 准入改了一次 | type、列、旧值、新值、谁、什么时候 | 写上一张表的动作 | 不清 | 用来找出要重审的 |
| `review.category_map` | 一个亚马逊类目对一个沃尔玛类目 | amazon_node、amazon_path、walmart_type（空表示“无对应”）、confidence（高、中、低）、source、votes、notes、active、updated_by | 每天挖的任务；超级用户 | 不清，停用不删 | `amazon_node` 就是 `products.category_id` |
| `review.category_aliases` | 一条漂移的路径对到标准路径 | path、canonical、why | 重算任务；超级用户 | 不清 | 同上 |
| `review.category_suggestions` | 一条建议 | amazon_node、walmart_type、来自 AI 还是票数、状态、票数、理由 | AI 建议、每天挖的任务 | 处理完 12 个月后清 | 采用后写 `category_map` |
| `catalog.amazon_categories` | 一个亚马逊类目节点 | node、name、代表路径、depth、is_leaf、source（文件、反推） | 导入动作、每周反推 | 不清 | `products.category_id` |
| `catalog.amazon_category_paths` | 节点的一条路径 | node、parent、path，三样合起来唯一 | 同上 | 不清 | 同上 |
| `review.walmart_specs` | 一版规范里的一个类目 | version、feed（上架、维护、跟卖）、type、规范内容 jsonb、必填字段、active | 导入任务 | 只留在用的和上一版 | 归这一块导入，上架那一块读 |

### 4.4 AI 和考卷

| 表 | 一行是什么 | 主要的列 | 谁写 | 多久清 |
|---|---|---|---|---|
| `review.ai_cache` | 同一段话问过一次 | input_hash（模型、全文、温度、长度算出来的，唯一）、model、purpose、answer、product_id、category（沃尔玛类目）、fields_hash、title（当时的标题）、hits、at、used_at。其中 product_id、category、fields_hash、title 只有上架填字段时写 | 审核后台、上架后台 | 12 个月没用到就清 |
| `review.ai_usage` | 一天、一个用途、一个模型、一个时段、一个团队用了多少 | 命中 token、没命中 token、输出 token、次数、失败次数、花了多少元（精确到小数点后 6 位） | 审核后台 | 24 个月 |
| `review.ai_settings` | 一份设置 | 模型、单价、每天上限、每月上限、并发、谁改的 | 超级用户 | 改一次加一版 |
| `review.audit_exams` | 考卷里的一道题 | set、asin、题目快照（标题、卖点、描述、类目）、应该的结论、应该的类别、分组 | 导入动作 | 不清 |
| `review.audit_exam_results` | 一次考试里的一道题 | run、题、rules_version、得到的结论、停在哪关、把握 | 考试任务 | 24 个月 |

`review.ai_cache` 是上架和审核共用的一张，旧库 catalog.llm_cache 整张搬进来。`input_hash` 的算法和提示词的拼法都要照旧，连模型别名也照旧折成一个（services/llm_cache.py:35-59；registry/resources.py:1026-1031），不然搬过来的一条都用不上，第一天要重新花钱。审核里只有政策关存回答（services/audit_l3.py:960-985），归类和看图不存（services/audit_l1_llm.py:721；services/audit_l4.py:32）。

旧库里的沃尔玛历史报错（audit.walmart_error_records）搬进 `board.old_problems`，归处理问题商品那一块。这一块只读，用来出考题和补收黑名单。

---

## 5. 后台任务和触发

审核单独一个后台进程，不和网页、提交抢资源。每次领 200 个，领了 15 分钟没回音的放回去。**调 AI 时不开着数据库事务**，拿到结果再开，200 个一次提交。整批失败就改成一个一个存。

| 什么事 | 触发什么 | 多久一次 | 失败怎么办 |
|---|---|---|---|
| 商品第一次进团队商品库 | 排进 `review.review_queue`，车道 2。听到 `library.products_added` 就排 | 随时 | 缺标题的转去采集，写“缺标题” |
| 审单遇到没审过的商品 | 车道 0，最先审 | 随时 | 审单页写“商品在审” |
| 标题、品牌、制造商、类目、卖点、描述变了 | 车道 2。在卖的继续卖，等结论。原来判拒的按 3.9 第 1 条 | 随采集 | 指纹空的不触发 |
| 人点“重新审核” | `work.runs`，先预览几个、跳过几个、约多少钱 | 随时 | 失败的留在明细里，可以只重试失败的 |
| 发布新版规则 | 按发布时选的范围排车道 3 | 人点 | 超过当天费用上限就留到第二天 |
| 黑名单加一条 | `apply_block`：按品牌、ASIN、类目、卖家找出受影响的，直接判不能上架。在卖的库存当场写 0；这一条记着“命中在卖的能不能删、谁点的头”，审核喊一声 `review.decided`，每天维护那一块听到了把库存写 0；管理员点过头的才写进 `submit.removals`（来源 `blocklist`），这家店下一次维护时删。成员自己加的、没人点头的，一直只保持库存 0 | 加完 5 分钟内 | 重试 3 次，还不行提醒超级用户 |
| 黑名单移出一条 | 只把“就是因为这一条被拒”的重新审。沃尔玛上已经删掉的不会回去 | 移出后 5 分钟内 | 同上 |
| 沃尔玛给了删除原因或拒绝上架的理由 | `collect_blocks`：够格的 ASIN 当场进公共黑名单；品牌进“待过目”；认不出的措辞进清单并提醒 | `problems.scan` 归完类，或者 `submit.poll` 收到上架被拒，就触发 | 同一条回执只收一次 |
| 每家店每天维护那一轮，排在重采后面、`maintain.compute` 前面 | `recheck_on_sale`：在卖的全部重过第二关，不限量 | 每天 | 前一步采集没完，用手上的资料照跑。这一步失败，后面的 `problems.scan` 这一轮不收审核判拒，不许用昨天的结论 |
| 要上架但没审或审过期了 | 提到车道 1，缺资料的先去采，最多等 60 分钟 | 上架那一轮开始前 | 等不到的写明原因，这一轮不上 |
| 归类三次都归不出来 | 状态改成“等你决定”，人在页面上选类目 | 随时 | 无 |
| 每晚 03:00 | `mine_category_map` 挖对照；汇总沃尔玛认过的类目；算黑名单命中数；算体检数 | 每天 | 失败留着昨天的数，页面写“截至哪天” |
| 每周一 | 读沃尔玛政策总览页比日期，只提醒，不自动改。补反推的类目节点 | 每周 | 读不到算一次失败，连着 2 周读不到提醒 |
| 规则数据太久没更新 | 提醒超级用户 | 每天查一次 | 见下表 |
| 每天 | 问一次 DeepSeek 模型还在不在、价格有没有登记 | 每天 | 不在就停审并提醒，不自动换 |

AI 调不通：第一次隔 10 分钟，第二次隔 1 小时，第三次隔 6 小时，之后每天一次。连续 5 个商品失败，整条线停 10 分钟。停超过 1 小时提醒。商品一直是“等审核”，写“AI 连不上”。新定，旧系统是隔天再试。

费用：先按每天 100 元、每月 2,000 元封顶。按 3.10 的估算，100 元够审约 7,000 到 20,000 个。每批开始前看今天和本月用了多少。到上限的 80% 提醒，到 100% 停掉车道 2 和 3，车道 0 和 1 留 10% 的余量继续。整批重审只排在空闲价时段。切换前两周的提前审、换版后的全部重审，量大，不占这个上限，另外报数、所有者点头才开。新定。

**规则数据以后谁更新：**

| 数据 | 谁 | 多久 | 怎么做 | 多久没动就提醒 |
|---|---|---|---|---|
| 沃尔玛政策 42 篇公开的 | 智能体跑 policy-refresh 技能，所有者审 | 每周自动看日期，变了才做 | 技能产出文件，上传，看改了哪几句，考一遍考卷，发布 | 60 天没核对过 |
| 两篇登录后面的 | 所有者登录复制，贴进页面 | 每月 1 号系统提醒，看一次日期 | 贴进去，系统对比上一版 | 45 天 |
| 沃尔玛官方规范 | 超级用户从开发者门户下载 | 约 4 到 6 周滚一版 | 上传，看新增必填、新增类目、停用类目，启用 | 45 天 |
| 沃尔玛类目准入 | 超级用户 | 换规范时，和被沃尔玛大批拒绝时 | 页面改一行，或采用规范给的建议。改完自动找出要重审的 | 不提醒，跟规范走 |
| 类目对照 | 每天自动挖，超级用户处理打架的和归不出的 | 每天 | 对照页 | 待处理超过 50 条提醒 |
| 亚马逊类目树 | 超级用户导入新文件，每周自动补 | 半年一次够不够，没核实 | 上传，看对得上几成，启用 | 180 天 |
| 公共黑名单 | 超级用户，加自动收录 | 随时 | 黑名单页，单条或贴一列 | TRO 来源 30 天没有新增提醒 |
| 提示词、停用词、字面规则 | 写代码的智能体，走合并 | 有误判就改 | 改完必须考一遍，两版成绩并排，所有者看了才合 | 不提醒 |

---

## 6. 怎么做

下面是第 6 步里面的先后，叫“小步”，和方案的步号不是一回事。

| 小步 | 做什么 | 先要有 | 单独怎么验 |
|---|---|---|---|
| 1 | 规则数据的表、导入动作、“规则数据”页。把政策、准入、对照、别名、类目树、规范、公共黑名单从副本库 `old_copy` 导进来 | 旧库的只读副本；第 4 节的表已经建好 | 第 8 节的数量逐张对上 |
| 2 | 不花钱的关：第二关 9 条、归类的前 4 级、类目准入、中文理由。纯函数，带旧测试 | 小步 1 | 第 7 节第 2 条，新旧逐条一样 |
| 3 | 接 DeepSeek：归类、政策关、缓存、计费、上限、考卷。两版提示词都装 | 小步 2；一把测试用的密钥和预算 | 提示词逐字节一样；考卷成绩出来 |
| 4 | 审核排队和后台、结论落库、商品库的状态和“审核依据”、批量重审、人的决定 | 小步 3；商品库列表；采集能补采并给类目号链、卖家、制造商（第 3 步） | 在旧数据副本上跑一整天，停电重启不丢不重 |
| 5 | 黑名单页：四种、预览、贴一列、移出、待过目的品牌、TRO 提醒 | 小步 2；提醒能发（第 5 步） | 演练数据上加、移、撞各跑一遍 |
| 6 | 在卖每天重过、交给删除清单；上架前的闸；自动收录 | 小步 4、5；在卖清单；[upkeep.md](./upkeep.md) 的“归类、待删清单，只算不交”那一小步；提交记录 | 新旧清单逐条比，在假的沃尔玛上演练 |
| 7 | 更新办法：policy-refresh 技能改好、规范导入、每天挖对照、太久没更新的提醒 | 小步 1 | 所有者亲手换一次政策、换一次规范 |
| 8 | 切换导入演练两遍，第二遍计时。放在第 10 步，和全部数据一起练 | 全部 | 第 8 节全过 |

小步 6 分两回做完，免得和第 7 步互相等：第 6 步里先做到清单算得出、和旧系统比得上；接进待删清单、按沃尔玛的删除原因收黑名单，等第 7 步的原因归类做好；收上架被拒的回执，等第 8 步。

看图、AI 出对照建议、体检页、去沃尔玛查商品，排在切换以后。

**这一块给别的块什么：**
- 上架和选品（[listing.md](./listing.md)）：一个函数，给团队和商品，答能不能上和原因。能上的条件是：审核通过、规则版本是现在这版、资料没变过、现在不在黑名单里（品牌和制造商都查）、类目准入过。另给沃尔玛类目和那个类目的规范。跟卖常常没有亚马逊商品，没有审核结论可看，旧系统查三样：类目禁不禁售、品牌在不在黑名单、沃尔玛那边查得出 ASIN 的再查 ASIN 黑名单；哪一样查不出就跳过那一样（workflows/match_listing.py:23-29、65-77）。新系统照样查这三样；要是认得出是哪个亚马逊商品，再加查审核结论。
- 处理问题商品和每天维护（[upkeep.md](./upkeep.md)）：在卖但被判不能上架的清单，带原因和依据编号。写进 `submit.removals` 时，每天重过判拒的来源写 `review`，加黑名单当场找出来的写 `blocklist`；成员加的黑名单、成员定的“不能上”，管理员没点头就不写，只把库存保持在 0。
- 审单（[orders.md](./orders.md)）：商品审核结论和一句原因。
- 分配和选品：沃尔玛类目、准入结论。

**这一块要别的块什么：**
- 采集（[collect.md](./collect.md)）：类目号链、完整路径、制造商、卖家编号、描述；补采排在前面；采不到时给出原因。
- 店铺和在线商品：每个在卖商品的沃尔玛类目（沃尔玛认过的）、哪些在卖。
- 处理问题商品：沃尔玛原因的归类结果、原话、是不是认不出来。
- 提交：上架被拒的回执，写明是正式上架、跟卖还是改码。
- 提醒（[shops.md](./shops.md)）：发得出去、同一件事只发一次。
- 每天维护：真正执行删除、每天每店删多少的刹车。旧系统这个刹车是关着的（workflows/problem_product_cleanup.py:70）。新系统里 `submit.switches.daily_cap` 没填，删除和停用的开关打不开。定的数是每家店每天删除 200、停用 100，换过去头一天各 50，人点的和自动的合在一起算，超过的排到第二天，先把库存改成 0。扫到就删照旧，有这个数兜着，规则写错一个字，不会一夜删空一家店。

---

## 7. 怎么算过关

审核自己不动店铺，可以在旧库副本上真跑，只花 AI 的钱。会动店铺的只有一处：判不能上架的在卖商品会被删。那一处只比清单、只在假的沃尔玛上演练。第 5 步开始的每天对照，商品审核这一项也按这里的口径比，见 [13-cutover.md](../13-cutover.md) 第三节。

1. **数据对得上**：第 8 节每一行的数量，旧库和新库相等。不相等的，差几条、为什么，逐条写。
2. **不花钱的关逐条一样**：从副本库 `old_copy` 随机取 5,000 个有结论的商品（副本还没装好时先用造的商品，真的那一遍后补），加上旧系统第二关命中过的每一种规则各 50 个。用旧程序和新程序在同一份资料、同一份规则上各跑一遍，结论、停在哪关、类别、具体内容四样都比。除了下面写明故意改的，必须 100% 一样。故意改的只有三处：ASIN 大小写；上架前的闸，类目改用 3.4 第 1 条这条严的，品牌和制造商两个字段照旧都查；锁定的准入。
3. **提示词逐字节一样**：同样 1,000 个商品，新旧各拼一次发给 AI 的全文，算指纹，1,000 个都相等。这一条不花钱，也不受 AI 每次答得不一样影响。
4. **AI 的关用重合率比**：同样 1,000 个商品，先让旧程序自己跑两遍，得到“自己和自己差几条”。新程序和旧程序差的条数不许比它多 1 个百分点以上。差的每一条列出来人看。比的是 AI 给的结论，不是加上“等你决定”以后的状态。政策关旧系统存了回答，拿旧回答给新程序再判一遍，结论必须 0 差；归类没存回答，只能比全文指纹和重合率。逐条一样只对不花钱的关成立，[01-steps.md](../01-steps.md) 第 6 步也是这么定的。
5. **考卷**：固定考卷（该拦的、改字能卖的、正常的都有），两版提示词各考一次。PR #165 那版拦住的不少于 main 那版。正常商品误伤不高于旧系统自己的数（P165:docs/audit_step3_spec.md:791）。考时不查考卷自己的 ASIN 黑名单，不然全停在第二关（P165:docs/audit_step3_spec.md §8.17）。考卷里的正常商品不是从在卖的里抽的，**算不出真实误拒率**，报告里要写这一句（P165:docs/backlog.md §20.7）。
6. **在卖重过的清单**：取旧系统最近 3 天 13:00 那一轮判拒的清单，新程序用同一天、那一串刚跑完（约 15:30）另补的那一轮差量各跑一遍，两边 ASIN 逐条相等，多一条少一条都算不过。不能用凌晨那份：旧库的商品资料和结论是原地改的，13:00 以后采集、审核、上架都会动它。因为 ASIN 大小写多出来的单独列，所有者看过才算数。
7. **自动进黑名单**：拿旧库最近 90 天的沃尔玛原因和上架被拒回执跑一遍，进 ASIN 黑名单的名单逐条相等。故意改的只有一处：“正在审核”的不进（3.7 第 2 条），单独列出来。改码和跟卖的回执一条都不许进来。品牌进的是“待过目”，不是拦截表。
8. **假的沃尔玛上演练**：在假的沃尔玛里放 20 个在卖商品，加一个品牌命中其中 3 个。预览写 3 个，库存当场写 0；管理员点头以后，这家店下一次维护里只有这 3 个被提交删除，没点头一个都不删；提交开关关着时一个都不发；移出以后这 3 个重新审，但不会自动上架。
9. **旧结论挡得住**：造 5 个商品，结论是通过，规则版本是上一版；再造 5 个，版本对但标题变了。上架函数 10 个都答“不能，要重审”。
10. **费用刹车**：把上限设成 1 元，排 1,000 个。到了就停，写着停在第几个；审单要的仍能过；改高以后自动接着跑，不重复花钱。
11. **AI 断线**：把地址改成假的，跑 200 个。没有一个变成“可以上架”，没有一个落结论行；恢复后自动审完。
12. **关键的 0**：把 TRO 来源的品牌全部改名，系统当天报警。把政策删掉一篇全文，审核页点名缺哪一篇。
13. **团队隔离**：用程序账号测。A 团队拉黑的品牌，B 团队看不到，B 的共用结论里也看不出来。
14. **量**：300 万商品、两个团队，发布一版“只重过不花钱的关”的规则，2 小时内跑完，跑的时候商品库列表仍在 0.5 秒内打开。
15. **所有者亲手做一遍**：换一篇政策、改一个沃尔玛类目、加一个品牌、定一个归不出类的商品，不需要人帮。

---

## 8. 切换当天这一块要搬什么状态

停旧、搬、开新系统的时刻只看 [13-cutover.md](../13-cutover.md) 第六节和 [move.md](./move.md) 第 6 节。这里只写这一块搬什么、先后怎么排。

切换前，四张飞书表仍然是主。新系统每晚从旧库的只读副本导一次，页面写“切换前在飞书改，这里只看”。这样不会两边各改各的，每天对照时两边用的规则也是同一份。

### 8.1 顺序

**提前两周就要做的一件**：旧结论全是旧版规则审的，第 7 节第 9 条的闸一开，切换当天一个都上不了架。所以切换前两周（T 前 14 天起），新系统先用新规则把排队要上架的、最近 90 天卖出过的审完，排在空闲价时段。审核不动店铺，可以提前做。要审几个、多少钱，先数出来给所有者看。

切换前一天和当天，按这个次序：

1. T 前一天，旧系统的 13:00 那一串和 15:00 的黑名单同步照常跑完，同事把飞书四张表里要填的填完。T 日早上起四张表停改，贴上“已搬走”；旧系统的定时停掉以后，手动再跑最后一次黑名单同步。
2. 旧系统的审核、上架、维护、黑名单同步随全部定时一起停。确认没有还在跑的 product_audit。
3. 查旧系统审核前补采的批次（批次名 audit_gap_ 和 missing- 开头）：等它落定，或者放弃，新系统重采。不搬批次号。
4. 导最后一份，核对数量，发布成“第 1 版规则”。
5. 新系统在提交开关关着的情况下，把在卖的重过一遍，出删除清单，和旧系统 T 前一天 13:00 的清单比。
6. 开审核后台，先只开车道 0 和 1，两小时没问题再开 2 和 3。

### 8.2 逐样搬

| 搬什么 | 旧表、旧字段 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| 品牌黑名单 | catalog.brand_blacklist：brand_key、brand、source、added_date、src_sku | `review.shared_blocklist` kind=brand。来源以 tro 开头的写 TRO | 总数相等；TRO 那部分单独对。大小写归一后撞在一起的列出来 |
| 自动收来的品牌 | 上表里来源是沃尔玛报错的，加 catalog.brand_err_hits | 上表照搬（继续拦，不许切换当天忽然放开）。同时进 `review.block_candidates` 等人过目 | 两边都数 |
| ASIN 黑名单 | catalog.asin_blacklist：asin、category、source、reason、src_store、biz_cn、src_sku、taxonomy_code 等、created_at | `review.shared_blocklist` kind=asin。没有新码的写“历史” | 总数相等，以当天旧库的数为准；不是 10 位大写字母数字的单独列。因为“正在审核”误拉黑的那些照样搬过来，再按“移出”记一笔，重新审（3.7 第 2 条） |
| 卖家黑名单 | catalog.seller_blacklist：seller_id | kind=seller | 总数相等 |
| 类目黑名单 | catalog.amazon_cat_blacklist：category_norm、raw、match_type、match_value、browse_node_id、category_zh、reason、walmart_policy、enabled、source | kind=category | 总数相等；三种匹配各几条相等；停用的也搬 |
| 沃尔玛类目准入 | audit.walmart_pt_meta 加 catalog.risk_product_types | `review.walmart_types`。两张旧表都有、说法不一样的，严的那边赢，逐条列出 | 总数相等；按准入状态和按卖家类型分的那一列分组，每组数量相等；能过的类数和旧库一样 |
| 准入改动记录 | audit.pt_meta_change_log | `review.walmart_type_changes` | 总数相等 |
| 类目对照 | audit.walmart_category_map | `review.category_map`。“无对应Walmart PT”的 walmart_type 写空 | 总数相等；高、中、低各自相等 |
| 路径别名、建议 | audit.category_path_alias、audit.category_map_suggestions | `review.category_aliases`、`review.category_suggestions` | 总数相等 |
| 类目树 | audit.amazon_taxonomy、audit.amazon_node_paths | `catalog.amazon_categories`、`catalog.amazon_category_paths` | 导入的加反推的，节点数、路径数各自相等 |
| 政策 | audit.walmart_prohibited_policy 加 refdata/policy_pages/zh/ 的中文 | `review.policies`。从同事打包送来的文件和 `old_copy` 导，不经过新仓库 | 44 篇；英文全文逐篇字节一样；不在官方清单里的老行也搬、标停用 |
| 官方规范 | 本地拆好的规范目录（在用那版） | `review.walmart_specs`。从同事打包送来的文件导，不经过新仓库 | 类目数相等；抽 50 个类目内容一样 |
| 每个商品的沃尔玛类目 | catalog.products：walmart_pt、pt_source | `review.product_types` | 按来源分组数量相等。沃尔玛认过的一条都不能变成推断的 |
| 审核结论 | catalog.products：audit_status、audit_reason、audit_detail、audited_at、audit_version；最近一次 audit.audit_runs 和 audit.audit_hits | `library.team_products.state`（通过写 `pass`，不过写 `reject`，待定写 `waiting`）和 `review.product_audits`，每个商品一行 | 旧结论和 `review.product_audits` 里搬来的那一份比，通过、不过各自相等。`library.team_products.state` 另算，因为下面“通过但版本旧的”会写成“等审核”：`pass` 的加上原因是“规则换过版”的 `waiting`，等于旧系统的通过数；`reject` 等于不过数；其余的 `waiting` 等于待定数。新系统提前两周用新规则审过的，留新结论，不拿旧结论盖掉，两边数的时候都先去掉，单独数。新定 |
| 结论的真实版本 | catalog.products.audit_version **不可信**，采用历史结论时盖的是当时的新版本号。要用最近一次 audit_runs.audit_version，空的写“旧链” | `product_audits.rules_version` | 抽 100 个，两列对照 |
| 通过但版本旧的 | 同上 | 状态写“等审核”，原因写“规则换过版”。**不一次全审**，谁要上架先审谁 | 数一共几个，乘单价给所有者看 |
| 在卖的 | 同上 | 状态照搬，不因为版本旧就变，避免一夜删一大批。T 前 14 天，在卖的全部用新规则过一遍不花钱的关，新规则判不过、旧系统判过的，列成一张单子给所有者看。没看过的，换过去以后不清零、不删除，见 [13-cutover.md](../13-cutover.md) 第一节和第六节 | 在卖且不能上架的清单，和旧系统待删的一致 |
| 待定的 | audit_status 为 pending 或空 | 进 `review.review_queue` 车道 2 | 数量相等 |
| “报过了”的记号 | ops.dedupe 里 `audit:tro_brand`、`audit:tro_expand`、`cleanup:brand_scrape`、`cleanup:brand_asin` | `review.done_marks` | 四种各自相等。**漏了这一样，第一天会把老 TRO 品牌全部重报一遍** |
| AI 的回答 | catalog.llm_cache | `review.ai_cache`，整张照搬，指纹算法照旧 | 行数相等；拿 200 件试，命中 200 件 |
| 历史报错 | audit.walmart_error_records | `board.old_problems`，归处理问题商品那一块 | 总数相等，由那一块核对 |
| 审核建议里在途的删除 | 处置建议表里来源是 audit 的 | 归处理问题商品那一块，哪些算在路上按 [move.md](./move.md) 的办法分 | 由那一块核对 |
| 考卷 | P165:refdata/audit/labeled_2026q4.tsv，加 audit.replay_results | `review.audit_exams` 和 `review.audit_exam_results`。从同事打包送来的文件导，不进新仓库 | 条数和文件一样 |
| AI 密钥和模型设置 | 旧机器环境变量 DEEPSEEK_API_KEY（和按用途覆盖模型的两个） | 新系统的加密设置 | 用一次最小调用验证 |

不搬的：全部历史审核记录和命中明细（只搬每个商品最近一次，其余随旧库归档）；audit.blacklist_brands、audit.phase0_blacklist_sellers、audit.phase0_blacklist_asins、audit.phase0_blacklist_amazon_cats、audit.violation_groundtruth 这些退役快照，里面有、现用表里没有的条数，数一次写进核对单，不自动补。audit.blacklist_brand_ip_stats 有人工改判的列，没有程序读它，导之前先看一眼里面有没有填过值。

### 8.3 要退回旧系统时

新系统上每一条黑名单的增加和移出、每一次类目准入改动，都能按飞书那四张表的列导出成表格。退回时贴回飞书，旧系统下一次 15:00 同步就接上。三处要另外处理，切换演练时一起练。

1. 旧系统的品牌只增不删，新系统里移出的品牌要在旧库里人工删（services/risk_gate.py:7-9）。
2. 旧系统的 ASIN 黑名单不从飞书读，要准备一个只加不改的补录脚本。
3. **新系统审过、和旧库结论不一样的，必须写回旧库的 catalog.products**，五列都写：audit_status、audit_reason、audit_detail、audited_at、audit_version。至少带两种：新系统判过、旧库是 rejected 的；新系统判不过、旧库是 approved 的。不写回去会整批误删：旧系统每天把“判拒、还在架”的直接写成删除（refdata/schema.sql:725-749；workflows/problem_scan.py:725-770），判拒的它从不重审（workflows/product_audit.py:240-256），每店上限现在又停着（workflows/problem_product_cleanup.py:70）。退回以后旧系统的第一次 13:00 那一串只算不交，把要删的逐条列出来，新系统期间上的架、改过审核结论的，一条都不许在里面。

退回包的全部内容和灌的次序见 [move.md](./move.md) 第 7 节。

---

## 9. 要所有者定的

要所有者定的事在 [../20-decide.md](../20-decide.md) 的“到那一步再问你”和“想改你原来规则的”两张表里，先按一种做法往下做的小事在 [../14-defaults.md](../14-defaults.md)，这里不另列。3.7 的第 2 条（“正在审核”不拉黑）和第 8 条（品牌先进“待过目”）在“想改你原来规则的”那张表里：所有者没说可以，就照旧系统做。
