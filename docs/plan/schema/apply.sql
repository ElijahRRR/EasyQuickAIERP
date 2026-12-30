-- 写入者真正用的几条 SQL，外加排队时用的六条（reuse、pack、reused、listed、filled、go_on），和另外两条（keep_steady、old_pack）。不是建表文件，建库时不执行；测试（tests/schema/apply.py）逐条跑它，程序照抄。
-- 一段一条，“-- name:” 后面是名字，%(…)s 是参数。名字下面头一句写明归谁：归 collect 的只碰采集自己的表，归 catalog 的只碰商品自己的表，要看采集的只读它的 pub_ 视图。
-- 换排队的办法只动归 collect 的，换商品的存法只动归 catalog 的。
--
-- 写入者一次取一份，一份一个事务，按下面的次序：
--   take，把 body 解开、翻译成 rows；package 查这一包是谁的、去哪采的；clock 把时间换成我们的钟
--   商品页：gaps、products、details、rank_roots、signals、offers_seen、offers_tried、obs、settle、finish
--   搜索：  search_products、search_found、search_done、（要接着采详情就 pack）、settle、finish
--   package 返回的 closed 是真的，这一包早就收完了：旧采集器每天那份，或者晚到的。照样写商品和历史、照样喊，只是不调 settle
--   每 10 秒问一次 lost，忙的时候也要问。返回几行，就一行一个事务照着 settle
--   搜索没搜成，也要记到搜索那一行，不然批次做完了，那个词还写着“在搜”：lost、unreadable 返回的行，和下面换成 parse_error、cuts 的行，settle 之前都先过一遍 search_done。每一种能采的东西自带一个“没采到怎么记”，商品页的什么都不用做
-- 报错了先分清，是数据库断了，还是这一份写不进去。断了不是这一份的错，次数一次不加，连上再来。只有这几种算断了：
--   报错号是 08、40、53、57P 开头，或者是 55P03：连接断了、两边互相等死、数据库撑不住了、正在重启、等锁等太久
--   连不上、连接突然没了，来不及给报错号的（psycopg 的 OperationalError、InterfaceError，没有报错号）
--   别的一律算写不进去。不许只看报错属于哪一大类：“太长了建不进索引”和“连接断了”在 psycopg 里是同一类，当成断了就会拿着同一份一直重来，后面所有团队的结果都写不进去
--   53 开头的（磁盘、内存、连接数不够）一直等，不挑坏的，同时用 core.report_health 把 apply 报成“不好”，系统页亮红；又写得动了，马上报回“好”
--   有的输入会把连接本身弄断，光等没有用。拿着同一份，连着 3 次把连接弄断，每次一分钟以内又连得上，就当成写不进去，直接去下面“不再整份试”那一步
-- 写不进去怎么办：中间哪一条报错，整个事务退回，用 failed 记一笔，马上再试，后面的不等它。take 返回的 tries 已经是 2 了还不行，就不再整份试，在一个事务里做完这几步：
--   一个编号一个还原点，单独过一遍 clock 到 obs。好的照写；写不进去的换成只有 {key, outcome: failed, reason: parse_error} 这三样
--   合在一起 settle，再 failed，error 写明是哪几个、为什么。这一份标成 bad，原件留着；坏的那几个已经从包里拿走，过几分钟另装一包再采，不会留在原来那包里一直重采
--   时间、数字怎么换，少没少写哪一样，都在还原点里面看，不在前面统一换：一个写坏了只丢它一个。连 key 都没写的认不出是谁，只记进 error，编号还在包里，到点自己会再发
--   同一个编号连着 3 次把连接弄断，跳过它，原因换成 cuts：只试一次，不再采它。要是也过几分钟再采，断的次数从头数，一个编号能弄断几十回。这几步别的地方连着弄断 3 次，就往后退一步：先用 unreadable 顶替，再不行只 failed。断过几次由写入者记在内存里，写完就清
--   压的解不开，或者里面不是一个数组，才算整份解不开。整份解不开，或者上面这几步也报错：用 unreadable 返回的顶替，再 settle、failed
--   改好了程序，把它改回 new，就会重放
-- clock 和 gaps 都是收进 rows、返回改好的 rows，后面几条用改好的那份。
-- 喊一声（“哪几个的报价变了”“哪几个的资料变了”“这一批完了”）在同一个事务里，编号从下面几条的返回里取。只喊 changed 的。
--   “资料变了”看三处，有一处是真就喊：products 的 changed 和 review_changed，details 的 changed
--
-- 存名单的时候，整份先去重再存，list_rows 写去重以后的行数，重了几个当场告诉人。下面 pack 只在一段里去重：同一个编号隔了一千行再出现，会采两遍、数两个，和点批次号看到的对不上。
-- 排队一次一千行，一次一个事务：先读出 filled_rows，从那一行往下取一千行；reuse 问哪几个刚采过，pack 装剩下的，reused 把刚采过的记成直接用了，listed 记下排到第几行。名单排完了用 filled。
--   总数由 pack 和 reused 自己加，别处不加。pack、reused 一行都没返回，就是这一批已经撤了或做完了，停手，后面的不用再排
--   pack 一上来就锁住这一批，写入者要等它，所以慢的（补商品编号、reuse）放在它前面
--   点过“优先采”的一批，点完以后才装的包也排前面。停着的一批照排不误，装好的包跟着停。“接着采”用 go_on，不直接改状态。它返回 filling，就是名单还没排完，再排一个任务从 filled_rows 往下排
-- 搜到以后接着采详情，一批里几个词会搜到同一个：search_found 返回的 again 是真的，这一批里别的词已经搜到过、装过包了，pack 之前去掉。
-- “这一批完了”会从三处出来：settle、filled、go_on。返回的状态是 done，就喊一声
--
-- rows 是一个 json 数组，一个编号一项，不许有两项：
--   key 编号，scope 在哪儿看的，at 几点打开的（必须写，不写就算这一个写坏了，不拿“刚刚”顶替），outcome 只有 ok、gone、failed，reason 是 collect.reasons 里的
--   missing 是没看到的几样，看到了的必须写，没缺写空数组。没写的当成一样都没看到
--   其余的名字和表里的列一样；rank_root 写大类的名字。没看到的不写，或写空。不写 0
--   review_hash 是标题、品牌、制造商、类目、卖点、描述六样合起来算的，有一样这次没看到就给空；content_hash 再加上规格、图片、类目路径，也一样。给空就留着旧的，看全了再比。
--   拿缺了一样的去算，这次少一样、下次又有了，一个字没变也会被当成变了两次，重新审核两次，AI 的钱花两遍
-- 按编号找商品、找报价，一律写成 cross join lateral (… limit 1)，拿着编号一个一个找。写成平常的 join，新库或者刚倒进一大批的时候，数据库以为表很小，会把整个站点翻一遍：一份从 1 毫秒变成 180 毫秒（实测）。
--   写入者的账号另外关掉了四种“整张翻”的走法，见 00-core.sql 登录账号示例
-- ver 是解析版本，由写入者算：采集进程报的解析版本乘 100，加上写入者自己翻译的版本。翻译改对了要重放，加一就盖得上旧的

