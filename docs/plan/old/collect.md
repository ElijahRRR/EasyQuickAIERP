# 旧系统盘点：采集

这份写清旧采集器和旧运营里跟采集有关的每一样：接口、页面、工作流、表、业务规则，去新系统的哪里，出处在旧代码哪一行。

主要在第 3 步用。第 4、6、7、8 步各块接上采集时查第 6.5 节，第 10、11 步演练和切换时查第 6.7 节和第 8 节。新系统的做法见 [../07-collect.md](../07-collect.md)，表的准确样子见 [../schema.sql](../schema.sql)，和这里不一样的以它们为准。

出处这样读：`运 路径:行号` 是 WalmartAPI-Contral（main 52ac3d3），`采 路径:行号` 是 amazon-scraper-v4（main 8ee4bfb），`P164 路径:行号` 是 WalmartAPI-Contral 还没合并的 PR #164。标“建议值”的数字是盘点时提的，旧系统里没有。标“没核实”的，是仓库里查不到、或者没有到源码再看一遍的。

全文用到的四个词：
- **采集进程**：真正去打开亚马逊页面的程序，旧仓库的 `worker/`。
- **采集接口**：采集进程来领活、交结果的地方。新写，单独一个进程，单独一个数据库账号，只碰采集的表。
- **后台**：新系统的后台任务。
- **过渡读数**：切换前，新系统从旧采集器只读地抄采集结果，不自己采。

---

## 1. 做完能做什么

- 上传一份 ASIN 文件（最多 10 万个也行），或填关键词、卖家，几秒内看到批次号，进度条每 2 秒动一次。
- 点批次号，看这一批每个商品的结果：直接用了刚采过的、采到、资料不全（写明缺哪几样）、亚马逊上没有、打开的是别的规格、邮编不对、没采到（写明原因）。七个数加起来正好等于总数。
- 能停一批、接着采、取消、只重采没采到的。旧系统没有停止。
- 新订单要的价格最先采，不排在 10 万个商品后面。两个团队一起采，小的不用等大的。
- 页面没写运费、发货方式、库存数量时，显示“没读到”，不再替你填“免运费”“亚马逊发货”“999 件”。
- 一页能看到几台采集机在线、每分钟采多少、被拦多少、卡在哪。停了、堵了、写不进库，会报警。

---

## 2. 旧系统的每一样去哪

“切换前”= 切换当天必须能用。“以后”= 切换后再做，不影响店铺。“看用不用”= 仓库里没写在不在用，先当成在用，换之前照搬，见 [../14-defaults.md](../14-defaults.md)。没另写第几步的，都在第 3 步做。

### 2.1 旧运营侧的工作流和积木

| 旧的 | 它做什么 | 新系统里是什么 | 什么时候 | 出处 |
|---|---|---|---|---|
| `workflows/product_ingest.py` | 每小时 :50 把采集库的新数据搬到运营库 | 不要。一个数据库，结果直接写进去。切换前留一个“过渡读数”代替它，跑在采集接口的进程里，用采集接口的账号，切换后删 | 切换前（过渡版） | 运 registry/schedule.py:138-142 |
| `workflows/product_refresh.py` | 13:00 产品链第 3 步，把全部在卖商品重采一遍，再往下改价改库存 | 后台任务“每天例行采集”，每家店一批，`kind='daily'`。一家店采完就往下走，不等别的店 | 切换前 | 运 workflows/product_refresh.py:20-27,70-125,229-233；schedule.py:196-205 |
| `workflows/scrape_missing.py` | 手动给缺标题、缺类目的商品补采，按以前采过没有分七类 | 商品库筛选“缺标题／缺类目”加批量按钮“重新采集”。14 天冷却规则写在排队函数里 | 切换前（有筛选和重采就够） | 运 workflows/scrape_missing.py:88-142 |
| `workflows/brand_scrape.py` | 手动给缺品牌的黑名单 ASIN 补采，采完把品牌记进黑名单 | 后台任务 `fill_missing_brand`，归审核那一块（第 6 步，见 [review.md](./review.md)），用采集的 `collect.want`，批次 `kind='audit'`。采到的品牌进“待过目”，人点了才拦。推过一次的不再推 | 切换前 | 运 workflows/brand_scrape.py:1-40,97 |
| `workflows/product_query.py` | 拿 ASIN、UPC、关键词去查**沃尔玛**目录或某家店自己的目录，出 CSV | 不属于采集，归商品库的“去沃尔玛查一下”（第 6 步，见 [review.md](./review.md)）。本块只提供 ASIN 识别 | 以后 | 运 workflows/product_query.py:1-20 |
| `workflows/catalog_health.py` | 只读体检五段：资料齐不齐、类目锚、类目和沃尔玛类型的交叉、审核结论分布、类型拆分文件在不在 | A 段（标题、类目、类目编号、图各缺多少）变成“采集情况”页的一张小表。B、C、D、E 四段归类目和审核两块 | A 段以后 | 运 workflows/catalog_health.py:1-24 |
| `api/scraper.py` | 调旧采集器的 9 个函数，见 2.2 | 切换后整个不要。过渡读数只重写其中只读的 2 个 | 切换前（只读的 2 个） | 运 api/scraper.py:104-441 |
| `services/scrape_batches.py` | 失败原因分四档、批次台账、插队、失败明细 | 失败原因分档搬进采集模块（第 3.4 节）；台账由 `app.collect_batches` 代替；插队由“0 审单、1 人点的、2 例行”三档代替 | 切换前 | 运 services/scrape_batches.py:30-113,137-143,222-242 |
| `services/product_ingest.py` | 空值不盖旧值、什么算没采到、内容变了要重审、类目编号取最后一段 | 规则全部搬进“采集接口”的翻译函数（第 3.5 节） | 切换前 | 运 services/product_ingest.py:7-14,40-70,97-193,262-301 |
| `workflows/order_audit.py` 里采集的部分 | 按买家邮编推审单采集、等结果、取截图、认失败 | 审单块调本块的 `want(...)`，结果写完本块排“去机审”。规则见 3.7 | 切换前 | 运 workflows/order_audit.py:63-135,240-330,840,1034,1074 |
| `workflows/product_audit.py` 里采集的部分 | 12 小时内没采过的先补采再审，批次名 `audit_gap_*`，最多等 60 分钟 | 审核块调 `want(...)`，批次 `kind='audit'`，不等，采到了自动接着审 | 切换前 | 运 workflows/product_audit.py:40-48,1046-1060,1194-1234 |
| `workflows/list_new.py` 里采集的部分 | 上架前补采，批次名 `listing_gap_*` | 上架块调 `want(...)`，批次 `kind='upload'`，同上。选品采集也走它，`kind='selection'` | 切换前 | 运 workflows/list_new.py:51,535-593 |

本块没有专属的飞书表。`product_refresh` 读飞书的店铺凭证表来判断哪些店启用（运 workflows/product_refresh.py:20-27），新系统读 `app.shops`，归店铺那一块。

### 2.2 `api/scraper.py` 的 9 个函数

| 旧函数 | 它做什么 | 新系统 | 什么时候 |
|---|---|---|---|
| `submit_batch` | 传一批 ASIN，txt | `collect.create_batch` | 切换前 |
| `submit_json` | 传一批，每个 ASIN 带自己的邮编 | `collect.want`，传 (ASIN, 邮编) 对 | 切换前 |
| `screenshot_list` | 一批的截图清单 | 读 `app.collect_shots` | 切换前 |
| `fetch_screenshot` | 取一张图；409 是还没好，404 和 410 是不会再有 | 网页接口按登录人团队取图 | 切换前 |
| `prioritize` | 把一批提到最前 | 批次的 `lane`；人点“优先”只能提到第 1 档最前 | 切换前 |
| `batch_status` | 一批的进度 | 批次那一行的计数 | 切换前 |
| `batch_failures` | 一批的失败明细，最多 10 万条 | 查 `app.collect_log` | 切换前 |
| `export_incremental` | 按游标读全部新结果 | 过渡读数用，切换后删 | 切换前（临时） |
| `export_batch_records` | 读某一批的结果 | 过渡读数用，切换后删 | 切换前（临时） |

出处：运 api/scraper.py:104,157,222,266,296,334,352,380,441。

### 2.3 旧采集器的接口，73 条

**采集进程要用的（12 条，地址和字段照旧，见 6.2）**

| 旧接口 | 新系统 | 什么时候 | 出处 |
|---|---|---|---|
| `GET /api/tasks/pull` | 采集接口：领活 | 切换前 | 采 server/api/worker_queue.py:77；worker/engine.py:979 |
| `POST /api/tasks/release` | 采集接口：退回没做的 | 切换前 | 采 worker/engine.py:1016 |
| `POST /api/tasks/result` | 采集接口：交一条（批量失败时的退路） | 切换前 | 采 worker/engine.py:2339 |
| `POST /api/tasks/result/batch` | 采集接口：交一批 | 切换前 | 采 worker/engine.py:2309 |
| `POST /api/tasks/screenshot` | 采集接口：交截图 | 切换前 | 采 server/api/worker_queue.py:292 |
| `POST /api/tasks/screenshot/fail` | 采集接口：截图失败 | 切换前 | 采 server/api/worker_queue.py:345 |
| `GET /api/batches/{batch_name}/screenshots/progress` | 采集接口：截图进度。**少做它会丢截图**：截图程序把 404 当成“批次已删”，清掉本机没传的图 | 切换前 | 采 worker/screenshot.py:436-447 |
| `GET /api/progress` | 采集接口：一批采完没有。旧总览页也用它，新总览读批次计数 | 切换前 | 采 worker/engine.py:1172 |
| `POST /api/worker/sync` | 采集接口：每 30 秒心跳，带回设置、限速、要不要重启 | 切换前 | 采 server/api/fleet.py（api_worker_sync） |
| `GET /api/settings` | 采集接口：启动时取设置。网页的设置页另走一条，不带代理密码 | 切换前 | 采 worker/engine.py:889 |
| `POST /api/tasks/seller-result` | 采集接口：交卖家翻页结果 | 看用不用 | 采 server/api/sellers.py:196 |
| `POST /api/tasks/search-result` | 采集接口：交关键词结果 | 看用不用 | 采 server/api/searches.py:239 |

**批次和进度**