-- name: take
-- 归 collect。领一份。审单的先，同一条道先到的先
select day, submit_id, package_id, lease, worker, lane, kind, format, n, parser_ver, body, tries
  from collect.inbox where state = 'new' order by lane, got_at limit 1 for update skip locked;

-- name: package
-- 归 collect。这一包是谁的、为了什么用、去哪采的。closed 是已经收完了，不用再 settle
select team_id, batch_id, kind, purpose, site, scope, args, state = 'done' as closed from collect.packages where id = %(package)s;

-- name: clock
-- 归 collect。几点采到的，换成我们这边的钟：减去那台机器快了多少，再夹在“这一批建立”和“收到”之间。不换的话，一台快六小时的机器写的价，会把后来六小时的新价全挡住。
-- 没写几点的当场报错（“没写是几点打开的”不是时间），不然会拿“这一批建立”或“收到”的时间顶上去，旧的就变成了刚采的。
-- 钟差按整秒算，零头是路上花的时间。fast_by 空的是旧采集器每天那份，东西是几小时前采的，只拦比收到还晚的。钟差跟着收件箱那一行，重放几遍算出来都一样
select jsonb_agg(x || jsonb_build_object('at', least(greatest(coalesce(x ->> 'at', '没写是几点打开的')::timestamptz - coalesce(make_interval(secs => round(extract(epoch from n.fast_by))::float8), '0'),
                                                               case when n.fast_by is not null then b.created_at end), n.got_at)) order by i) as rows
  from collect.inbox n left join collect.packages p on p.id = n.package_id left join collect.batches b on b.team_id = p.team_id and b.id = p.batch_id,
       jsonb_array_elements(%(rows)s::jsonb) with ordinality q(x, i)
 where n.day = %(day)s and n.submit_id = %(submit)s;

-- name: gaps
-- 归 catalog。缺哪几样，再核一遍，不全信采集进程报的。没写 missing 的，当成一样都没看到；写了的，这个用途带得回来的（gives）逐样看，列是空的就补进去。
-- 核的不只是这个用途必须有的（needs）：换个用途直接拿这一份用的时候，要看得出缺什么。这一次算不算缺资料，仍然只看 needs，由 settle 判。
-- 没货的谈不上缺价格、运费、天数、发货方式、成色、卖家；有没有货自己是空的，一律算缺。截图不在 rows 里，只能信它报的
select jsonb_agg(case when x ->> 'outcome' <> 'ok' then x
                      when jsonb_typeof(x -> 'missing') = 'array' then x || jsonb_build_object('missing', (x -> 'missing') || g.more)
                      else x || jsonb_build_object('missing', u.gives) end order by i) as rows
  from collect.pub_purposes u, jsonb_array_elements(%(rows)s::jsonb) with ordinality q(x, i),
       lateral (select coalesce(jsonb_agg(n), '[]') as more from unnest(u.gives) n
                 where not x -> 'missing' ? n
                   and not (n in ('price', 'ship', 'days', 'channel', 'condition', 'seller') and x ->> 'stock_state' <> 'in_stock' is true)
                   and case n when 'price' then x ->> 'price_cents' is null
                              when 'ship' then x ->> 'ship_cents' is null and (x ->> 'prime_free')::boolean is not true
                              when 'category' then x ->> 'category_id' is null
                              when 'seller' then x ->> 'seller_id' is null
                              when 'weight' then x ->> 'specs' is null
                              when 'shot' then false
                              else coalesce(x ->> n, '') in ('', '[]', '{}') end) g
 where u.purpose = %(purpose)s;

-- name: products
-- 归 catalog。没见过的编号补一行；打开了页面的换资料。这次没看到的那几样留着旧的，不拿空的去盖。旧的盖不了新的，改到的才会返回
insert into catalog.products as p (site, code, title, brand, brand_key, category_id, image, content_hash, review_hash, content_changed_at, seen_at, parser_ver)
select %(site)s, x.key, x.title, x.brand, x.brand_key, x.category_id, x.image, x.content_hash, x.review_hash,
       case when x.outcome = 'ok' then x.at end, case when x.outcome = 'ok' then x.at end, case when x.outcome = 'ok' then %(ver)s::integer end
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, at timestamptz, outcome text, title text, brand text, brand_key text, category_id bigint, image text, content_hash text, review_hash text)
 order by x.key
on conflict (site, code) do update set
  title = coalesce(excluded.title, p.title), brand = coalesce(excluded.brand, p.brand), brand_key = case when excluded.brand is null then p.brand_key else excluded.brand_key end,
  category_id = coalesce(excluded.category_id, p.category_id), image = coalesce(excluded.image, p.image),
  content_hash = coalesce(excluded.content_hash, p.content_hash), review_hash = coalesce(excluded.review_hash, p.review_hash),
  content_changed_at = case when excluded.content_hash is not null and excluded.content_hash is distinct from p.content_hash or p.content_changed_at is null then excluded.seen_at else p.content_changed_at end,
  seen_at = excluded.seen_at, parser_ver = excluded.parser_ver
  where excluded.seen_at is not null and (p.seen_at is null or (p.seen_at, p.parser_ver) < (excluded.seen_at, excluded.parser_ver))
returning new.id as product_id, new.code, old.id is null as born,
  (old.title, old.brand, old.brand_key, old.category_id, old.image) is distinct from (new.title, new.brand, new.brand_key, new.category_id, new.image) as changed,
  old.review_hash is distinct from new.review_hash as review_changed;

-- name: details
-- 归 catalog。长资料。只写上一条收下的那几个，而且内容真的变了、或者解析换了版本。这次没看全的，拿看到的那几样和存着的比，一样就不写。
-- changed 是卖点、描述、制造商真的变了。有的商品一直就没有描述，review_hash 一直是空，它的卖点变没变只有这里看得出来
insert into catalog.product_details as d (product_id, bullets, description, specs, images, manufacturer, category_path, category_ids, seen_at, parser_ver)
select p.id, x.bullets, x.description, x.specs, x.images, x.manufacturer, x.category_path, x.category_ids, p.seen_at, p.parser_ver
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, at timestamptz, outcome text, content_hash text, bullets text[], description text, specs jsonb, images text[], manufacturer text, category_path text, category_ids bigint[])
  cross join lateral (select * from catalog.products q where q.site = %(site)s and q.code = x.key and q.seen_at = x.at and q.parser_ver = %(ver)s::integer limit 1) p
  left join catalog.product_details e on e.product_id = p.id
 where x.outcome = 'ok' and num_nonnulls(x.bullets, x.description, x.specs, x.images, x.manufacturer, x.category_path, x.category_ids) > 0
   and (e.product_id is null or e.parser_ver < p.parser_ver
        or (x.content_hash is null or p.content_changed_at = x.at)
           and (coalesce(x.bullets, e.bullets), coalesce(x.description, e.description), coalesce(x.specs, e.specs), coalesce(x.images, e.images), coalesce(x.manufacturer, e.manufacturer), coalesce(x.category_path, e.category_path), coalesce(x.category_ids, e.category_ids))
               is distinct from (e.bullets, e.description, e.specs, e.images, e.manufacturer, e.category_path, e.category_ids))
 order by p.id
on conflict (product_id) do update set
  bullets = coalesce(excluded.bullets, d.bullets), description = coalesce(excluded.description, d.description), specs = coalesce(excluded.specs, d.specs), images = coalesce(excluded.images, d.images),
  manufacturer = coalesce(excluded.manufacturer, d.manufacturer), category_path = coalesce(excluded.category_path, d.category_path), category_ids = coalesce(excluded.category_ids, d.category_ids),
  seen_at = excluded.seen_at, parser_ver = excluded.parser_ver
returning new.product_id, (old.bullets, old.description, old.manufacturer) is distinct from (new.bullets, new.description, new.manufacturer) as changed;

-- name: rank_roots
-- 归 catalog。没见过的大类。先查有没有再加：直接加、撞上算了的写法，每撞一次也要用掉一个编号，编号只有三万多个，一天就用完
insert into catalog.rank_roots (site, name)
select distinct %(site)s, x.rank_root from jsonb_to_recordset(%(rows)s::jsonb) as x(rank_root text)
 where x.rank_root <> '' and not exists (select from catalog.rank_roots t where t.site = %(site)s and t.name = x.rank_root)
on conflict do nothing;

-- name: signals
-- 归 catalog。评分、评论数、排名。值没变就不写
insert into catalog.product_signals as g (product_id, rating, reviews, rank, rank_root, list_price_cents, seen_at, parser_ver)
select p.id, x.rating, x.reviews, x.rank, t.id, x.list_price_cents, p.seen_at, p.parser_ver
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, at timestamptz, outcome text, rating numeric, reviews integer, rank integer, rank_root text, list_price_cents integer)
  cross join lateral (select * from catalog.products q where q.site = %(site)s and q.code = x.key and q.seen_at = x.at and q.parser_ver = %(ver)s::integer limit 1) p
  left join catalog.rank_roots t on t.site = %(site)s and t.name = x.rank_root
 where x.outcome = 'ok' and num_nonnulls(x.rating, x.reviews, x.rank, x.list_price_cents) > 0
 order by p.id