| 旧接口 | 新系统 | 什么时候 |
|---|---|---|
| `POST /api/upload` | 采集页“上传 ASIN”，后台分块排队 | 切换前 |
| `POST /api/batches` | `collect.want`（每个 ASIN 自己的邮编） | 切换前 |
| `GET /api/batches` | 采集页的批次列表 | 切换前 |
| `GET /api/batches/{batch_name}/status` | 批次那一行 | 切换前 |
| `POST /api/batches/{batch_id}/prioritize` | “优先采”按钮 | 切换前 |
| `POST /api/batches/{batch_name}/retry` | “重采没采到的”按钮 | 切换前 |
| `GET /api/batches/{batch_id}/failures` | 批次明细，按原因筛 | 切换前 |
| `POST /api/batches/{batch_name}/callback/retry` | 不要，见 2.8 | 不要 |
| `DELETE /api/batches/{batch_name}`、`POST /api/batches/delete-bulk` | 改成“取消”和“从列表隐藏”，记录不删 | 切换前 |

出处：采 server/api/batches.py:176-633（文件里的路由声明）。

**卖家、关键词、插件**

| 旧接口 | 新系统 | 什么时候 |
|---|---|---|
| `POST /api/upload-sellers` | 采集页“按卖家采” | 看用不用 |
| `GET /api/seller-batches/{batch_id}/progress` | 批次页，分“翻页”和“商品”两段进度 | 看用不用 |
| `GET /api/seller-batches/{batch_id}/discoveries` | 批次页“搜到的商品” | 看用不用 |
| `POST /api/search-batches` | 采集页“按关键词采” | 看用不用 |
| `GET /api/search-options` | 筛选项（配送、排序、站点、页数上限）写在接口说明里 | 看用不用 |
| `GET /api/search-batches/{batch_id}/progress` | 同卖家 | 看用不用 |
| `GET /api/search-batches/{batch_id}/discoveries` | 同卖家，多页号、名次、是不是广告 | 看用不用 |
| `GET /api/extension/ping` | 插件“测试连接”，只回版本、默认邮编、在线数 | 看用不用 |
| `POST /api/extension/collect` | 插件推 ASIN 和卖家；**同名批次是追加，不是报重名** | 看用不用 |
| `POST /api/extension/resolve-sellers` | 按 ASIN 反查采到过的卖家，查不到就不回，不猜 | 看用不用 |

出处：采 server/api/sellers.py:91-190；searches.py:67-236；extension.py:97-312。

**采集机和设置**

| 旧接口 | 新系统 | 什么时候 |
|---|---|---|
| `GET /api/workers` | “采集机”页 | 切换前 |
| `GET /api/coordinator` | 同一页顶部：总并发、总速度、已分出去多少 | 切换前 |
| `POST /api/workers/{worker_id}/restart` | “重启”按钮，30 秒内生效 | 切换前 |
| `DELETE /api/workers`、`DELETE /api/workers/{worker_id}` | 不用点。5 分钟没心跳自动变灰，30 天没来过自动删行 | 切换前 |
| `GET /api/worker/download` | 一台机器以上就要：下载装好启动脚本的采集包。只有一台就不要 | 看采集机数 |
| `PUT /api/settings` | “采集设置”，只有超级用户能改，每次改记一行 | 切换前 |
| `POST /api/settings/reset` | “恢复默认”按钮 | 以后 |
| `GET /api/schedules`、`POST /api/schedules`、`PUT /api/schedules/{sched_id}`、`DELETE /api/schedules/{sched_id}`、`POST /api/schedules/{sched_id}/run` | “定时采集”，存 `app.collect_plans` | 看用不用 |

出处：采 server/api/fleet.py:49-159；settings.py；schedules.py:87-267；worker_package.py。

**截图、结果、导出**

| 旧接口 | 新系统 | 什么时候 |
|---|---|---|
| `GET /api/screenshots` | 批次页“截图”栏 | 切换前 |
| `GET /api/screenshots/{batch_name}/{asin}` | 取图接口，查团队 | 切换前 |
| 静态目录 `/static/screenshots/...` | 不要。看图必须先登录、过团队检查 | 不要 |
| `GET /api/results` | 商品库列表 | 切换前 |
| `GET /api/results/{asin}` | 商品详情 | 切换前 |
| `GET /api/changes/stats` | 不要，见 2.8 | 不要 |
| `POST /api/results/delete-by-file`、`DELETE /api/results` | 改成“从我的商品库移出”，共用资料不删 | 以后 |
| `GET /api/export/fields` | 导出选列，45 个中文表头照搬 | 切换前 |
| `GET /api/export/all` | 商品库导出 | 切换前 |
| `GET /api/export/{batch_name}` | 按批次导出，多 8 列本批状态 | 切换前 |
| `GET /api/export/{batch_name}/screenshots` | 一批截图打成 ZIP | 以后 |
| `GET /api/export/incremental`、`GET /api/export/batch/{batch_name}/records` | 过渡读数用旧采集器这两条；新系统自己不提供 | 切换后不要 |

出处：采 server/api/screenshots.py；results.py:161-359；export.py:74-456（表头 采 common/config.py:237-287；8 列 export.py 的 `BATCH_STATUS_EXPORT_HEADERS`）；export_incremental.py。

**同步和诊断**

| 旧接口 | 新系统 | 什么时候 |
|---|---|---|
| `GET /api/v1/sync/records`、`GET /api/v1/sync/status`、`GET /api/v1/sync/counts`、`POST /api/v1/sync/ack`、`POST /api/v1/sync/ack-prune` | 不要。只为两个库对齐 | 不要 |
| `GET /api/diagnostic` | “采集情况”页 | 切换前 |
| `GET /api/_debug/lock-stats`、`POST /api/_debug/lock-stats/reset`、`GET /api/_debug/event-stream` | 不要。旧库只有一把写锁才需要它 | 不要 |
| `DELETE /api/database` | 不要。不给任何人一键清库 | 不要 |

出处：采 server/api/sync.py；debug.py:1-60。

### 2.4 旧采集器的 5 个网页和页面上的动作

| 旧页面 | 页面动作 | 新系统 | 什么时候 |
|---|---|---|---|
| `GET /` 总览（dashboard.html） | 看总数、完成、失败、进度、在线机器、最近批次 | “采集情况”页 | 切换前 |
| `GET /tasks`（tasks.html） | 上传 ASIN 文件（批次名、邮编、截图开关、自动采变体开关） | 采集页“上传 ASIN” | 切换前；自动采变体看用不用 |
| 同上 | 上传卖家文件（采集深度、截图） | 采集页“按卖家采” | 看用不用 |
| 同上 | 关键词表单（价格区间、配送方式、排序、页数、站点、邮编、深度、高级筛选 rh、留不留广告、截图） | 采集页“按关键词采” | 看用不用 |
| 同上 | 看失败原因、优先采、重试失败、删除、勾选批量删除 | 批次行上的按钮 | 切换前 |
| `GET /results`（results.html） | 按批次筛、多行搜索、翻页、看截图、看详情 | 商品库 | 切换前 |
| 同上 | 导出弹窗：格式、范围、选列、全选、全不选、仅价格库存 | 商品库导出 | 切换前 |
| 同上 | 勾选删除、按文件删除、清空数据 | 移出自己的商品库；不能清空 | 以后；清空不要 |
| `GET /workers`（workers.html） | 看每台指标、重启、移除、清离线、下载采集包 | “采集机”页 | 切换前 |
| `GET /settings`（settings.html） | 21 个参数加一个代理模式：邮编、重试次数、超时、会话轮换、截图并发 2 项、代理地址、全局并发和速度、单机速度和并发 4 项、调速 8 项 | “采集设置”，只露常用的 6 项（默认邮编、代理、总并发、总速度、单机并发、截图并发），其余放“高级” | 切换前 |
| 同上 | 管理口令保存和清除 | 不要，用登录权限 | 不要 |
| 同上 | 定时采集：新建、开关、立即执行、删除 | “定时采集” | 看用不用 |

出处：采 server/templates/tasks.html:16-184,202-261；results.html:14-143；settings.html:18-171,232-311,444-454；workers.html:61-189；server/api/pages.py。

### 2.5 浏览器插件（`extension/`，v1.1.0）

| 动作 | 新系统 | 什么时候 |
|---|---|---|
| 列表页：采集本页并推送 | 插件照搬，换地址和登录方式 | 看用不用 |
| 列表页：自动翻页，一页一推，每页隔 2.5 秒，可停止 | 照搬 | 看用不用 |
| 卖家页：采集该卖家全部商品 | 照搬，交给采集进程翻 | 看用不用 |
| 详情页：加入待采队列、勾选“同时采整店”、提交、清空 | 照搬，仍建两个批次（商品、卖家分开） | 看用不用 |
| 选项页：地址、口令、邮编、深度、页数、间隔、截图、留不留广告、授权、测试连接、保存 | 口令换成每人自己的插件口令，能作废 | 看用不用 |

出处：采 extension/README.md；extension/src/background.js:38；extension/src/page.js:41；server/api/extension.py:97-103。

### 2.6 采集进程的能力（`run_worker.py`、`worker/`、`common/`）

| 旧文件 | 它做什么 | 新系统 | 什么时候 |
|---|---|---|---|
| `worker/engine.py` | 领活、打开页面、判断结果、重试、交结果、心跳、自动重启 | 整个文件照搬，只补 2 处漏了口令的请求（6.1） | 切换前 |
| `worker/parser.py` | 解析页面，两套解析器互为备用 | 整个文件照搬，只加“这几样是补的”记号 | 切换前 |
| `worker/session.py` | 开会话、设邮编、验证码识别 | 照搬 | 切换前 |
| `worker/adaptive.py`、`worker/metrics.py` | 自动加减并发、统计指标 | 照搬 | 切换前 |
| `worker/proxy.py` | 每次请求换出口 IP | 照搬 | 切换前 |
| `worker/ziputil.py` | 看页面上的邮编对不对 | 照搬 | 切换前 |
| `worker/screenshot.py` | 把保存的页面离线截成图 | 照搬 | 切换前 |
| `common/slowhash.py` | 算内容指纹 | 照搬 | 切换前 |
| `common/core/completeness.py`、`error_types.py`、`retry.py`、`textclean.py`、`zipcode.py`、`idents.py`、`timeutil.py`、`searchurl.py`、`common/config.py`、`common/models.py` | 小规则和参数 | 照搬 | 切换前 |
| `common/core/asindata.py`、`coerce.py`、`results_sort.py`、`lockmeter.py`、`dbtables.py`、`common/database.py`、`common/dbfactory.py`、`common/pgdb/` | 旧库读写 | 不搬代码，规则按新表重写 | 切换前 |
| `server/app.py` 的 5 个循环和并发分配 | 转发事件、回收超时和自动重试、检测批次完成、发完成回调、定时采集；按健康程度分并发 | 变成领活时顺手做，加 3 个后台任务（第 5 节） | 切换前 |
| `run_server.py`、`deploy/server.service`、`deploy/setup.sh`、`deploy/clear_asin_changes.sql`、`tools/consume_batch.py`、`tools/desc_glue_check.py`、`tools/preflight.py`、`tools/smoke_local.py` | 起服务、装机、清表、冒烟工具 | 不要。新系统自己的启动方式 | 不要 |