on conflict (product_id) do update set
  rating = coalesce(excluded.rating, g.rating), reviews = coalesce(excluded.reviews, g.reviews), list_price_cents = coalesce(excluded.list_price_cents, g.list_price_cents),
  rank = coalesce(excluded.rank, g.rank), rank_root = case when excluded.rank is null then g.rank_root else excluded.rank_root end,
  seen_at = excluded.seen_at, parser_ver = excluded.parser_ver
  where (coalesce(excluded.rating, g.rating), coalesce(excluded.reviews, g.reviews), coalesce(excluded.rank, g.rank), coalesce(excluded.list_price_cents, g.list_price_cents))
        is distinct from (g.rating, g.reviews, g.rank, g.list_price_cents);

-- name: offers_seen
-- 归 catalog。看到了的：报价整份换掉，这次没看到的那几样就是空，不留旧的。送到默认邮编的大家共用，别的归要的那个团队。
-- 旧的盖不了新的（由触发器拦），改到的才会返回；changed 的才喊
insert into catalog.offers as o (product_id, zip, for_team, price_cents, ship_cents, prime_free, stock, stock_state, days, channel, condition, seller_id, missing, seen_at, parser_ver, tried_at, outcome)
select p.id, x.scope, case when x.scope <> s.default_zip then %(team)s::bigint end, x.price_cents, case when x.prime_free then null else x.ship_cents end, x.prime_free,
       x.stock, x.stock_state, x.days, x.channel, x.condition, x.seller_id, x.missing, x.at, %(ver)s::integer, x.at, 'ok'
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, scope text, at timestamptz, outcome text, missing text[], price_cents integer, ship_cents integer, prime_free boolean, stock integer, stock_state text, days smallint, channel text, condition text, seller_id text)
  join catalog.sites s on s.site = %(site)s cross join lateral (select * from catalog.products q where q.site = s.site and q.code = x.key limit 1) p
 where x.outcome = 'ok' order by p.id, x.scope
on conflict (product_id, zip, for_team) do update set
  price_cents = excluded.price_cents, ship_cents = excluded.ship_cents, prime_free = excluded.prime_free, stock = excluded.stock, stock_state = excluded.stock_state, days = excluded.days,
  channel = excluded.channel, condition = excluded.condition, seller_id = excluded.seller_id, missing = excluded.missing, seen_at = excluded.seen_at, parser_ver = excluded.parser_ver,
  -- 后来那次“没采到”已经先写了，价格照收，它的记号留着：几份谁先写不一定，不能因为晚写就丢掉一个新价
  tried_at = greatest(o.tried_at, excluded.tried_at), outcome = case when o.tried_at > excluded.tried_at then o.outcome else excluded.outcome end,
  reason = case when o.tried_at > excluded.tried_at then o.reason end
returning new.id as offer_id, new.product_id, new.for_team, old.id is null as born,
  (old.price_cents, old.ship_cents, old.prime_free, old.stock, old.stock_state, old.days, old.up_cents, old.gone_at is null)
    is distinct from (new.price_cents, new.ship_cents, new.prime_free, new.stock, new.stock_state, new.days, new.up_cents, new.gone_at is null) as changed;

-- name: offers_tried
-- 归 catalog。没采到、亚马逊上没有了：只记“几点去过、结果如何”，价格一个字不动。没登记的原因记成 unknown，原文在历史里
insert into catalog.offers as o (product_id, zip, for_team, tried_at, outcome, reason)
select p.id, x.scope, case when x.scope <> s.default_zip then %(team)s::bigint end, x.at, x.outcome, case when x.outcome = 'failed' then coalesce(r.code, 'unknown') end
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, scope text, at timestamptz, outcome text, reason text) left join collect.pub_reasons r on r.code = x.reason
  join catalog.sites s on s.site = %(site)s cross join lateral (select * from catalog.products q where q.site = s.site and q.code = x.key limit 1) p
 where x.outcome <> 'ok' order by p.id, x.scope
on conflict (product_id, zip, for_team) do update set tried_at = excluded.tried_at, outcome = excluded.outcome, reason = excluded.reason
returning new.id as offer_id, new.product_id, new.for_team, old.gone_at is null and new.gone_at is not null as changed;

-- name: obs
-- 归 catalog。历史：每次都加一行，看到没看到都加。同一份交两次不加；解析版本更高的才盖掉同一次的那一行
insert into catalog.offer_obs as h (offer_id, seen_at, parser_ver, outcome, reason, price_cents, ship_cents, prime_free, stock, stock_state, days, channel, condition, seller_id, rank, rank_root)
select o.id, x.at, %(ver)s::integer, x.outcome, x.reason, x.price_cents, case when x.prime_free then null else x.ship_cents end, x.prime_free, x.stock, x.stock_state, x.days, x.channel, x.condition, x.seller_id, x.rank, t.id
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key text, scope text, at timestamptz, outcome text, reason text, price_cents integer, ship_cents integer, prime_free boolean, stock integer, stock_state text, days smallint, channel text, condition text, seller_id text, rank integer, rank_root text)
  join catalog.sites s on s.site = %(site)s cross join lateral (select * from catalog.products q where q.site = s.site and q.code = x.key limit 1) p
  cross join lateral (select * from catalog.offers q where q.product_id = p.id and q.zip = x.scope and q.for_team is not distinct from case when x.scope <> s.default_zip then %(team)s::bigint end limit 1) o
  left join catalog.rank_roots t on t.site = s.site and t.name = x.rank_root
 order by o.id