启动参数照旧：`--server`、`--worker-id`、`--concurrency`、`--zip-code`、`--no-screenshot`、`--api-key`、`--auto-restart-hours`（采 worker/engine.py:2754-2763）。

### 2.7 旧的数据表

| 旧表或文件 | 新系统 |
|---|---|
| 采集器 `batches` | `app.collect_batches` |
| 采集器 `batch_asins` | `app.collect_queue`（没采完的）加 `app.collect_log`（采完的） |
| 采集器 `tasks` | `app.collect_queue`、`app.collect_searches` |
| 采集器 `asin_data` | `shared.products`、`shared.product_details`、`shared.product_offers`、`shared.product_signals` |
| 采集器 `asin_changes` | 不要 |
| 采集器 `screenshots` | `app.collect_shots` |
| 采集器 `seller_discoveries`、`search_discoveries` | `app.collect_found` |
| 采集器 `scrape_events`、`scrape_outbox`、`scrape_outbox_dead`、`sync_meta` | 不要。`shared.offer_obs` 就是历史，写不进去的在 `shared.collect_rejects`。旧的 `scrape_outbox_dead` 搬之前逐条看一眼，能救的救，见 [move.md](./move.md) 第 2.10 节 |
| 采集器 `runtime_settings.json`、`data/schedules/` | `shared.collect_settings`、`app.collect_plans` |
| 运营 `ops.scrape_batches`、`ops.scrape_failures`、视图 `ops.v_scrape_failure_stats` | `app.collect_batches`、`app.collect_log`、“采集情况”页的原因排行 |
| 运营 `ops.audit_scrape` | `app.collect_queue` 加 `app.collect_log`；72 小时封顶由审单块按订单算 |
| 运营 `ops.cursors` 里 `product_ingest`、`product_ingest:last_run` | 切换后不要 |
| 运营 `ops.dedupe` 里 `cleanup:brand_scrape`、`cleanup:brand_asin` | 两个都归审核块，进 `shared.notice_marks` |
| 运营 `catalog.products`、`catalog.snapshots`、视图 `catalog.latest_snapshot` | `shared.products` 等四张表、`shared.offer_obs` |

出处：采 common/pgdb/schema.py:96-305；运 refdata/schema.sql:14-80,1236-1326,1372,1674。

### 2.8 不要的，为什么

| 不要的 | 为什么 |
|---|---|
| 每小时搬运、游标、确认、发件箱、同步接口 5 条 | 只为两个数据库对齐。现在一个库 |
| 变动检测 `asin_changes` | 旧系统自己默认关掉了（采 common/config.py:77-80），没有程序在用。“比上次涨了多少”由 `product_offers.up_cents` 和 `offer_obs` 给 |
| 批次完成回调（5 次重发，间隔 30 秒、5 分钟、30 分钟、2 小时） | 是给外部系统用的（采 server/app.py:990-992）。新系统在同一个事务里排下一件事 |
| 一键清库、清空数据、删除历史 | 共用资料一个团队不能删。团队只能移出自己的列表 |
| 公开的截图目录 | 买家邮编的截图不能不登录就看到 |
| 管理口令 | 换成登录和权限 |
| 两种数据库后端、锁统计、预写日志清理 | 只剩一种数据库 |
| 采集和业务共用的“批次名” | 名字会重、会带路径字符。人看批次号，程序用编号 |

---

## 3. 必须照搬的业务规则

### 3.1 解析器和被拦识别：现在以哪个为准

**结论：以旧采集器 main（8ee4bfb）为准，它和 2026-10-27 的美国站部署版 98d4190 逐字一样。**

| 改动 | 状态（2026-12-30 用 GitHub 接口查的） | 对我们意味着什么 |
|---|---|---|
| PR #26（98d4190） | 已合并，美国站部署版 | 现在线上的真实行为 |
| PR #27（c33681a） | 2026-12-17 合并，约 1 个半小时后被 PR #28 整个退回 | **不能抄**。它把建会话判严、质询页走被封分支、强制换会话，采集从稳态 1,300 到 1,400 个/分钟降到 1,150 到 1,200，冷启动从 3 分钟变约 16 分钟（数字出自 PR #29 的说明，同一批 7,570 个 ASIN；没有自己跑过） |
| PR #28（8ee4bfb） | 已合并，写明退回后代码和 98d4190 完全一致 | 现在的 main |
| PR #29（a99a5c8） | **草稿，没合并，没有真流量的验证记录** | 重做 #27。质询页只贴标签、不改流程；图书缺货页认成不可售；另有第二个提交改了并发计算、冷启动预热、关停退回任务 |
| PR #23（dddcf5b） | 草稿。所有者 2026-10-14 定：不合进 main，那个分支就是加拿大站版本 | 第一版不搬 |

所以现在的 main 有四个已知缺口，搬的时候要知道，不要当成我们搬坏了：
1. 亚马逊的“Continue shopping”人机页和 202 质询页，main 认不出来，记成“标题为空”（`parse_error`），也不算进被拦比例。
2. 图书缺货页读不到价格、库存、品牌，每轮都失败，写“核心字段全部缺失”。
3. 首页返回 202 也当会话建好了（采 worker/session.py:113 只看是不是 300 以上）。
4. 设邮编返回 200 但不是 JSON，也当成功（采 worker/session.py:202-213）。3 和 4 是故意宽松，#27 就是改严了这两处才变慢。

**怎么判断要不要跟 PR #29**：
- 判断标准三条都要满足：① PR 合进 main；② 有一台机器在真流量上跑过至少 20 分钟，和旧代码同一批商品比，稳态速度不低于旧代码的 95%，冷启动不超过 5 分钟（建议值）；③ 没有新增的失败类型大面积出现。
- 满足后整个文件覆盖过来，重跑全部解析测试。不满足就用 main。**不许只抄 #29 的一部分。**
- 不管跟不跟，新系统都把“标题为空”“核心字段全部缺失”当成**还能再试**。旧运营侧把 `parse_error` 当终局（运 services/scrape_batches.py:49-74），审单会直接建议拒绝。main 上被拦的页也叫 `parse_error`，这会把被拦当成商品没有。这一条故意和旧系统不同。
- 解析器冻结日：切换前 14 天。冻结后旧采集器再修解析器，两边必须同一天跟。

### 3.2 没采到时旧解析器会替你填的值，全部

行号是 `采 worker/parser.py`，斜杠前后是两套解析器各自的位置。

| 哪一样 | 旧解析器没找到时填 | 位置 | 新系统怎么存 |
|---|---|---|---|
| 运费 | “FREE”，即 0 元 | 1114 / 3250 | 空，`guessed` 写 `ship`，成本也就是空 |
| 运费，页面写“会员免运费” | “FREE” | 1084-1085 / 3227-3228 | 先存空，`guessed` 写 `ship_prime`。下单账号是会员就改成 0，等所有者说一句（[../README.md](../README.md)“要你说一句”那张表） |
| 发货方式 | “FBA” | 1200 / 3294 | 空，`guessed` 写 `channel` |
| 发货方式，右栏任何地方出现 prime 或 amazon.com | “FBA” | 1196-1197 / 3290-3291 | 空，`guessed` 写 `channel`。这不是“发货方”那一格写的 |
| 发货方式，其他卖家报价里没有“发货方” | “FBM” | 2397 | 空，`guessed` 写 `channel` |
| 库存数量 | 999 | 1224 / 3313；其他卖家报价 worker/engine.py:1217,1268 | 数量空，`stock_state='in_stock'`，意思是“有货，几件不知道” |
| 库存数量，写着 only 但没有数字 | 999 | 1207 / 3301 | 同上 |
| 库存数量，取自数量下拉框的最大值 | 那个最大值 | 1212-1221 / 3305-3310 | 数字留着，`guessed` 写 `stock_limit`。它是一次最多买几件，不是库存 |
| 库存状态，“加购物车才看到价格”的页 | “In Stock” | 501 / 1708 | 空，`guessed` 写 `state` |
| 库存状态，备用解析器的普通页 | “In Stock” | 无 / 1722 | 空，`guessed` 写 `state` |
| 库存状态，有加购按钮就算有货；只有心愿单按钮就算不可售 | 推断 | 2205-2213 | 照用，页面上有凭据 |
| 购买框价格 | 等于现价 | 510 / 1717 | 不单存。运营侧没有程序用它判断（grep 运 services、workflows，只有注释提到） |
| 库存数量，404、没有购买框、不可售 | “0” | 480,490,2452 | 404：空。没有购买框、不可售、缺货：0，并写明 `stock_state` |
| 是不是定制品 | “No” | 1337,2445 | 没写就不存这一项。只有明确 Yes 才拦，方向不变（运 registry/resources.py:97-105） |
| 父体 ASIN | 自己 | 2461 | 等于自己又没有同款列表，就不存 |
| 品相 | N/A 同时表示“全新”和“没读到” | 1969-2033 | 存空，页面显示“没写”。不许显示“全新”（运 registry/resources.py:107-131） |
| 站点 | 恒为 US | 2433-2482 | 用任务的站点，不用解析器给的 |
| 币种 | 导出时补 USD | 采 server/api/export_incremental.py:94-96 | 第一版只有美国站，表里都是美分 |

**“有货，几件不知道”和“有没有货也没采到”是两件事。** 前一种是数量空、`stock_state='in_stock'`，往沃尔玛写库存时写这家店的“最大库存”，没设就写 10。后一种是数量空、`stock_state` 也空，才写 0。旧采集器把前一种填成 999，所以旧换算函数遇到空就写 0（运 services/store_limits.py:127-153）从来没出过事；新系统照抄它，第一次改库存就会把一大批有货的商品清零。改价改库存、上架共用同一个换算函数，见 6.5。

做法：解析器的原输出一个字不改，只在每个补值的地方往结果里多放一个 `_guessed` 列表。采集接口翻译时看到记号就存空。这样还能用旧的全部测试逐字比。

**先数，再算过关**：用录下的页面和第 6.7 节的真流量小批（至少 1,500 个），数每个记号占多少。运费记号超过 5% 就抽 100 页人眼看：页面真写了免运费、只是解析器没认出来的，那种写法不打记号，直到低于 5%（建议值）。改的始终只是打不打记号，不改解析结果。不先数就切换，可能一大批商品突然“没有成本”，改价停掉。

过渡读数那一段拿不到记号，因为旧采集器不给。那段时间和旧系统同一个口径：FREE 当 0，没写发货方式当亚马逊发货，999 存成“有货、数量空”。新采集器接手的那一遍起改由它给记号，前后口径会变一次，页面上要写明。

### 3.3 打开页面时的规则

| 规则 | 出处 |
|---|---|
| 单个请求超时 15 秒，本机最多试 3 次 | 采 common/config.py:100-101 |
| 404 是亚马逊亲口说没有：算采完，结果是“没有了”，不重试、不换 IP，标题品牌类目一个都不交（交了会把旧资料抹掉） | 采 worker/engine.py:107-116,1344-1384,1485-1522 |
| 403、503、验证码：先试着识别验证码；不行就换会话，立刻上报被拦，本机不再试 | 采 worker/engine.py:1460-1483 |
| 超时、断网：等 2 秒再试，不换 IP | 采 worker/engine.py:1452 |
| 切不了邮编：这个任务直接放弃，回去重排 | 采 worker/engine.py:1424-1429 |
| 页面显示的邮编不是要的：同一会话重设最多 2 次，再换会话 | 采 common/config.py:118；worker/engine.py:1644-1670 |
| 页面没显示邮编：宽松放行，但记成“没核对过” | 采 worker/ziputil.py；worker/engine.py:75-147 |
| 打开的是同款的别的规格：**只试 1 次，不换会话，不重试**。曾经换会话重试，把代理的连接限额打爆，全部采集停摆 | 采 worker/engine.py:1585-1607；common/core/retry.py；运 services/scrape_batches.py:52-69 |
| 价格不是美元：换会话重试 | 采 worker/engine.py:1609-1620 |
| 现价、购买框价、库存状态、品牌全都没有：重试 | 采 worker/engine.py:1622-1637 |
| 没有购买框（No Featured Offer）：再请求一次“其他卖家报价”补价格 | 采 worker/engine.py:1217-1274,1681-1692 |
| 亚马逊发货、有价有货却没有到货日期：是被降级的页，最多重采 2 次，还没有就接受 | 采 common/config.py:123；worker/engine.py:1191-1208,1694-1710 |
| 到货天数取页面上最快的日期，含会员专享 | 采 worker/parser.py:1246-1264 |
| 到货天数是按日期减今天算的，页面日期刚过会被当成明年，出现 363、364 天。超过 60 天当没读到（60 是建议值） | 采 worker/parser.py 的 `_delivery_raw_to_days` 及其注释 |
| 每个会话用 1,000 次轮换；同时建会话最多 3 个，因为代理大约每秒只让建 5 条连接 | 采 common/config.py:103-106 |
| 必须用 HTTP/1.1，不能让它自动升到 HTTP/2 | 采 worker/session.py 的 `initialize` 注释 |
| 认不得的任务类型要判失败，不能当 ASIN 去采 | 采 worker/engine.py:745-768 |
| 卖家最多翻 75 页；404 是没有更多页；一页都没成才算失败，翻到一半断了按已翻的交 | 采 worker/engine.py:1775,1904-1931 |
| 关键词 1 到 20 页，默认 7；词长最多 200；默认丢掉广告位；留页号和页内名次，丢广告后名次会空档，是对的 | 采 common/core/searchurl.py:76-77,156；common/pgdb/schema.py 的 search_discoveries 注释 |
| 配送筛选的编号只有 amazon.com 有，其他站点没有对照就不猜 | 采 common/core/searchurl.py:90-97 |

### 3.4 失败原因怎么分，还试不试

采集进程交回来 12 种原因。新系统分成 `outcome` 加 `reason`，**原因原样存，不翻成一句笼统的话**。旧系统踩过：一条 `parse_failed` 底下可能是断网、超时、解析不出，拿它决定要不要再采，两头都错（运 workflows/order_audit.py:117-121）。

| 旧原因 | 新 outcome | 还试吗 | 和旧系统的区别 |
|---|---|---|---|
| network、timeout、blocked、captcha、zip_switch_failed、zip_not_effective、session_not_ready | failed | 3 次一轮，隔 5 分钟，共 3 轮，9 次封顶 | 旧的每轮间隔默认已从 5 分钟改成 1 分钟（采 server/app.py:92，提交 c669906），线上以配置文件为准，没核实 |
| parse_error（标题为空、核心字段全缺） | failed | 同上 9 次 | 旧运营侧当终局 |
| server_reject（页面是空壳） | failed | 同上 9 次 | 同上 |
| unknown | failed | 同上 9 次，另存原文 | 一样 |
| variant_offset | variant | 1 次。补采缺资料的，14 天后才许再排；**在卖的每天例行照采，不受 14 天限制** | 一样（运 workflows/scrape_missing.py:88-93；例行全推见 workflows/product_refresh.py:20-27） |
| 404 | gone | 不试。14 天的规则同上一行；人点名重采不受限 | 一样 |
| 邮编不对（zip_verify=mismatch） | wrong_zip | 同上 9 次。**只记历史，不改当前价** | 旧审单直接判废（运 services/order_audit.py:584-617） |
| discover_failed | 搜索失败 | 3 次 | 一样 |
| 页面开了，该有的没有（价格、运费、库存、发货方式、图片缺一样） | partial | 不自动试。审单要的由审单块重排 | 旧系统算“完成”，所以数字对不上 |

一次算多少个请求：被拦的 1 次算 1 个；其他失败采集进程在本机再试 3 次，所以 9 次最多 27 个请求。

页面明确写着缺货、不可售、没有购买框，算“采到”，不算资料不全。只有该有价格却没读到，才算资料不全。判“真有标题和品牌就不算空壳”照旧（采 common/core/asindata.py:32-46）。

### 3.5 写进库的规则

| 规则 | 出处 |
|---|---|
| **没采到是空，不是 0。** 库存 0 是真缺货，运费 0 是确认免运费，空是没读到 | 运 services/product_ingest.py:146-193；采 server/api/export_incremental.py:143-213 |
| 没采成（不是 ok、partial）只记历史，不动标题、品牌、类目 | 运 services/product_ingest.py:7-14 |
| 空值不盖旧值。空列表也是没采到，不是“没有类目” | 同上；采 server/api/export_incremental.py:228-238 |
| 占位词一律当空：空串、n/a、none、null、横杠（不分大小写） | 运 services/product_ingest.py:97；采 server/api/export_incremental.py:103 |
| 类目用编号链的最后一段，不用类目名字（名字会漂）。旧链从粗到细，新表 `category_ids` 从细到粗，写进去要倒过来 | 运 services/product_ingest.py:100-135 |
| 类目编号变了不触发重审（它不进指纹） | 运 services/product_ingest.py:118；采 common/slowhash.py |
| 首图就是主图 | 运 services/product_ingest.py:138 |
| 内容变了（旧系统看的是 21 项的内容指纹），**只有“通过”的商品翻回待审**。被拒的不因为内容变了自动重审。这次没算出指纹不触发。这是旧系统的做法，新系统看哪几样、判拒的怎么办，见 6.5 | 运 services/product_ingest.py:61-70 |
| 指纹有两个：重审指纹 7 项（标题、品牌、商品类型、根类目、类目路径、五点、变体属性）；内容指纹再加 14 项 | 采 common/slowhash.py:97-123 |
| 指纹不看：排名、同款列表、评分评论、卖家、价格库存、EAN、采集参数 | 采 common/slowhash.py（“有意排除的字段”） |
| 页面缺了面包屑、详情表、主图集任何一块（完整度不是 15），这次的指纹不拿来判断重审。好页、坏页、好页来回会误触发两次 | 采 common/core/completeness.py:9-23,71-81 |
| 多值字段按换行切，不按逗号切：老图片地址里有逗号 | 采 server/api/export_incremental.py:123-140 |
| 库存、天数只认整数。3.7 当没读到，不截成 3 | 采 server/api/export_incremental.py:161-181 |
| 文本里的空字符要先去掉，否则整批写不进 | 采 common/pgdb/relay.py:521-557 |
| 采集时间带时区的照收，不带的按 UTC 或东八区分开认；认不出用收到的时间 | 采 common/pgdb/relay.py:230-268 |
| 全新的商品，进来时记一条事件 | 运 services/product_ingest.py:262-272 |
| 评分和评论数选品要用（权重 0.6 和 0.4），不能丢 | 运 services/product_pool.py:26-27；services/product_score.py:75 |
| 同款列表算变体组大小要用，不能丢 | 运 services/variant_group.py:7,20 |
| 排名原文像“#16,324 in Kitchen & Dining #341 in Food Container Sets”，只取第一段：大类排第几、是哪个大类。后面的是小类。没有就空，不写 0。判断过季要每天的排名 | P164 services/season.py:106,180-186 |

### 3.6 名单和邮编

| 规则 | 出处 |
|---|---|
| ASIN 形状是 B 加 9 位大写字母或数字，先去空格、转大写 | 采 common/core/idents.py:54；server/app.py:1074-1078 |
| 新表 `shared.products` 允许任意 10 位（书的 10 位编号能存）。**采集入口仍按 B 开头收**，书的编号等 PR #29 的图书页处理进来再放开 | [../schema.sql](../schema.sql) |
| 文件收 xlsx、csv、txt，上限 50 MB。整张表每个格子都找 ASIN | 采 server/app.py:960,1323-1366 |
| 邮编 5 位；9 位取前 5 位；表格吃掉的前导 0 补回来；`90001.0` 认成 90001 | 采 server/app.py:1081-1102 |
| 同一批里同一个 ASIN 写了两个邮编：明说，不静默取第一个。新系统允许一批里有两个邮编，各采一次 | 采 server/api/batches.py（conflicting_zip_for_asin） |
| 默认邮编 10001 | 采 common/config.py:98 |
| 卖家编号：A 加 12 到 14 位；也从网址的 `me=`、`seller=` 里取 | 采 server/api/sellers.py:62-63 |
| 亚马逊自营店不整店采 | 采 extension/README.md；extension/src/page.js:41 |
| 关键词去重不分大小写 | 采 server/api/searches.py:107-116 |
| 自动采变体：一族新增超过 10 个就整族跳过；沿用本批邮编 | 采 common/config.py:132；common/pgdb/media.py:141-155 |
| 插件一次最多 2,000 个 ASIN、50 个卖家、反查 500 个 | 采 server/api/extension.py:97-103 |