on conflict (offer_id, seen_at) do update set parser_ver = excluded.parser_ver, outcome = excluded.outcome, reason = excluded.reason, price_cents = excluded.price_cents, ship_cents = excluded.ship_cents,
  prime_free = excluded.prime_free, stock = excluded.stock, stock_state = excluded.stock_state, days = excluded.days, channel = excluded.channel, condition = excluded.condition,
  seller_id = excluded.seller_id, rank = excluded.rank, rank_root = excluded.rank_root
  where h.parser_ver < excluded.parser_ver;

-- name: search_products
-- 归 catalog。搜到的编号。不像这个站点的商品编号的跳过，不让一个认不出的带累几百个；跳过了几个由 search_done 记。rows 一次搜索一项：key 是搜索的编号，pages_done、truncated，items 是搜到的，每一个有 code、page_no、rank、sponsored、title、image、price_cents
insert into catalog.products (site, code)
select distinct t.site, i.code from catalog.sites t, jsonb_to_recordset(%(rows)s::jsonb) as x(items jsonb), jsonb_to_recordset(x.items) as i(code text)
 where t.site = %(site)s and i.code ~ t.code_like order by i.code
on conflict (site, code) do nothing;

-- name: search_found
-- 归 catalog。这次搜索搜到了哪几个，同一个只记一次。跳过的那几个没有商品，这里自然连不上。
-- again 是同一批里别的搜索已经搜到过它，详情已经装过包了，不再装
insert into catalog.found as f (team_id, search_id, product_id, page_no, rank, sponsored, title, image, price_cents, found_at)
select s.team_id, s.id, p.id, i.page_no, i.rank, coalesce(i.sponsored, false), i.title, i.image, i.price_cents, x.at
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key bigint, at timestamptz, items jsonb) join catalog.searches s on s.id = x.key and s.team_id = %(team)s,
       jsonb_to_recordset(x.items) as i(code text, page_no smallint, rank integer, sponsored boolean, title text, image text, price_cents integer)
  join catalog.products p on p.site = %(site)s and p.code = i.code
 order by s.id, i.page_no, i.rank
on conflict (search_id, product_id) do nothing
returning f.search_id, f.product_id, f.product_id in (select g.product_id from jsonb_to_recordset(%(rows)s::jsonb) as x(key bigint) join catalog.searches a on a.id = x.key
                                                        join catalog.searches b on b.batch_id = a.batch_id join catalog.found g on g.search_id = b.id) as again;

-- name: search_done
-- 归 catalog。这次搜索搜完了，或者没搜成。lost、unreadable 返回的行没有时间，就记现在。没登记的原因记成 unknown。skipped 是有几个不像商品编号
update catalog.searches s set state = case x.outcome when 'ok' then 'done' else 'failed' end, pages_done = coalesce(x.pages_done, 0), truncated = coalesce(x.truncated, false), done_at = coalesce(x.at, now()),
       reason = case when x.outcome <> 'ok' then coalesce((select r.code from collect.pub_reasons r where r.code = x.reason), 'unknown') end,
       found = (select count(*) from catalog.found f where f.team_id = s.team_id and f.search_id = s.id),
       skipped = (select count(distinct coalesce(i.code, '')) from catalog.sites t, jsonb_to_recordset(x.items) as i(code text) where t.site = s.site and (i.code ~ t.code_like) is not true)
  from jsonb_to_recordset(%(rows)s::jsonb) as x(key bigint, at timestamptz, outcome text, reason text, pages_done smallint, truncated boolean, items jsonb)
 where s.id = x.key and s.team_id = %(team)s and s.state <> 'done';