### 3.7 每天例行和审单

| 规则 | 出处 |
|---|---|
| 每天 13:00 把全部在卖的重采一遍，再改价改库存 | 运 registry/schedule.py:196-205 |
| 采哪些：沃尔玛那边是已发布、没有消失、店铺启用、店铺状态正常。店铺没有绩效记录的当正常 | 运 workflows/product_refresh.py:20-27,83-100 |
| 店铺名单读不到时不剔除，但要大声说 | 同上 |
| 同一个 ASIN 在几家店只采一次 | 运 workflows/product_refresh.py:70 |
| 按货源 ASIN 采，不是拿 SKU 当 ASIN | 运 workflows/product_refresh.py:79-88 |
| 没采完不拦后面的，但要说清差多少 | 运 workflows/product_refresh.py:229-233 |
| **审单要的必须是这一单进来以后、为它自己采的。** 别人碰巧采过同一个邮编也不借用。2026-10-17 出过事：借了 35 分钟前的价，截图对不上 | 运 workflows/order_audit.py:63-73,240-248 |
| 同一小时内同一个商品同一个邮编的几单，共用一次采集 | 运 workflows/order_audit.py:70-71 |
| 超过 24 小时的价格当没有 | 运 workflows/order_audit.py:74-75 |
| 什么要重采：没有结果、没采成、缺发货方式或到货天数、缺运费。钓鱼单、标题不符不重采 | 运 workflows/order_audit.py:76-78 |
| 同一个组合第一次要起超过 72 小时还没有，就不再推。24 小时没推过又来新单，重新算 | 运 workflows/order_audit.py:126-129,265-292 |
| 截图和价格必须来自同一次打开的页面。截图不挡审单结论，没有就先出结论 | 运 workflows/order_audit.py:132-135 |
| 审单、产品链、审核补采、上架补采都插队；手工补采、品牌补采不插队，因为没有谁在等。全都插队等于谁都没插队。新系统分三档：审单第 0 档；人点的、审核补采、上架补采第 1 档；每天例行、品牌补采第 2 档 | 运 services/scrape_batches.py:87-113 |

### 3.8 采集机

| 规则 | 出处 |
|---|---|
| 一个采集进程每分钟最多约 474 个，卡在解析吃满一个核。加并发没用，要多开进程。单进程并发 32 就够 | 采 README.md:1317-1345 |
| 心跳 30 秒一次；60 秒没来算离线；120 秒没来，它手里的活收回 | 采 server/app.py:472-492；server/api/fleet.py:78,137 |
| 总并发按健康程度分给各进程：成功率 ×（1 减 5 倍被拦比例），最低 0.1 | 采 server/app.py:914-944 |
| 自动加减并发：成功率 95% 以上才加，85% 以下减，被拦超过 5% 减，每 3 秒看一次 | 采 common/config.py:98-156 |
| 领到审单任务时，采集进程会把手里的普通任务全退回。所以只有审单能标优先 | 采 worker/engine.py:614-635 |
| 每次至少领 5 个，本机最多存 64 个；没活时最多隔 5 秒再问 | 采 worker/engine.py:598-648 |

### 3.9 截图

- 用保存下来的页面离线截，不再打开亚马逊，不走代理。窗口 1280×1300，单张最多 45 秒，空白图（小于 10 KB 又没内容）最多重来 3 次，单张上限 10 MB（采 worker/screenshot.py:200-226,268；server/api/worker_queue.py:326）。
- 404 的商品也有一张占位图（采 worker/engine.py 的 `_build_missing_product_html`）。
- 采集进程按“批次名加 ASIN”存页面和传图（采 worker/engine.py:2663-2668；worker/screenshot.py:350）。新系统一批里同一个 ASIN 可能有两个邮编，**两张图会互相盖掉**。所以发给采集进程的批次名必须带邮编，见 6.2。
- 任务失败了，它那张图永远不会有。判断一批完成时，任务没采到的截图要同时标成没有，否则这批永远完不成（采 server/app.py:632-655）。

---

## 4. 表

### 4.1 直接用 schema.sql 的

`shared.products`、`shared.product_details`、`shared.default_zips`、`shared.product_offers`、`shared.offer_obs`、`shared.collect_rejects`、`shared.offer_touched`、`shared.rank_roots`、`app.collect_batches`、`app.collect_queue`、`app.collect_log`、`app.collect_searches`。4.3 里的 `shared.product_signals`、`app.collect_shots`、`app.collect_found` 也已经建在里面。

批次上五个数的意思：`n_got` = ok；`n_partial` = partial；`n_missing` = gone；`n_failed` = variant、wrong_zip、failed；`n_reused` = reused。五个加起来等于 `n_total` 才算完。页面要分六种原因时去数 `collect_log`，不加列。

### 4.2 schema.sql 后来补的列

| 表 | 加什么 | 为什么 | 现在 |
|---|---|---|---|
| `app.collect_batches` | `no`（给人看的批次号，`C20270103-01`，带年份，团队内不重复） | 不带年份，第二年会重 | 已补 |
| 同上 | `zip`、`needs_shot`、`expand_variants`（0 不补，1 要补，2 补过了） | 上传、卖家、关键词表单上的选择 | 已补 |
| 同上 | `with_detail`（搜到以后要不要再采详情） | 卖家、关键词表单上的“采集深度” | 已补 |
| 同上 | `source_file`、`filled_rows`、`bad_rows` | 10 万行名单分块排队，断了从 `filled_rows` 接着排 | 已补 |
| 同上 | `bad_sample`（前 100 个认不出的） | 告诉人是哪几行认不出 | 已补 |
| 同上 | `hidden_at` | 从列表隐藏，不删 | 已补 |
| 同上 | `bumped_at` | 点了“优先采”的时间，本团队第 1 档里先领它 | 已补 |
| 同上 | `kind` 多两个取值：`audit`（商品审核补采、品牌补采）、`selection`（选品） | `review` 只给待审订单。混在一起，优先级和“采完叫谁”就分不清 | 已补 |
| `app.collect_searches` | `pages_done`、`truncated`；`state` 多一个 `queuing` | 到 75 页或 20 页被截断要告诉人。`queuing` 是“搜完了，搜到的还没排进队”，这时批次不能收尾 | 已补 |
| `app.collect_queue` 和 `app.collect_searches` | 两张表的 `id` 用同一个发号器 `shared.collect_job_ids` | 采集进程把两种任务的失败都交到同一个地址，只带编号（采 worker/engine.py:1904-1917）。编号重了会动错行 | 已补 |
| `app.collect_found` | `image`（列表页上的小图） | “搜到的商品”还没采详情时，靠它认货。旧表有这一列（采 common/pgdb/schema.py 的 search_discoveries） | 已补 |
| `shared.product_details` | `manufacturer`、`category_path`、`category_ids`（从最细到最粗） | 审核按它们查：很多品牌写 Generic，真牌子在制造商里；禁一个大类要能带上它下面的全部 | 已补 |
| `shared.offer_obs` | `rank`、`rank_root`（大类的名字在 `shared.rank_roots`） | 当天这个商品在哪个大类排第几。过季、季节、补货方向每天要用，见 [listing.md](./listing.md) 第 4.8 节。没有排名就空，不写 0。采集接口每次写报价时一起写，**第 3 步就要开始存，历史补不回来** | 已补 |
| `shared.product_offers` | 不加列。`guessed` 里允许的词：ship、ship_prime、channel、state、stock_limit | 见 3.2 | |

schema.sql 里采集接口的账号**不能往 `collect_queue` 加行，也不能改 `n_total`**。所以搜到的商品和自动补的变体，都由采集接口交给后台去排，接口自己不排。4.3 的表里，采集接口只要 `product_signals`、`collect_shots`、`collect_found`、`collectors`、`collect_minutes` 的写权限，设置和口令只读；设置里只有 `old_export_cursor` 那一行能改。

`shared.product_details.specs` 里要有：型号、部件号、原产地、定制与否、UPC 列表、包装尺寸重量、商品尺寸重量、上架时间、副标题、商品类型、根类目、父体、同款列表、变体属性、内容指纹版本号。少一个，下游就少一个（3.5 末尾几行）。制造商、类目编号链、完整类目路径不放在这里，是 4.2 写的三个单独的列。

### 4.3 新增的表

前三张已经建在 schema.sql 里，后五张第 3 步建，名字以 [../03-database.md](../03-database.md) 第九节为准。

| 表 | 一行是什么 | 主要的列 | 谁写 | 留多久 | 和哪张表相连 |
|---|---|---|---|---|---|
| `shared.product_signals` | 一个商品的评分和排名 | product_id、rating、reviews、rank、rank_root、list_price_cents、seen_at | 采集接口，变了才写 | 一直留，每商品一行，只有最近一次。每天的排名在 `shared.offer_obs` | shared.products、shared.rank_roots |
| `app.collect_shots` | 一批里一个商品的一张截图 | team_id、batch_id、offer_id、state（`waiting` 等着、`ready` 有了、`none` 不会有）、seen_at、file、bytes、reason、made_at | 后台排队时加行，采集接口改 | 180 天（见 [../14-defaults.md](../14-defaults.md)），到期删文件和行 | app.collect_batches、shared.product_offers、shared.offer_obs（offer_id 加 seen_at） |
| `app.collect_found` | 一次搜索搜到的一个商品 | team_id、search_id、product_id、page_no、rank、sponsored、title、price_cents、image、found_at | 采集接口 | 90 天（建议值） | app.collect_searches、shared.products |
| `app.collect_plans` | 一条定时采集 | team_id、name、kind（清单、卖家、关键词、我的在卖）、query、at、every_days、zip、needs_shot、enabled、last_day | 网页 | 一直留 | app.teams；每次执行建一行 collect_batches |
| `shared.collect_settings` | 一项采集设置 | key、value、version、changed_by、changed_at。代理地址加密存，和店铺密钥同一个办法 | 超级用户 | 一直留，旧值写进操作记录 | 无 |
| `shared.collector_keys` | 一个采集机口令 | id、name、key_hash、created_by、revoked_at、last_used_at | 超级用户 | 作废后留 1 年 | 无 |
| `shared.collectors` | 一个采集进程 | worker_id、key_id、can_shot、version、first_seen、last_seen、metrics、quota、want_restart | 采集接口，每 10 秒合并写一次 | 30 天没来过就删 | shared.collector_keys |
| `shared.collect_minutes` | 一分钟、一档、一种结果有多少个 | minute、lane、outcome、reason、n、ms | 采集接口，每分钟写一次 | 90 天 | 无 |

截图文件放数据文件夹，路径用编号拼：`shots/年月/批次编号/offer 编号.png`。不用批次名和 ASIN 拼，避免重名和路径字符。

`shared.collect_minutes` 所有团队合在一起，只给看得到全部的人和报警用。团队看自己的，数 `collect_log`。

---

## 5. 后台任务和触发

| 什么事 | 触发什么 | 多久 | 失败怎么办 |
|---|---|---|---|
| 人上传文件、点重采 | `collect.fill`：每 5,000 行一个事务，排队加进度同时写；排完 `filling` 改 `running` | 立刻 | 从 `filled_rows` 接着排。重复排同一个，唯一约束挡住 |
| 新订单进来、机审说要重采 | 审单块调 `collect.want(lane=0)`，加进当天的审单批次 | 立刻 | 在订单那边的同一个事务里，一起成一起败 |
| 每天例行 | `collect.daily`：每家店一个 `daily` 批次，填 `shop_id` | 13:00 那一轮，这家店的 `listings.pull`、`submit.judge` 做完就排，次序见 [upkeep.md](./upkeep.md)。同一个 ASIN 几家店都有，后面的店 12 小时内采过就直接用，不再采 | 错过只补当天一次；同一天同一家店只建一批 |
| 定时采集 | `collect.plan_due` | 每分钟看一次 | 同一条同一天只跑一次 |
| 采集进程来领 | 采集接口当场处理 | 采集进程自己来问，最多隔 5 秒 | 没回应它 1 秒后再问 |
| 采到一个 | 同一个事务里排下一件事：审单的去机审；例行批次收尾时叫醒那家店，接着做 `recheck_on_sale`、`maintain.compute`；新商品去审核；内容变了的去重审 | 立刻 | 不等定时 |
| 有人看的商品变了 | 数据库触发器写 `shared.offer_touched`，后台抄进 `app.team_products` | 几秒 | 没抄的还在那张表里 |
| 卖家、关键词搜完一个 | 采集接口存进 `collect_found`，改成 `queuing`；`collect.found_fill` 把它们排进队、加总数、改 `done` | 立刻 | 重跑一次，唯一约束挡重复 |
| 批次五个数加起来够总数 | 改 `done`；勾了自动采变体的先交给 `collect.expand` 补一轮，再判断 | 写结果时当场判断 | 每 1 分钟扫一遍在跑的批次兜底 |
| 审单批次 | 每个团队每天一批，当天不改 `done` | 次日 01:00 收，没采完的留到采完 | 同上 |
| 领走 10 分钟没回音 | `ready_at` 到点自动能再领，不用回收任务 | 自动 | |
| 截图该来没来 | `collect.shots_check`：任务已有结果超过 30 分钟，图还没到，标“不会有” | 每 10 分钟 | 不挡审单 |
| 截图到期 | `collect.shots_clean` | 每天 04:00 | 先删行再删文件，剩下的文件下次扫 |
| 按月分的表 | 加下个月、删 12 个月前的 | 每天 | schema.sql 已有 `shared.add_month`、`shared.drop_month` |
| 过渡读数（只在切换前） | `collect.old_pull`：读旧采集器两条导出接口。跑在采集接口的进程里，不是后台任务：后台的账号写不了商品资料和价格。读到哪，存在 `shared.collect_settings` 的 `old_export_cursor` 那一行，和这一页数据在同一个事务里写 | 每 10 分钟 | 停在上次的游标；遇到 409（旧数据被清）停下报警，不跳过 |

报警（网页首页亮红；第 5 步有了提醒以后，同时写 `shared.system_notices`，推到 `shared.system_notify_targets` 写的群。采集机不属于任何团队，不能写 `app.notices`）：
- 5 分钟没有任何结果写进来，而且有活在排。
- 在线采集进程是 0，或比昨天同一时间少一半。
- 被拦加读不出页面，最近 2 分钟超过一半（要在压测时调，建议值）。
- `collect_rejects` 一小时超过 100 条。
- 数据库连不上，或缺下个月的分表：采集接口停下，不把整批当坏数据拆。
- 审单的采集排了 20 分钟还没领走。
- 每天例行到 16:00 没采完（建议值）。

一家店的例行批次收尾时，要把“该采几个、没采到几个”交给改价那一块。一家店当天有两成以上在卖的没采到，它这一轮按采集结果来的清零和删除先停，并提醒；违规商品照删。这一条等所有者点头，见 [../README.md](../README.md)。

**时间账**：旧系统口径 2,000 到 3,000 个/分钟，例行约 50 分钟采完（运 registry/schedule.py:170；workflows/product_refresh.py 开头）。例行降到第 2 档后，只有三成名额时要约 2 小时 50 分钟。所以加底线钟点：到 15:30 还剩的，例行和人点的对调成七比三。以后在卖到 100 万，每分钟 2,500 个要采 6 小时 40 分钟，到那时再定要不要分档。

---

## 6. 怎么做

先定接法：**采集进程和它说话的方式不动，新系统写它对面那一侧。** [../07-collect.md](../07-collect.md) 已经这样写。原因：抓取引擎 2,808 行，没有真流量很难验；采集进程不止一台时，不能把数据库账号发出去；切换和退回只要改一个地址。

下面分七个小步，都是采集这一块自己的次序，和整个项目的第几步是两回事。小步 1 到 4 在第 3 步做，小步 6 有人在用的话也在第 3 步做，小步 5 跟着第 4、6、7、8 步走，小步 7 的小批对比从第 3 步开始，满负荷和总演练在第 10 步。

### 6.1 小步 1：搬采集进程和解析器

- 放 `collector/`，整个文件搬，968 个测试里和页面、会话、截图有关的一起搬。
- 只许改两处：① 解析器加 `_guessed` 记号；② 交卖家结果和关键词结果的两处请求补上口令头，旧代码漏了（采 worker/engine.py:1958,2199）。
- 装机清单补 `httpx` 和 `amazoncaptcha`。代码在用（采 worker/engine.py:26；worker/session.py:26），`requirements.txt` 里都没有。后一个缺了不报错，只是验证码永远认不出来。
- 先录页面。第 7 节第 2 条要至少 1,000 张，旧仓库里现成的只有 12 张。另写一个小脚本放 `collector/tools/`，借用搬过来的会话模块（`worker/session.py` 的 `fetch_product_page`）打开页面、原样存下来，**不改引擎**。这是真流量，额度和时段照 6.7 节的小批，要等所有者先回答代理那一条。缺货、不可售、404、没有购买框、定制品、跳到别的规格，每种都要有。压缩后放数据文件夹，不进仓库。假亚马逊回放也用这一份。
- 单独验收：旧测试全过；同一批录下的页面，除 `_guessed` 外输出和旧代码一个字不差。

### 6.2 小步 2：采集接口，用假亚马逊跑通

依赖小步 1 和建表。领活和交结果的头一版已经写在 `server/modules/collect/operations.py`（`claim`、`finish`），审单先用上了，照这一节改。12 个地址，字段名照旧（采 worker/engine.py:889-1172,1946-2360；common/pgdb/tasks.py:327-340）。

- 每个请求要带口令。口令对应 `shared.collector_keys`，作废立刻失效。接口只听内网或隧道，加密传输。代理地址只随设置下发给带有效口令的进程，写日志时抹掉。
- 发给采集进程的批次名用 `批次编号-邮编-年月日时`，不用给人看的批次号。原因：① 一批里同一个 ASIN 两个邮编，图不会互相盖；② 审单批次一整天都在加新的，采集进程本机会给“传完了的批次名”留一个标记，之后同名的图不再处理（采 worker/screenshot.py:134-140；worker/engine.py:2460-2480），每小时换名就避开。
- 截图进度：批次在就回数字，哪怕是 0。**只有批次真的不存在才回 404。**
- 交截图时对不上，回 409；接口自己出错回 503，让它重试。不许因为自己的错回 400、404、409，那会让它删掉本机的图。
- 配额：照旧按健康程度分；设置版本号只增不减，重启后从数据库取。旧代码只在版本号变大时才应用（采 worker/engine.py:1097）。

**领活，一个事务**

1. 核口令。记一下这个进程还活着（内存里，10 秒合并写一次）。
2. 看“堵了没有”。堵了只发第 0 档，外加全局每分钟 30 个试探（建议值）。
3. 第 0 档（审单）有能领的，只发审单的，这次不混别的。任务标 `priority=10`，其他一律 0。
4. 没有审单的，名额按第 1 档 7、第 2 档 3 分；只有一档有活就全给它；15:30 后对调。
5. 一档里，有活的团队平分；一个团队里，点了“优先采”的批次先领，其余有活的批次平分；除不尽的轮流给。分完还有剩，再分一次，最多补两轮。轮到谁记在内存里，重启清零没关系。
6. 只看 `state='running'` 的批次。停一批只改这一行，不动几万行排队。
7. 每批从排队里取 `ready_at` 到点的，先取和采集进程当前邮编一样的，同邮编先排的先取，跳过别人正锁着的行。
8. **领时再查一次**：这个商品最近一次采到的时间不早于 `need_after`，而且资料齐，或明确缺货、不可售、没有购买框，就不发，当场记“用刚采过的”，删排队行，计数加一。一次最多顺手结 200 个。两种情况不许用旧的：审单的只能用本团队、这一单之后采的；要截图的批次，旧的那次没有图就不许用。
9. 同一个商品同一个邮编正在被采（内存里记着，10 分钟过期），跳过，等它采完走第 8 条。
10. 能截图的进程才发要截图的任务。
11. 发出去的行：`ready_at` 推后 10 分钟，`lease` 加一，写上谁领的。**`tries` 不加。** 提交后才把任务回给它。

**退回**：编号、谁领的、第几次领，三样全对，`ready_at` 改成现在，`lease` 加一，不算一次尝试。

**交结果，一个写入线程**