-- name: settle
-- 归 collect。这一包收了几个，这一批走到哪。一条语句做完：
--   只认还在这一包里的编号，认过的从包里拿掉。所以重交、晚到、租约过期后两边都交，都只数一次
--   够不够用照用途判：必须有的缺了一样就是“缺资料”，没写缺不缺的当成全缺
--   这一包写着“几点以后采到的才算数”（need_after）。更早的不算采到，记 too_old，另装一包再来。差一秒以内的不计较，因为钟差是按整秒算的
--   还值得再试的另外装，按原因等几分钟，等到整分钟：同一批里同一分钟到点的并成一包，不然一份里拦一两个就多一包。并完不超过这个用途一包装几个，并不进去才新开
--   等着再试的不算结果，不进 batch_log，也不进计数
--   名单排完了、又够总数了，这一批就是做完。人停着的只记数，等“接着采”的时候再判
--   先锁批次再锁包，和停一批、撤一批、lost 的次序一样，不会互相等死
with b as (select x.* from collect.batches x where x.id = (select p.batch_id from collect.packages p where p.id = %(package)s and p.state <> 'done') for no key update),
pk as (select p.* from collect.packages p join b on b.id = p.batch_id where p.id = %(package)s and p.state <> 'done' for no key update of p),
got as (
  select x.key, x.at, r.wait_minutes,
         case when x.outcome = 'ok' and u.needs && coalesce(x.missing, u.needs) then 'partial' else x.outcome end as outcome, case when x.outcome = 'failed' then r.code end as reason,
         case when x.outcome = 'ok' then nullif(array(select n from unnest(u.needs) n where n = any (coalesce(x.missing, u.needs))), '{}') end as missing,
         x.outcome = 'failed' and not r.settled and greatest(pk.tries + 1, case when r.code = 'lost' then pk.lease end) < r.max_tries and b.state not in ('cancelled','done') as again, u.log_all
    from pk cross join b join collect.purposes u on u.purpose = pk.purpose
    cross join lateral (select y.key, y.at, y.missing, case when y.old then 'failed' else y.outcome end as outcome, case when y.old then 'too_old' else y.reason end as reason
                          from (select i.*, i.outcome <> 'failed' and i.at < pk.need_after - interval '1 second' as old
                                  from jsonb_to_recordset(%(rows)s::jsonb) as i(key text, scope text, at timestamptz, outcome text, reason text, missing text[])
                                 where i.key = any (pk.keys) and coalesce(i.scope, pk.scope) = pk.scope) y) x
    left join collect.reasons r on x.outcome = 'failed' and r.code = coalesce((select k.code from collect.reasons k where k.code = x.reason), 'unknown')),
trimmed as (
  update collect.packages p set keys = array(select k from unnest(p.keys) with ordinality q(k, i) where k not in (select key from got) order by i), n_done = p.n_done + (select count(*) from got),
         state = case when p.keys <@ (select array_agg(key) from got) then 'done' else p.state end
   from pk where p.id = pk.id and exists (select from got)),
later as (select case when wait_minutes = 0 then now() else date_trunc('minute', now() + (wait_minutes + 1) * interval '1 minute') end as ready_at, array_agg(key order by key) as keys from got where again group by wait_minutes),
room as (
  select w.ready_at, w.keys, (select p.id from collect.packages p, pk
           where p.lane = pk.lane and p.team_id = pk.team_id and p.state = 'ready' and p.ready_at = w.ready_at and p.batch_id = pk.batch_id and p.purpose = pk.purpose and p.scope = pk.scope and p.args = pk.args and p.tries = pk.tries + 1
             and cardinality(p.keys) + cardinality(w.keys) <= (select u.pack from collect.purposes u where u.purpose = pk.purpose) and not p.keys && w.keys order by p.id limit 1 for no key update of p skip locked) as id from later w),
joined as (update collect.packages p set keys = p.keys || room.keys from room where p.id = room.id),
retried as (
  insert into collect.packages (team_id, batch_id, lane, kind, purpose, site, scope, keys, args, need_after, state, ready_at, tries)
  select pk.team_id, pk.batch_id, pk.lane, pk.kind, pk.purpose, pk.site, pk.scope, room.keys, pk.args, pk.need_after, case b.state when 'stopped' then 'held' else 'ready' end, room.ready_at, pk.tries + 1
    from pk, b, room where room.id is null),
logged as (
  insert into collect.batch_log (month, batch_id, scope, key, team_id, outcome, reason, missing, tries, seen_at)
  select b.month, b.id, pk.scope, g.key, b.team_id, g.outcome, g.reason, g.missing, pk.tries + 1, g.at from got g, pk, b
   where not g.again and (g.log_all or g.outcome <> 'ok') on conflict do nothing),
c as (select count(*) filter (where outcome = 'ok') as ok, count(*) filter (where outcome = 'partial') as partial, count(*) filter (where outcome = 'gone') as gone,
             count(*) filter (where outcome = 'failed') as failed, count(*) as n from got where not again)
update collect.batches t set n_ok = t.n_ok + c.ok, n_partial = t.n_partial + c.partial, n_gone = t.n_gone + c.gone, n_failed = t.n_failed + c.failed,
       state = case when t.state = 'running' and t.filled_at is not null and t.n_reused + t.n_ok + t.n_partial + t.n_gone + t.n_failed + c.n = t.n_total then 'done' else t.state end,
       finished_at = case when t.state = 'running' and t.filled_at is not null and t.n_reused + t.n_ok + t.n_partial + t.n_gone + t.n_failed + c.n = t.n_total then now() else t.finished_at end
  from b, c where t.id = b.id and c.n > 0
returning t.id as batch_id, t.team_id, t.state, t.n_total, t.n_reused, t.n_ok, t.n_partial, t.n_gone, t.n_failed;

-- name: finish
-- 归 collect。这一份写完了
update collect.inbox set state = 'done', done_at = now(), error = null where day = %(day)s and submit_id = %(submit)s;

-- name: lost
-- 归 collect。发了两次都没有回音的包（collect.claim 标成 silent 的）：里面多半有一个，一打开就把采集进程弄死。剩下的拆成两半，各是一个新包，接着发；哪一半又没有回音，就再拆，好的陆续都采得到。
-- 拆到只剩一个还没有回音，才返回它，照着调一次 settle，记成没采到，这一批才做得完。
-- 拆的只是包：旧包清空算做完，编号一个不少地挪到两个新包里，这一批要采几个、有结果的几个都不动。新包接着数第几次发出去，所以再没有回音马上就拆，不会又整包试两遍。
-- 交上来了还没写的先不拆，写完再看。一次最多二十包，剩下的下次再问
with found as (select x.id, x.batch_id from collect.packages x where x.state = 'silent' and not exists (select from collect.inbox i where i.package_id = x.id and i.state = 'new') order by x.id limit 20),
b as (select x.id, x.state from collect.batches x where x.id in (select batch_id from found) order by x.id for no key update),          -- 先锁批次再锁包，和停一批、撤一批的次序一样，不会互相等死
late as (
  select x.*, case b.state when 'stopped' then 'held' when 'cancelled' then 'cancelled' else 'ready' end as next from collect.packages x join b on b.id = x.batch_id
   where x.id in (select id from found) and x.state = 'silent' order by x.id for update of x skip locked),