1. 收到先放内存，满 200 条或过了 0.3 秒写一次（和 [../07-collect.md](../07-collect.md) 一样。不能放宽到 1 秒，那样第 7 节第 11 条“95% 在 1 秒内回”就过不了）。写进去了才回“收到”。采集进程一次交 10 条，同时最多 3 次在交（采 worker/engine.py:364-369），等 8 秒没回就会重交（采 worker/engine.py:2300-2332），重交不会多记，因为历史表按“商品加采集时间”去重。
2. 翻译：文字变美分；带记号的变空；999 变“有货、数量空”；占位词变空；时间认时区，比收到时间还晚的用收到时间，并挪开 1 毫秒防撞。
3. 逐条查范围，超出的先挑出来。
4. 一个事务，按商品编号排好序再写，两个写入不会互相等死：
   a. 三样全对的才动排队：有结果的删行；还要再试的 `tries` 加一，每满 3 次 `ready_at` 推后 5 分钟，满 9 次按没采到结掉。
   b. 更新 `product_offers`。比现有的旧，触发器不让改。邮编不对的不改。
   c. 加一行 `offer_obs`，页面上有排名的，`rank` 和 `rank_root` 一起写。
   d. 内容变了才写 `products`、`product_details`、`product_signals`。先建空的报价行时，同一个事务里先建空的商品行。
   e. 写 `collect_log`。例行的只写没采到的。
   f. 截图行写上这次的采集时间，或标“不会有”。
   g. 每个批次把计数一次加完。
   h. 排下一件事，只能调一个写死任务名的函数，采集账号碰不到任务表。
5. 三样对不上（过期了才交）的：内容照样存（b、c、d），排队和计数不动。
6. 整批写不进：对半拆开，找出坏的那几条放 `collect_rejects`，按没采到结掉，其余照写。连不上库、缺分表不拆，停下报警。

**收尾**：上面第 4 条的 g 更新计数时拿回新数。`state='running'`、五个数加起来大于等于总数、关键词和卖家全部结束，改 `done`。停着的批次，最后几个结果回来刚好够数，也改 `done`。大于总数要报错。审单的当天不收。**不能看排队空没空**，两个最后的结果一起到，会谁都看不见空。收尾时发现最近采到的时间早于 `need_after`，不收，重排。

**停、接着、取消**：停 = `state` 改 `stopped`，已领走的采完照收。接着 = 改回 `running`。取消 = 改 `cancelled`，后台每次删 5,000 行剩下的排队，不能再接着。

**给别的块用的入口，这一小步就要有**，不等小步 5。订单、审核、改价、上架都靠它补采：

- `collect.want(团队, [(ASIN, 邮编)], 用途, 不早于几点, 要不要截图)`，返回批次和其中几个直接用了刚采过的。
- 采到后排它们登记的下一件事。
- 按 offer 取“现在的价、运费、库存、天数、哪几样是补的、几点采的、截图”。

单独验收：假亚马逊回放录下的页面，两个采集进程、三个团队，跑 10 万个；中途杀接口、杀采集进程、重启数据库，最后每批五个数加起来等于总数，没有重复没有遗漏。

### 6.3 小步 3：过渡读数

依赖小步 2 的翻译函数。第 3 步写好，第 5 步接真店起天天用，用到切换。新系统每 10 分钟读旧采集器的 `GET /api/export/incremental`，用**同一个**翻译和写入函数写进新表。默认邮编的进共用行，其他邮编的填当前唯一的团队。

为什么要先有它：切换之前新采集器只采小样本，页面、审单、改价天天要用的价格和库存都从这里来；新旧两边吃同一份采集数据，差异才能说明是规则错了，不是两次打开的页面不同。逐条比改价、删除清单时直接喂旧库副本，用哪一份备份见 [../13-cutover.md](../13-cutover.md) 第三节。

- 只许调两条导出地址，都是 GET。第 6.7 节还要读一个 `GET /api/workers`，一共三个地址。代码里写死，别的一律报错。特别是不许碰 `/api/v1/sync/ack`、`/ack-prune`、`/release`、`/pull`：点了“我收到了”，等于告诉旧采集器可以删，会影响旧系统。
- 从读到的最早一条开始补，旧采集器只留 30 天（采 common/pgdb/retention.py:65）。更早的从运营库备份导（第 8 节）。
- 旧采集器剩余磁盘低于 8 GB、或超过 6,000 万行、或超过 6 个分区时会提前清（采 common/pgdb/retention.py:63-71，线上有没有改过没核实），所以读数不能停超过几天。
- 导出里的五种结果这样对：ok 对“采到”或“资料不全”（按缺不缺再分）；not_found 对“没有了”；blocked、parse_failed 对“没采到”；stale（过期才交的）只进历史（采 common/pgdb/relay.py:224-319）。细的失败原因导出里没有，页面注明“旧采集器没给原因”。
- 导出里没有“哪几样是补的”，口径按第 3.2 节末尾那段。
- 排名在导出的 raw 里，键是 `best_sellers_rank`，过渡读数也要按第 3.5 节的办法拆出来，写 `rank` 和 `rank_root`。
- 新采集器采的样本和过渡读数写进同一张 `shared.product_offers`，谁采得晚听谁的。这由数据库的触发器把关，建表账号也受它管，所以每天搬一遍旧数据不会把刚采的价盖回去。真要修数据，先写 `set local app.fix_offers = 'on'`。

### 6.4 小步 4：批次、进度、停止、导出的网页

依赖小步 2。采集页、批次页、采集机页、采集情况页、采集设置页。上传 10 万行，页面 3 秒内回“已收到”，后台接着排。

### 6.5 小步 5：各块接上

各块做到自己那一步时来接，不用等四块都好：审单第 4 步，审核第 6 步，改价改库存第 7 步，上架和选品第 8 步。入口在小步 2 已经有了。

- 本块要别的块给：审单块给订单进来的时间、买家邮编、72 小时封顶的判断；改价块给“在卖名单”（已发布、没消失、店铺启用且正常）；审核块定“什么变了要重审”（见下）；审核块的 `fill_missing_brand` 接“品牌采到了”；店铺块给店铺启用状态。
- **重审看哪几样，以 [review.md](./review.md) 第 3.9 节为准**：标题、品牌、制造商、亚马逊类目号、卖点、描述。没有图片，等看图那一关打开再加，不然卖家换张图就重花一次审核的钱。旧系统今天看的是内容指纹，21 项，图片、尺寸、描述变了也重审（运 services/product_ingest.py:61-70；采 common/slowhash.py:97-123）。采集仓库里那个同名的重审指纹只有 7 项，没有描述，**不能直接拿来当 `shared.products.review_hash`**，要按上面六样另算。判拒的商品资料变了怎么办，也在那一节。
- **有货但几件不知道，写多少，已经定了**：本店“最大库存”；没设就写 10。有没有货也没采到，才写 0。旧系统今天收到的是 999，写到沃尔玛是“本店上限，没设上限就写 999”（运 services/store_limits.py:127-153）。数量变空后，旧函数会写 0，等于清零；上架侧另有一条“空且有货写 10”（运 services/amz_source.py:66-72），但旧数据永远是 999，从没走到过。这个 10 在旧系统里能用环境变量 `AMZ_IN_STOCK_QTY` 改，正在用的是不是 10 没核实，切换前 14 天抄一遍。改库存和上架共用 `server/modules/rules` 里的同一个函数。这会和旧系统的清单不同，对照时单列一类，不算差错。

验收：
- 审单：来一张新订单，按买家邮编采完，自动接着机审，截图和价格是同一次打开的页面。
- 例行：一家店采完，这家店自动往下走，不等别的店；同一个 ASIN 在几家店只采一次。
- 审核、上架：缺数据的补采完自动接着审、接着上，没有谁在那里干等。

### 6.6 小步 6：关键词、卖家、定时采集、插件

依赖小步 4。先当成有人在用，换之前照搬；所有者说没人用，就放到切换以后（[../14-defaults.md](../14-defaults.md)）。搜索和商品分两段进度。交搜索结果时，存搜到的、改状态、排“去排队”这个后台任务，三件事一个事务。

### 6.7 小步 7：真流量小批对比和总演练

小批对比依赖小步 1 和小步 2，总演练还要等小步 3 到 5。两样都要所有者先回答“能不能给新采集器另开一个代理账号”。

**切换前两套采集器都在，风险和办法**

风险有三个：同一个代理每秒大约只让建 5 条连接，新的多建几个会话，旧的就建不起来，旧系统的审单和 13:00 例行跟着慢；同样的商品一天打开两遍，流量加倍；请求多了亚马逊拦得更狠，两边一起倒霉。办法：

1. 每天全量只由旧采集器采。新系统靠过渡读数，平时**一个亚马逊请求都不发**。
2. 压测一律用假亚马逊回放录下的页面，不用真流量。
3. 真流量只做小批：每次 500 个，一天最多 2,000 个（建议值），一个采集进程，并发 8，同时建会话 1 个，每分钟不超过 300 个。
4. 时间避开旧系统用采集的时候：每小时 :20 起的审单、13:00 到 15:30 的产品链、18:00 到 21:30 的审核和上架。能跑的窗口是其余时段每小时的 :45 到下一个小时的 :15。程序里写死，窗口外领活一律回空。
5. 最好另开一个代理账号，这样连接限额和流量互不影响。做不到，就按第 3 条的小额度共用。
6. 自动让路：开跑前和每 1 分钟读一次旧采集器的 `GET /api/workers`。旧的被拦比例超过 5%，或最近的批次失败里“标题为空”突然变多（main 上被拦会显示成它），新的立刻停，当天不再跑。
7. 新的采集进程连不上旧采集器，旧的也连不上新的：口令不同，地址不同。一个采集进程同一时刻只能属于一边。
8. 采集机分两次换过来。切换前一天夜里先把大部分的地址改到新接口，把全部在卖的采一遍；留一台给旧系统的审单，等旧系统停干净、它的在途批次收完，再换过来。机器还是那几台，总流量不会翻倍。钟点看 [../13-cutover.md](../13-cutover.md) 第六节。

第 3、4 条有两夜例外，个数和时段放开，第 6 条照旧：切换前 12 天夜里单独练一次满负荷，全部在卖的采一遍，2 小时以内采完才算过，第二天 12:00 前采集机换回旧采集器；切换前一天夜里再采一遍保底。切换当天 13:30 接手以后马上再采一遍，改库存先用这一遍的数，没赶上的才用前一天夜里的，更早的不交。

小店考试那 21 天，那家店由新采集器每天采：旧系统取消它的“启用”以后就不再给它推采集（运 workflows/product_refresh.py:20-27）。它只有几百个商品，算在第 3 条的每天 2,000 个里，时段照第 4 条避开，那家店每天那一串的钟点跟着挪。

演练：在副本上走一遍切换，记每一步用了几分钟。再走一遍退回：把地址改回旧采集器，旧的 10 分钟内恢复领活。

### 6.8 先后

1. 先做小步 1，再做小步 2。这两步做完，就能给订单、审核、改价三块当数据来源，尽量往前排。
2. 小步 3 和小步 4 可以同时做。
3. 小步 5 跟着各块走，小步 6 可以和小步 5 同时做。
4. 小步 7 里的小批真流量对比，小步 2 做完就可以开始；满负荷和总演练放在最后。

采集进程数：核数减 2（建议值）。要稳在 2,500 个/分钟，按每进程 474 个的上限算，至少 6 个进程；要测 5,000 个/分钟，至少 11 个。

---

## 7. 怎么算过关

| 编号 | 核对什么 | 过关线 |
|---|---|---|
| 1 | 旧测试。解析、会话、截图、指纹的旧测试在新仓库跑 | 全过，数量和旧仓库一致 |
| 2 | 同一份页面。至少 1,000 张录下的页面，新旧解析器各跑一遍 | 除 `_guessed` 外一个字不差 |
| 3 | 补值全认得出。第 3.2 节每一行做一张缺那一样的页面 | 每一张入库后那一样是空，不是 0、FREE、FBA、999 |
| 4 | 真流量。500 个 ASIN 新旧同一小时各采一遍，做 3 天 | 标题、品牌、类目、五点、尺寸、重量、UPC、图片完全一样。价格、运费、库存、天数不同的逐条看，能说清是页面变了还是第 3.2 节的有意不同。没采到的比例不比旧的高 1 个百分点以上 |
| 5 | 数字对得上。随便 20 个批次 | 五个数相加等于总数；`collect_log` 按批次数出来的和它一致（例行批次只记没采到的，只比没采到的） |
| 6 | 过渡读数不漏。每天比旧运营库 `catalog.snapshots` 和新 `shared.offer_obs` | 同一天、同邮编、按 ASIN 加时间对，差 0 条；差的逐条说明 |
| 7 | 断了能接上。10 万个采到一半，杀接口、杀采集进程、重启数据库各一次 | 自己接上，不重复不遗漏 |
| 8 | 停得住。10 万个的批次点停止 | 2 分钟内不再有新任务发出；接着采后总数不变 |
| 9 | 不互相等。一个团队 10 万个、另一个 100 个、同时进 20 个审单 | 审单 5 分钟内采完；100 个的 10 分钟内采完 |
| 10 | 堵了能缓。假亚马逊让一半请求返回拦截页 | 2 分钟内只剩审单和试探；恢复后 5 分钟内回到原速 |
| 11 | 够快不卡。回放，每分钟 5,000 个，持续 1 小时，同时有人翻商品库、订单 | 领活和交结果 95% 在 1 秒内回；网页达到 [../10-scale.md](../10-scale.md) 的要求 |
| 12 | 团队隔离。用程序账号 | 甲团队看不到乙团队的批次、排队、截图、买家邮编的报价 |
| 13 | 口令。作废一个口令 | 1 分钟内它领不到活；日志里搜不到代理密码 |
| 14 | 对旧系统没影响。真流量小批那几天 | 旧 13:00 例行的用时不超过前 7 天平均的 1.1 倍，审单等待超时数不增加 |
| 15 | 清单能对。用同一份采集数据，新旧各算一次改价改库存清单 | 由改价块核对；本块保证两边输入的条数、时间一致 |
| 16 | 退回演练 | 从决定退回到旧采集器恢复领活，10 分钟内 |
| 17 | 满负荷。切换前 12 天夜里，新采集器把全部在卖的采一遍 | 2 小时以内采完，没采到的每个都有原因；第二天 12:00 前旧采集器在线的进程数回到原样 |
| 18 | 排名存下来了。抽 200 个页面上有大类排名的（建议值） | `offer_obs.rank`、`rank_root` 和页面一样；页面没有的是空，不是 0 |

---

## 8. 切换当天这一块要搬什么状态

前提：整个对照期（28 天）过渡读数都在跑，大部分数据早就在新库。当天只搬尾巴。旧表逐张怎么搬、怎么核对，在 [move.md](./move.md) 第 2 节。

| 要搬的 | 旧的在哪 | 搬到哪 | 怎么核对 |
|---|---|---|---|
| 商品资料 | 运营库 `catalog.products`：asin、title、brand、image_url、slow、browse_node_id、browse_node_chain | `shared.products`、`shared.product_details` | 总数一致；抽 200 个逐项比 |
| 内容指纹 | `catalog.products.slow_hash`（只有前 16 位，没有版本号） | 不直接搬。用搬过去的资料重新算两个指纹，版本号写新的。**导入时不触发重审** | 导入后待重审的数量是 0；第一天例行后翻成待审的数量，和旧系统前 7 天平均比，差超过 2 倍就停下查 |
| 现在的价格库存 | `catalog.snapshots` 每个 ASIN 加邮编最新一条：price、shipping、stock_count、stock_state、delivery_days、raw.is_fba、raw.offer_condition、buybox、scraped_at、source_id | `shared.product_offers`。默认邮编的 `for_team` 留空；审单按买家邮编采的填团队号，**不许把买家邮编加进 `shared.default_zips`**。9 位的截前 5 位，4 位的前面补 0。超过 30 天的买家邮编记录只归档。谁采得晚听谁的，旧的不许盖掉新采集器刚采的 | ASIN 加邮编的组合数一致；抽 200 个比价；搬完以后 `seen_at` 比搬之前变早的行数是 0 |
| 连续缺货从哪天起 | `catalog.snapshots` 近 60 天（断货删除要往回看） | `shared.offer_obs`，按时间从旧到新导 | 每天条数一致；改价块用它算出的“连续缺货天数”和旧系统一样 |
| 采集历史 | `catalog.snapshots` 更早的 | 只导近 12 个月，切换后慢慢导。旧库 2026-08 才接上采集（运 services/maintenance_intents.py:1186），等于全搬。旧月份的分表先用 `shared.add_month` 建好 | 按月条数一致 |
| 评分、评论 | 最新一条 raw 的 rating、review_count | `shared.product_signals` 的 `rating`、`reviews` | 有值的数量一致 |
| 每天的排名 | raw 的 best_sellers_rank | 随历史一起进 `shared.offer_obs` 的 `rank`、`rank_root`；按周收好的归上架那一块，见 [move.md](./move.md) 第 2.2 节 | 有值的数量一致 |
| 失败记录 | `ops.scrape_failures` 近 14 天：asin、error_type、error_detail、occurred_at | `shared.product_offers` 的 outcome、reason、tried_at（让补采的 14 天冷却接得上） | 近 14 天 variant_offset 的 ASIN 数一致 |
| 在途批次 | `ops.scrape_batches` 状态是 pushed、running 的；采集器 `batches` 状态是 running 的 | **不搬**。停了旧系统的定时以后等它们收完，最多等到取消“启用”之前。没收完的 ASIN 在新系统重新建一批 | 停旧时两张表在途数是 0，或剩下的清单和新批次条数一致 |
| 审单在途 | `ops.audit_scrape` 状态 pending 的：asin、zip、first_requested_at | 不搬。没发货、没定的单，由审单块全部重新调一次 `want`（和 [orders.md](./orders.md) 第 8 节一样）；旧的首次请求时间不带过来，72 小时从新系统第一次请求算起 | 切换后 30 分钟，“等资料”降到平常的数 |
| 游标 | `ops.cursors` 的 `product_ingest`、`product_ingest:last_run` | 不搬。最后一次过渡读数读到底，记下游标 | 旧采集器最大编号等于过渡读数的游标 |
| 品牌补采台账 | `ops.dedupe` 的 `cleanup:brand_scrape` | `shared.notice_marks`。不搬会把推过的全部再推一遍 | 个数相等 |
| 品牌入账台账 | `ops.dedupe` 的 `cleanup:brand_asin` | `shared.notice_marks` | 个数相等 |
| 采集设置 | 采集器 `runtime_settings.json`，线上那份，不是代码默认值 | `shared.collect_settings` | 逐项对。特别看重试间隔、默认邮编、总并发、总速度 |
| 定时采集 | 同一文件的 `auto_scrape_schedules` 加 `data/schedules/` 里的名单文件 | `app.collect_plans` | 启用的条数、每条名单行数一致 |
| 截图 | 采集器截图目录和 `screenshots` 表 | 只搬近 180 天订单审单的（天数见 [../14-defaults.md](../14-defaults.md)） | 文件数、行数一致，抽 50 张能打开 |
| 搜索结果 | `seller_discoveries`、`search_discoveries` | 只搬近 90 天；没人用就不搬 | 行数一致 |
| 口令 | 旧的 WORKER_API_KEY、ADMIN_TOKEN、SCRAPER_EXPORT_TOKEN | 一个都不沿用。新口令每台机器一个 | 旧口令在新接口上试一次，必须失败 |
| 代理地址 | 旧设置里的 proxy_url | 重新填进新设置，加密存 | 测试连接通过 |
| 采集进程 | 每台机器的启动命令 | 换成新包，`--server` 指到新接口 | “采集机”页在线数等于旧 `/workers` 的在线数 |

当天顺序。停旧、搬、开新的钟点只看 [../13-cutover.md](../13-cutover.md) 第六节和 [move.md](./move.md) 第 6 节，这里只写采集这一块谁先谁后：

1. 前一天夜里：大部分采集机换到新接口。先放一台，跑 500 个例行，看 15 分钟；没问题其余的全起，把全部在卖的采一遍。留一台给旧系统的审单。
2. 停旧系统所有会推采集的定时：每小时审单、13:00 产品链、18:10 审核、20:00 上架、每小时搬运。**不能只靠取消“启用”**：旧程序读到一家启用的都没有时，当成读表出错，照样给全部店推采集（运 services/stores.py:142-163）。
3. 等旧在途批次收完，旧系统手动跑最后一次搬运。过渡读数读到底，关掉。旧采集器不再接新批次。
4. 关留给旧系统的那一台，换到新接口，跑审单。
5. 导失败记录、设置、截图尾巴。核对上面每一行。
6. 旧采集器的服务和库留着，不删。几天后停、几天后删，看 [../13-cutover.md](../13-cutover.md) 第八节。

退回：停新接口，旧采集器恢复接新批次，采集进程换回旧包旧地址，旧定时打开。它是“启动旧系统之前先做的六样”里的第 5 样，先后看 [../13-cutover.md](../13-cutover.md) 第七节。**新系统期间采到的价格、库存、有货状态、运费、天数、发货方式、品相，必须写回旧库的 `catalog.snapshots`**，不能指望旧系统下一轮重采：它判“断货满 15 天就删”只要求窗口两头各有一次采集（运 services/maintenance_intents.py:294-303），中间几天其实有货它看不见，会误删。

---

要所有者定的事在 [../README.md](../README.md)，先照着做、不同意再改的在 [../14-defaults.md](../14-defaults.md)。