halves as (
  insert into collect.packages (team_id, batch_id, lane, kind, purpose, site, scope, keys, args, need_after, state, ready_at, lease, tries)
  select l.team_id, l.batch_id, l.lane, l.kind, l.purpose, l.site, l.scope, h.keys, l.args, l.need_after, l.next, l.ready_at, l.lease, l.tries
    from late l, lateral (values (l.keys[:cardinality(l.keys) / 2]), (l.keys[cardinality(l.keys) / 2 + 1:])) h(keys) where cardinality(l.keys) > 1),
emptied as (update collect.packages p set keys = '{}', state = 'done' from late l where p.id = l.id and cardinality(l.keys) > 1)
select l.id as package, jsonb_agg(jsonb_build_object('key', k, 'outcome', 'failed', 'reason', 'lost')) as rows
  from late l, unnest(l.keys) k where cardinality(l.keys) = 1 group by l.id order by l.id;

-- name: failed
-- 归 collect。写不进去，记一笔：原件留着，第三次标成 bad。挑过坏的，或者只能放弃了，last 写真，不等第三次，当场标成 bad；这一笔要和“好的照写、坏的记成 parse_error”在同一个事务里，见开头
update collect.inbox set tries = tries + 1, error = %(error)s, state = case when %(last)s or tries + 1 >= 3 then 'bad' else 'new' end where day = %(day)s and submit_id = %(submit)s returning state;

-- name: unreadable
-- 归 collect。整份解不开，不知道里面是哪几个：就当这一包还没有结果的全都没读出来，返回的交给 settle，过几分钟另装一包再采。
-- 编号和第几次发的都要对得上；已经又发给别人了的不管它，一行都不返回
select p.id as package, jsonb_agg(jsonb_build_object('key', k, 'outcome', 'failed', 'reason', 'parse_error')) as rows
  from collect.packages p, unnest(p.keys) k where p.id = %(package)s and p.lease = %(lease)s group by p.id;

-- name: reuse
-- 归 catalog。排队前先问：哪几个刚采过、必须有的都有，直接用，不用再采。返回的交给 reused 记下来。用网页或后台的账号。
-- 这一句只管商品页（product）。别的种类各自带一句，和怎么打开、怎么翻译放在同一个文件夹里，参数一样，返回的也是 code、seen_at（已经没有了的，是几点发现没有的）；排队的按种类去找。没有带的，就是一个都不能直接用
select p.code, case o.outcome when 'gone' then o.tried_at else o.seen_at end as seen_at
  from collect.pub_purposes u, catalog.pub_products p join catalog.pub_offers o on o.product_id = p.id
 where u.purpose = %(purpose)s and p.site = %(site)s and p.code = any (%(codes)s) and o.zip = %(scope)s
   and (o.outcome = 'ok' and not u.needs && o.missing and o.seen_at >= greatest(%(after)s::timestamptz, now() - u.max_age)
     or o.outcome = 'gone' and o.tried_at >= greatest(%(after)s::timestamptz, now() - u.max_age));

-- name: pack
-- 归 collect。装包：codes 先按商品编号排好，挨着的装一包，装几个看用途。重复的只装一次，总数照真的装了几个加。
-- 先锁住这一批再看它的状态：撤了、做完了的不装，一行都不返回；停着的照装，包也停着。没有要装的，codes 给空数组也行，返回的 n 是 0。
-- 用谁的账号都行，写入者接着采详情时也用它，要在 settle 之前，不然这一批会先算做完
with b as (select id, team_id, lane, site, state, bumped_at from collect.batches where team_id = %(team)s and id = %(batch)s and state not in ('cancelled','done') for no key update),
packed as (
  insert into collect.packages (team_id, batch_id, lane, kind, purpose, site, scope, keys, args, need_after, state, ready_at)
  select b.team_id, b.id, b.lane, u.kind, u.purpose, b.site, %(scope)s, array_agg(k.code order by k.i), %(args)s::jsonb, greatest(%(after)s::timestamptz, now() - u.max_age), case b.state when 'stopped' then 'held' else 'ready' end,
         case when b.bumped_at is null then now() else timestamptz 'epoch' end                                        -- 点过“优先采”的，后来装的也排前面
    from b join collect.purposes u on u.purpose = %(purpose)s,
         (select code, row_number() over (order by min(i)) as i from unnest(%(codes)s::text[]) with ordinality c(code, i) group by code) k
   group by b.team_id, b.id, b.lane, b.site, b.state, b.bumped_at, u.purpose, u.kind, u.max_age, (k.i - 1) / u.pack
  returning id, cardinality(keys) as n),
c as (select coalesce(sum(n), 0)::integer as n, coalesce(array_agg(id order by id), '{}') as packages from packed)
update collect.batches t set n_total = t.n_total + c.n from b, c where t.id = b.id
returning t.state, c.n, c.packages;

-- name: reused
-- 归 collect。刚采过、直接用的记进名单，总数和“直接用的”一起加，和 pack 在同一个事务里。codes 和 seen 一个对一个，就是 reuse 返回的编号和几点采的。同一个编号再记一遍不会多算。只有后台的账号能用
with b as (select id, team_id, month from collect.batches where team_id = %(team)s and id = %(batch)s and state not in ('cancelled','done') for no key update),
logged as (
  insert into collect.batch_log (month, batch_id, scope, key, team_id, outcome, seen_at)
  select b.month, b.id, %(scope)s, u.key, b.team_id, 'reused', u.seen_at from b, unnest(%(codes)s::text[], %(seen)s::timestamptz[]) u(key, seen_at) on conflict do nothing
  returning key),
c as (select count(*)::integer as n from logged)
update collect.batches t set n_total = t.n_total + c.n, n_reused = t.n_reused + c.n from b, c where t.id = b.id
returning t.state, c.n;

-- name: listed
-- 归 collect。名单的这一段排过了，记下排到第几行、哪几个认不出。和 pack、reused 同一个事务，放在最后。start 是开头读到的 filled_rows，n 是这一段几行，bad 是认不出的那几个。
-- 一行都没返回，就是有别人也在排，这一段它已经排过了：整个事务退回，从头读一遍 filled_rows 再来，不然同一段会装两遍
update collect.batches set filled_rows = filled_rows + %(n)s, bad_rows = bad_rows + cardinality(%(bad)s::text[]), bad_sample = (bad_sample || %(bad)s::text[])[:100]
 where team_id = %(team)s and id = %(batch)s and filled_rows = %(start)s and filled_at is null and state not in ('cancelled','done') returning state, filled_rows, list_rows;

-- name: filled
-- 归 collect。名单排完了，记下几点排完的，从“正在排”改成“在采”。排的时候采得快的可能已经全采完，那就直接算做完；人停着的还是停着。
-- 批次上写了名单一共几行、又还没排到最后一行的，当场报错，不会把剩下的悄悄丢了
update collect.batches b set filled_at = now(),
       state = case when b.state = 'stopped' then 'stopped' when b.n_reused + b.n_ok + b.n_partial + b.n_gone + b.n_failed = b.n_total then 'done' else 'running' end,
       finished_at = case when b.state <> 'stopped' and b.n_reused + b.n_ok + b.n_partial + b.n_gone + b.n_failed = b.n_total then now() end
 where b.team_id = %(team)s and b.id = %(batch)s and b.filled_at is null and b.state not in ('cancelled','done') returning b.state;

-- name: go_on
-- 归 collect。停着的一批接着采，返回现在的状态。停着的时候刚好收齐了的，当场就是做完，不然没有包可发，它会永远“在采”。
-- 名单还没排完的，回到“正在排”（filling）：程序要在同一个事务里再排一个任务，从返回的 filled_rows 往下排到 list_rows，名单在 source_file 里。原来那个排名单的任务，停的时候可能已经散了
update collect.batches b set
       state = case when b.filled_at is null then 'filling' when b.n_reused + b.n_ok + b.n_partial + b.n_gone + b.n_failed = b.n_total then 'done' else 'running' end,
       finished_at = case when b.filled_at is not null and b.n_reused + b.n_ok + b.n_partial + b.n_gone + b.n_failed = b.n_total then now() end
 where b.team_id = %(team)s and b.id = %(batch)s and b.state = 'stopped' returning b.state, b.filled_rows, b.list_rows, b.source_file;

-- name: keep_steady
-- 归 collect。跑稳的快慢抄进线路，后台每分钟跑一次，只抄正放开着的。第一次放开那一刻，后台先把 lines.steady_per_s 清空，后两次不清。
-- 只往大里抄。活采完以后，pace 上的数一路往下掉，半小时后是空；照抄，或者等收回时才抄，留下的就是一个小得离谱的数，或者什么都没有
update collect.lines l set steady_per_s = greatest(l.steady_per_s, p.steady_per_s) from collect.pace p where p.line = l.line and l.open_until > now();

-- name: old_pack
-- 归 collect。换过去以前，旧采集器每天那份从收件箱进来，先跑这一句，一个团队、一个邮编开一包。只有建表账号用。
-- 开一批、装一包，一放进去就都是做完的，包里一个编号都没有：所以没有东西等着采，被拦的、太早的也不会排给新采集器重试，不算哪一批的结果。批次在列表里不显示。
-- 返回这一包的编号。之后一百个一份放进收件箱：package_id 写它，lease 写 0，fast_by 空着
with b as (
  insert into collect.batches (team_id, kind, purpose, lane, site, scope, state, filled_at, finished_at, hidden_at)
  select %(team)s, u.kind, u.purpose, u.lane, %(site)s, %(scope)s, 'done', now(), now(), now() from collect.purposes u where u.purpose = 'old_daily' returning *)
insert into collect.packages (team_id, batch_id, lane, kind, purpose, site, scope, keys, need_after, state)
select b.team_id, b.id, b.lane, b.kind, b.purpose, b.site, b.scope, '{}', now() - u.max_age, 'done' from b join collect.purposes u on u.purpose = b.purpose returning id as package, batch_id;
