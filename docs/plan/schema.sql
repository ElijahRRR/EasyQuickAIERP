-- 目标表结构，PostgreSQL 18。定结构用的，不是迁移文件：正式改表仍然一次加一个 migrations/versions/ 里的文件，改完要和这份对得上。
-- 每条规则都有测试：tests/schema/rules.py，跟着 pytest 一起跑。改这份，就要改测试。
-- 三类数据分开放：现在的样子（小、每次改）、发生过的事（只加，按月分）、给网页看的窄表。
-- 只写要紧的列。用户、密钥、代理、审核结论这些还没写进来的表，见 03-database.md

-- ===== 一、账号 =====
-- 四个组。登录账号挂在组里：网页、后台、采集接口各一个，互不通用。
do $$ declare r text; begin
  foreach r in array array['eqe_g_team','eqe_g_worker','eqe_g_all','eqe_g_collect','eqe_g_audit'] loop
    if not exists (select from pg_roles where rolname = r) then execute format('create role %I nologin', r); end if;
  end loop;
end $$;
-- eqe_g_team    网页和后台：一次只看得到、只能写一个团队
-- eqe_g_worker  只给后台：往平台提交的账本只有它能写，网页写不了
-- eqe_g_all     看全部团队：只读，一个写的权限都没有
-- eqe_g_collect 采集接口：能写共用的商品资料，碰不到订单、店铺、密钥
-- eqe_g_audit   写共用的审核结论，只给审核后台。那张表第 6 步才建，现在它什么权限都没有
-- 登录账号示例（密码在建库命令里生成）：
--   create role <库名>_web login in role eqe_g_team;      grant eqe_g_all to <库名>_web with inherit false, set true;
--   create role <库名>_worker login in role eqe_g_team, eqe_g_worker;   grant eqe_g_all to <库名>_worker with inherit false, set true;
--   create role <库名>_collector login in role eqe_g_collect;
--   create role <库名>_audit login in role eqe_g_team, eqe_g_audit;    grant eqe_g_all to <库名>_audit with inherit false, set true;   第 6 步起，审核后台用。不挂 worker：审核用不着提交账本
--   alter role <库名>_web set statement_timeout = '5s';  alter role <库名>_web set lock_timeout = '3s';
--   后台单独设更长的上限。inherit false 不能省，省了“看全部”会自动落到网页账号头上。
-- 建表账号（跑迁移的）不受隔离限制，不然补数据会改到 0 行还显示成功。所以有三条规矩：
--   1. 网页、后台、采集绝不用建表账号。程序启动时查一遍自己的账号，是建表账号或管理员就不启动
--   2. 受控函数（security definer）里每一句都要自己写团队条件
--   3. 以后建视图要写 with (security_invoker = true)
-- 建团队只在命令行里做，用建表账号。

create schema app;  create schema shared;
alter default privileges revoke execute on functions from public;   -- 新函数缺省谁都不能调，用到的逐个给
grant usage on schema app, shared to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_audit;

-- 本事务是哪个团队。程序在事务第一句写进来，事务结束就没了；没写就是空，一行都看不到。
create function app.current_team() returns bigint language sql stable parallel safe
  return nullif(current_setting('app.team_id', true), '')::bigint;
grant execute on function app.current_team() to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_audit;

create function app.deny() returns trigger language plpgsql as $$
begin raise exception '%', tg_argv[0] using errcode = 'check_violation'; end $$;

-- 每张团队表都用这一个模板：本团队一条，看全部一条，规则里没有“或者”。
create procedure app.team_table(p_name text, p_grant text) language plpgsql as $$
begin
  execute format('alter table app.%I enable row level security', p_name);
  execute format('create policy one_team on app.%I for all to eqe_g_team using (team_id = (select app.current_team())) with check (team_id = (select app.current_team()))', p_name);
  execute format('create policy all_teams on app.%I for select to eqe_g_all using (true)', p_name);
  execute format('grant select on app.%I to eqe_g_team, eqe_g_all', p_name);
  if p_grant <> '' then execute format('grant %s on app.%I to eqe_g_team', p_grant, p_name); end if;
end $$;

-- ===== 二、团队和店铺 =====
create table app.teams (
  id bigint generated always as identity primary key,
  name text not null unique check (name <> ''),
  created_at timestamptz not null default now()
);
alter table app.teams enable row level security;
create policy one_team on app.teams for select to eqe_g_team using (id = (select app.current_team()));
create policy all_teams on app.teams for select to eqe_g_all using (true);
grant select on app.teams to eqe_g_team, eqe_g_all;

-- 一行一家店。永不删，解绑改状态。密钥和代理另外两张表，照朋友现有的写法。
create table app.shops (
  id bigint generated always as identity primary key,
  team_id bigint not null references app.teams,
  platform text not null default 'walmart' check (platform in ('walmart','ebay')),
  name text not null check (name <> ''),
  external_id text,                              -- 沃尔玛 Partner ID、eBay 用户编号
  status text not null default 'draft' check (status in ('draft','active','paused','closed')),
  platform_state text,                           -- 平台说的：在营、暂停、终止。连得上不等于没被暂停
  platform_state_at timestamptz,
  payment_state text, payment_state_at timestamptz,                  -- 支付状态，和上面分开存：店还在营、钱先停，多半是被投诉侵权
  in_plan boolean not null default true,         -- 参不参加选品分配。不靠店名里的字判断
  sell_off boolean not null default false,       -- 整店停售：每天维护把库存都写成 0。放在店上不放在规则里，规则是几家店共用的，改一次会停掉好几家
  setup_limit integer not null default 5000 check (setup_limit > 0),       -- 沃尔玛给这家店的商品数上限
  items_checked_from timestamptz,                -- 最近一次完整核对在线商品，从几点开始读
  items_checked_to timestamptz,                  -- 几点读完
  stock_checked_from timestamptz, stock_checked_to timestamptz,      -- 库存同理。判断库存改没改成，用它和提交的时间比
  unique (team_id, id)
);
-- 同一家平台店，同一时间只能有一个团队在用
create unique index shops_external on app.shops (platform, external_id) where status in ('active','paused');
-- 解绑了也算。重新登记就接回原来那一行，不然订单会存两份。次序：先存草稿；发现有旧行，在一个事务里先把草稿的编号清空、状态改成 closed（只清编号不行，草稿还占着店名，会撞 shops_name），再把旧行改回 active，店名、凭证、代理和别的设置都换成草稿上刚填的
create unique index shops_once_per_team on app.shops (team_id, platform, external_id) where status <> 'draft' and external_id is not null;
create unique index shops_name on app.shops (team_id, name) where status <> 'closed';     -- 同一个团队里店名不重复，解绑了的不算
call app.team_table('shops', 'insert, update');

-- ===== 三、共用的商品资料：所有团队看到的一样，采集写，网页只读 =====
-- 一行一个亚马逊商品。编号用自己的，“来源、站点、ASIN”合起来唯一。300 万行。
create table shared.products (
  id bigint generated always as identity primary key,
  source text not null default 'amazon' check (source = 'amazon'),
  site text not null default 'US' check (site ~ '^[A-Z]{2}$'),
  asin text collate "C" not null check (asin ~ '^[A-Z0-9]{10}$'),   -- 大小写不同不会存成两个
  title text, brand text, brand_key text collate "C", category_id bigint, image text,
  content_hash text,                             -- 资料变没变，决定写不写
  review_hash text,                              -- 要重审的那六样变没变：标题、品牌、制造商、亚马逊类目、卖点、描述。旧采集器里同名的那个少一样描述，不能直接拿来用
  first_seen_at timestamptz not null default now(),
  content_changed_at timestamptz,
  unique (source, site, asin)
);
-- 卖点、描述、规格又大又很少看，单独放，列表永远不碰它
create table shared.product_details (
  product_id bigint primary key references shared.products,
  bullets text[], description text, specs jsonb, images text[],
  manufacturer text, category_path text,         -- 亚马逊上很多品牌写 Generic，真牌子在制造商里。上架前的闸两个都查；每天重过在卖的只查品牌，多查一个就会比旧系统多删一批
  category_ids bigint[],                         -- 类目号从最细到最粗。禁一个大类要能带上它下面的全部，靠它
  updated_at timestamptz not null default now()
);

-- 大家共用的邮编。显示价格用的默认邮编就在这里。建库时放一行，空着的话一条共用的价格都存不进去；要换用命令行，换了等于全部重采
create table shared.default_zips (zip text primary key check (zip ~ '^[0-9]{5}$'));
grant select on shared.default_zips to eqe_g_team, eqe_g_all, eqe_g_collect;

-- 一行：一个商品送到一个邮编，现在什么样。每次采集原地换掉。每天会变的列都不建索引，每页留一半空位。
create table shared.product_offers (
  id bigint generated always as identity primary key,
  product_id bigint not null references shared.products,
  zip text not null check (zip ~ '^[0-9]{5}$'),
  for_team bigint references app.teams,          -- 空是默认邮编，大家共用。审单要按买家邮编采的填团队号，别的团队看不到
  shared_zip text generated always as (case when for_team is null then zip end) stored references shared.default_zips,   -- 买家邮编忘了填团队，存不进去
  price_cents integer, ship_cents integer,
  cost_cents integer generated always as (price_cents + ship_cents) stored,  -- 有一样没采到，成本就是空，不当免运费
  stock integer,                                 -- 空是没读到，0 是真的没货
  stock_state text check (stock_state in ('in_stock','out_of_stock','unavailable','no_buybox')),
  days smallint, channel text check (channel in ('FBA','FBM')), condition text,
  seller_id text, guessed text[] not null default '{}',              -- 哪几样是解析器补的，不是页面写的
  seen_at timestamptz,                           -- 上面这些是几点采到的
  tried_at timestamptz, outcome text, reason text,                   -- 最近一次去采的结果，没采到也记。每次采都要写 tried_at，和 seen_at 用同一个时钟
  gone_at timestamptz,                           -- 亚马逊上没有了，从几点起。由触发器写：再采到才清空，被拦、没采到都不算“又有了”
  known_cost_cents integer, up_cents integer,    -- 最近一次知道的成本；这次比它涨了多少
  unique nulls not distinct (product_id, zip, for_team)
) with (fillfactor = 50, autovacuum_vacuum_scale_factor = 0.02);
alter table shared.product_offers enable row level security;
create policy shared_or_mine on shared.product_offers for select to eqe_g_team using (for_team is null or for_team = (select app.current_team()));
create policy add_mine on shared.product_offers for insert to eqe_g_team with check (for_team is null or for_team = (select app.current_team()));
create policy all_teams on shared.product_offers for select to eqe_g_all using (true);
create policy collector on shared.product_offers for all to eqe_g_collect using (true) with check (true);
-- 晚到的旧结果、重复交的同一份，不许盖掉新的。这一句会改到 0 行，程序据此知道“这份作废”。建表账号要修数据，先写明 set local app.fix_offers = 'on'；
-- 不写明就和别人一样。搬旧数据也用建表账号跑，不然昨天的旧价会把今天刚采的盖回去，没有任何报错
create function shared.offer_rules() returns trigger language plpgsql set search_path = pg_catalog, shared as $$
begin
  if tg_op = 'UPDATE' then
    if (new.tried_at < old.tried_at
        or (coalesce(new.seen_at <= old.seen_at, old.seen_at is not null)
            and (new.seen_at, new.price_cents, new.ship_cents, new.stock, new.stock_state, new.days, new.known_cost_cents, new.up_cents)
                is distinct from (old.seen_at, old.price_cents, old.ship_cents, old.stock, old.stock_state, old.days, old.known_cost_cents, old.up_cents)))
       and not (coalesce(current_setting('app.fix_offers', true), '') = 'on' and pg_has_role(current_user, (select relowner from pg_class where oid = tg_relid), 'usage')) then return null; end if;
    new.gone_at := old.gone_at;
  else new.gone_at := null; end if;
  if new.outcome = 'gone' then new.gone_at := coalesce(new.gone_at, new.tried_at, now());
  elsif new.outcome in ('ok','partial') then new.gone_at := null; end if;
  return new;
end $$;
create trigger offer_rules before insert or update on shared.product_offers for each row execute function shared.offer_rules();

-- 一行：采了一次，看到了什么。成功和失败都留，只加不改，按月分，整月拿掉。
-- 走势图、断货多久、争议查证都读它。朋友方案里的“变化表”不用建。
-- 不写是哪一批、哪个团队要采的：这张表所有团队都能读，写了就把别的团队的名单漏出去。哪一批看 app.collect_log
create table shared.offer_obs (
  offer_id bigint not null, seen_at timestamptz not null,
  price_cents integer, ship_cents integer, stock integer, days smallint,
  outcome text not null check (outcome in ('ok','partial','gone','variant','wrong_zip','failed')),
  stock_state text, channel text, condition text, seller_id text, reason text,
  rank integer, rank_root smallint,              -- 大类排名，和是哪个大类（对到 shared.rank_roots）。判断过季要看每天的排名，过后补不回来
  primary key (offer_id, seen_at)                -- 同一份结果交两次，第二次自动不加
) partition by range (seen_at);

-- 四十来个大类的名字。排名那一列只存编号，不然一千多万行每行都重复一遍名字
create table shared.rank_roots (id smallint generated always as identity primary key, name text not null unique check (name <> ''));
-- 评分、评论数、最近一次的排名。常变，所以不放进商品资料，也不进列表
create table shared.product_signals (
  product_id bigint primary key references shared.products,
  rating numeric(2,1) check (rating between 0 and 5), reviews integer, rank integer, rank_root smallint references shared.rank_roots, list_price_cents integer,
  seen_at timestamptz not null
) with (fillfactor = 70, autovacuum_vacuum_scale_factor = 0.02);

-- 写不进去的结果单独放，不让一条坏数据拖住整批
create table shared.collect_rejects (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(), why text not null, payload jsonb not null
);

-- 标题搜索专用：词和“哪些团队有它”放在一个索引里。300 万行，表 645MB、索引 56MB（实测）
create extension if not exists btree_gin;
create table shared.product_search (
  product_id bigint primary key references shared.products,
  team_ids integer[] not null default '{}',
  words tsvector not null
);
create index product_search_gin on shared.product_search using gin (team_ids, words);
-- 网页账号不能直接读这张表（里面有别的团队的编号），只能通过下面的函数，团队由数据库自己认。
-- 列表页搜标题分步走，每一步都有上限，顺序一定对（写法和核对脚本在“docs/plan/11-queries.md”）：
--   1 沿排序看 3,000 行，用 titles_hit 挑，凑够一页就给
--   2 对得上的不到 1 万个：search_titles(词, 10001) 取全，和本团队取交集再排序
--   3 别的条件筛出来不到 2 万个：先筛，再用 titles_hit 挑
--   4 沿排序看 2 万行；还不够，才用不设上限的 search_titles 取整个交集
-- p_cap 只用来数“是不是超过 1 万个”。传了上限的结果不许接着筛选和排序，会漏掉最新的
create function app.search_titles(p_query text, p_cap integer default null) returns setof bigint
  language sql stable security definer set search_path = pg_catalog, app, shared
  begin atomic
    select product_id from shared.product_search
     where team_ids @> array[app.current_team()::integer] and words @@ websearch_to_tsquery('english', p_query)
     limit p_cap;
  end;
create function app.titles_hit(p_ids bigint[], p_query text) returns setof bigint
  language sql stable security definer set search_path = pg_catalog, app, shared
  begin atomic
    select product_id from shared.product_search
     where product_id = any (p_ids) and team_ids @> array[app.current_team()::integer] and words @@ websearch_to_tsquery('english', p_query);
  end;
grant execute on function app.search_titles(text, integer), app.titles_hit(bigint[], text) to eqe_g_team;
-- 看全部团队时用这两个，只有 eqe_g_all 能调。列表照旧每个团队各取一段再合起来
create function app.search_titles_all(p_query text, p_cap integer default null) returns setof bigint
  language sql stable security definer set search_path = pg_catalog, app, shared
  begin atomic
    select product_id from shared.product_search where team_ids <> '{}' and words @@ websearch_to_tsquery('english', p_query) limit p_cap;
  end;
create function app.titles_hit_all(p_ids bigint[], p_query text) returns setof bigint
  language sql stable security definer set search_path = pg_catalog, app, shared
  begin atomic
    select product_id from shared.product_search where product_id = any (p_ids) and words @@ websearch_to_tsquery('english', p_query);
  end;
grant execute on function app.search_titles_all(text, integer), app.titles_hit_all(bigint[], text) to eqe_g_all;

-- 商品资料变了，搜索的词跟着变。由触发器做，采集不用记得
create function shared.words_follow() returns trigger language plpgsql security definer set search_path = pg_catalog, shared as $$
begin
  insert into shared.product_search as s (product_id, words)
    values (new.id, to_tsvector('pg_catalog.english', coalesce(new.brand, '') || ' ' || coalesce(new.title, '')))
    on conflict (product_id) do update set words = excluded.words where s.words is distinct from excluded.words;
  return null;
end $$;
create trigger words_follow_add after insert on shared.products for each row execute function shared.words_follow();
create trigger words_follow_change after update of title, brand on shared.products for each row
  when (old.title is distinct from new.title or old.brand is distinct from new.brand) execute function shared.words_follow();

-- 要抄进商品库列表的。五种情况由触发器记一笔，程序不用记得：值变了、亚马逊上没有了、品牌类目变了、审核要看的内容变了、团队新加了这个商品
-- 审核要看的内容变了也记，是因为采集接口碰不到团队的表：后台抄价格时顺手和上次审的比，不一样就排进重审
-- 后台每几秒取一批，按团队一个事务抄过去，抄完按取到的编号逐个删（不能删“编号小于等于最大的”，会删掉晚提交的）
create table shared.offer_touched (
  id bigint generated always as identity primary key, product_id bigint not null
) with (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 5000);
grant select, delete, update (product_id) on shared.offer_touched to eqe_g_worker;     -- 有 update 才能用 skip locked 领
create function shared.touch() returns trigger language plpgsql security definer set search_path = pg_catalog, shared as $$
begin
  if tg_table_name = 'products' then insert into shared.offer_touched (product_id) values (new.id);
  else insert into shared.offer_touched (product_id) values (new.product_id); end if;
  return null;
end $$;
create trigger touch_add after insert on shared.product_offers for each row
  when (new.for_team is null and (new.seen_at is not null or new.gone_at is not null)) execute function shared.touch();
create trigger touch_change after update on shared.product_offers for each row
  when (new.for_team is null and (old.price_cents, old.ship_cents, old.stock, old.stock_state, old.days, old.up_cents, old.gone_at is null)
        is distinct from (new.price_cents, new.ship_cents, new.stock, new.stock_state, new.days, new.up_cents, new.gone_at is null)) execute function shared.touch();
create trigger touch_product after update of brand_key, category_id, review_hash on shared.products for each row
  when ((old.brand_key, old.category_id, old.review_hash) is distinct from (new.brand_key, new.category_id, new.review_hash)) execute function shared.touch();

-- ===== 四、商品库列表：一个团队的一个商品一行，只放列表要显示和筛选的，约 150 字节 =====
create table app.team_products (
  id bigint generated always as identity primary key,
  team_id bigint not null references app.teams,
  product_id bigint references shared.products,
  own_key text collate "C",                      -- 跟卖填 GTIN，自建填自己的货号
  brand_key text collate "C", category_id bigint,
  cost_cents integer, up_cents integer, stock integer, days smallint,
  state text not null default 'waiting' check (state in ('waiting','decide','pass','reject')),      -- 等审核、等人决定、能上、不能上
  state_at timestamptz not null default now(), state_reason text,
  live_shops integer not null default 0, sold_30 integer not null default 0,
  added_at timestamptz not null default now(),   -- 加进来的时间，以后不变。默认按它排
  check (num_nonnulls(product_id, own_key) = 1)
) with (fillfactor = 85, autovacuum_vacuum_scale_factor = 0.02);
create unique index team_products_product on app.team_products (product_id, team_id) where product_id is not null;
create unique index team_products_own on app.team_products (team_id, own_key) where own_key is not null;
create index tp_added on app.team_products (team_id, added_at desc, id desc);
create index tp_state on app.team_products (team_id, state, state_at desc, id desc);
create index tp_brand on app.team_products (team_id, brand_key, id desc);
create index tp_category on app.team_products (team_id, category_id, id desc);
create index tp_sold on app.team_products (team_id, sold_30 desc, id desc);
create index tp_cost on app.team_products (team_id, cost_cents, id) where cost_cents is not null;
create index tp_up on app.team_products (team_id, up_cents desc, id desc) where up_cents > 0;
call app.team_table('team_products', 'insert, update, delete');
-- 加进来或拿掉商品时，搜索表里“哪些团队有它”跟着变，新加的再记一笔等着抄价格。由触发器做，程序不用记得
-- 导入名单先按商品编号排好，每 500 个单独提交：两个团队同时加同一批才不会互相等死，采集也不会被一个大事务堵住
-- 采集改资料、网页补新 ASIN 也一样，先排好再写
create function app.team_products_follow() returns trigger language plpgsql security definer set search_path = pg_catalog, app, shared as $$
begin
  if tg_op = 'INSERT' then
    with k as materialized (select s.product_id, n.team_id::integer as t from rows_in n join shared.product_search s on s.product_id = n.product_id order by s.product_id, n.team_id for no key update of s)
      update shared.product_search s set team_ids = s.team_ids || a.t from (select product_id, array_agg(t) as t from k group by product_id) a
       where s.product_id = a.product_id and not s.team_ids @> a.t;
    insert into shared.offer_touched (product_id) select distinct product_id from rows_in where product_id is not null;
  else
    with k as materialized (select s.product_id, o.team_id::integer as t from rows_out o join shared.product_search s on s.product_id = o.product_id order by s.product_id, o.team_id for no key update of s)
      update shared.product_search s set team_ids = array(select x from unnest(s.team_ids) x where x <> all (a.t)) from (select product_id, array_agg(t) as t from k group by product_id) a
       where s.product_id = a.product_id;
  end if;
  return null;
end $$;
create trigger follow_add after insert on app.team_products referencing new table as rows_in for each statement execute function app.team_products_follow();
create trigger follow_drop after delete on app.team_products referencing old table as rows_out for each statement execute function app.team_products_follow();
create trigger who_is_fixed before update of team_id, product_id, own_key on app.team_products for each row
  when ((old.team_id, old.product_id, old.own_key) is distinct from (new.team_id, new.product_id, new.own_key)) execute function app.deny('是哪个团队的哪个商品，加进来以后不能改');
-- 把价格抄进列表，只有这一处。先锁再读：几个后台同时抄时，慢的那个不会用旧价盖掉新价。state 由后台按团队的规则另算
create function app.copy_offers(p_ids bigint[], p_zip text) returns integer language plpgsql as $$
declare n integer;
begin
  perform 1 from app.team_products where team_id = app.current_team() and product_id = any (p_ids) order by product_id for no key update;
  update app.team_products t set cost_cents = o.cost_cents, up_cents = o.up_cents, stock = o.stock, days = o.days, brand_key = p.brand_key, category_id = p.category_id
    from shared.products p left join shared.product_offers o on o.product_id = p.id and o.zip = p_zip and o.for_team is null
   where t.team_id = app.current_team() and t.product_id = any (p_ids) and p.id = t.product_id
     and (t.cost_cents, t.up_cents, t.stock, t.days, t.brand_key, t.category_id) is distinct from (o.cost_cents, o.up_cents, o.stock, o.days, p.brand_key, p.category_id);
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function app.copy_offers(bigint[], text) to eqe_g_worker;
-- 按涨价排，查询里写上 up_cents > 0，不要另写 nulls last。搜标题分步走时，这个条件要写在最里面那一层，不然用不上索引
-- 写查询时注意：有隔离在，like 'ABC%' 用不上索引，开头匹配要写 own_key ^@ 'ABC'；按成本排要写上 cost_cents is not null
-- “最近看过”不放这里：价格没变就不碰这一行，几点采的由这一页的 50 个去当前状态表取

-- 标签上的数字存好，不现场数（一百多万个商品现场数要半秒）
create table app.list_counts (
  team_id bigint not null references app.teams, list text not null, tab text not null,
  n integer not null, counted_at timestamptz not null, primary key (team_id, list, tab)
);
call app.team_table('list_counts', 'insert, update, delete');

-- ===== 五、采集排队 =====
create table app.collect_batches (
  id bigint generated always as identity primary key,
  team_id bigint not null references app.teams, shop_id bigint,
  no text check (no <> ''),                      -- 给人看的批次号，带年份：C20270103-01。不带年份，第二年会重
  kind text not null check (kind in ('review','upload','recollect','keyword','seller','daily','selection','audit')),
  lane smallint not null check (lane in (0,1,2)),           -- 0 审单，1 人点的，2 每天例行
  state text not null default 'filling' check (state in ('filling','running','stopped','cancelled','done')),
  n_total integer not null default 0, n_reused integer not null default 0, n_got integer not null default 0,
  n_partial integer not null default 0, n_missing integer not null default 0, n_failed integer not null default 0,
  zip text check (zip ~ '^[0-9]{5}$'), needs_shot boolean not null default false,        -- 要不要截图
  expand_variants smallint not null default 0 check (expand_variants in (0,1,2)),        -- 同款：0 不补，1 要补，2 补过了
  source_file text, filled_rows integer not null default 0, bad_rows integer not null default 0,     -- 十万行的名单分块排，断了从 filled_rows 接着排
  bad_sample text[] not null default '{}' check (cardinality(bad_sample) <= 100),        -- 认不出的前 100 个，页面要说得出是哪几个
  with_detail boolean not null default true,     -- 关键词、卖家搜到以后，要不要再采详情
  bumped_at timestamptz,                         -- 几点点的“优先采”。同一个团队、同一档里，点过的排前面
  hidden_at timestamptz,                         -- 从列表里收起来，不删
  created_by text, created_at timestamptz not null default now(), finished_at timestamptz,
  unique (team_id, id), unique (team_id, no), foreign key (team_id, shop_id) references app.shops (team_id, id)
) with (fillfactor = 70);
create index collect_batches_open on app.collect_batches (lane, team_id, id) where state = 'running';   -- 停一批只改一行
call app.team_table('collect_batches', 'insert, update');
create policy collector on app.collect_batches for all to eqe_g_collect using (true) with check (true);
grant select, update (state, n_reused, n_got, n_partial, n_missing, n_failed, finished_at) on app.collect_batches to eqe_g_collect;
create trigger batch_ended before update of state on app.collect_batches for each row
  when (old.state in ('cancelled','done') and new.state <> old.state) execute function app.deny('这一批已经结束，不能再改状态');
-- 收尾要看计数够不够总数，不能看“排队里空了没有”：两个最后的结果同时交，会谁都看不到空

-- 两种活共用一个发号器：采集程序报失败时只带编号，编号重了会动错行
create sequence shared.collect_job_ids;
grant usage on sequence shared.collect_job_ids to eqe_g_team, eqe_g_worker, eqe_g_collect;
-- 只放还没采完的，采完就删。所以它一直很小，领活一直快
create table app.collect_queue (
  id bigint primary key default nextval('shared.collect_job_ids'),
  team_id bigint not null, batch_id bigint not null, offer_id bigint not null,
  need_after timestamptz not null,                -- 这个时间以后采到的才算数
  ready_at timestamptz not null default now(),    -- 几点以后能领；领走时推后 10 分钟，兼作租约
  lease integer not null default 0, tries smallint not null default 0, worker text, reason text,
  unique (batch_id, offer_id), foreign key (team_id, batch_id) references app.collect_batches (team_id, id)
) with (fillfactor = 50, autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 5000);
call app.team_table('collect_queue', 'insert, update, delete');
create policy collector on app.collect_queue for all to eqe_g_collect using (true) with check (true);
grant select, delete, update (ready_at, lease, tries, worker, reason) on app.collect_queue to eqe_g_collect;

-- 一批里每个商品最后怎么样：点批次号看的就是它，也写明没采到的原因。每天例行的只写没采到的，不然太大
create table app.collect_log (
  team_id bigint not null, batch_id bigint not null, offer_id bigint not null,
  outcome text not null check (outcome in ('reused','ok','partial','gone','variant','wrong_zip','failed')),
  reason text, tries smallint not null default 0, seen_at timestamptz,        -- 用的是几点采的，对到 offer_obs
  done_at timestamptz not null default now(),
  foreign key (team_id, batch_id) references app.collect_batches (team_id, id)
) partition by range (done_at);
create index collect_log_batch on app.collect_log (batch_id, outcome, offer_id);
call app.team_table('collect_log', '');
create policy collector on app.collect_log for insert to eqe_g_collect with check (true);
grant insert on app.collect_log to eqe_g_collect, eqe_g_worker;     -- 排队时“刚采过、直接用”的由后台记，和排队、进度在同一个事务里

-- 关键词、卖家：一行一个要搜的，搜到的 ASIN 再排进 collect_queue
create table app.collect_searches (
  id bigint primary key default nextval('shared.collect_job_ids'), team_id bigint not null, batch_id bigint not null,
  kind text not null check (kind in ('keyword','seller')), query jsonb not null,
  state text not null default 'waiting' check (state in ('waiting','running','queuing','done','failed')), found integer,   -- queuing：搜完了，搜到的还没排进去，这时一批不能收尾
  pages_done smallint not null default 0, truncated boolean not null default false,        -- 亚马逊只给看前面几十页，被截断了要告诉人
  ready_at timestamptz not null default now(), lease integer not null default 0, tries smallint not null default 0, worker text, reason text,
  unique (team_id, id), foreign key (team_id, batch_id) references app.collect_batches (team_id, id)
);
create index collect_searches_batch on app.collect_searches (batch_id, id);
call app.team_table('collect_searches', 'insert, update, delete');
create policy collector on app.collect_searches for all to eqe_g_collect using (true) with check (true);
grant select, update (state, found, pages_done, truncated, ready_at, lease, tries, worker, reason) on app.collect_searches to eqe_g_collect;
-- 一次搜索搜到的一个商品：第几页第几个，是不是广告
create table app.collect_found (
  team_id bigint not null, search_id bigint not null, product_id bigint not null references shared.products,
  page_no smallint not null, rank integer not null, sponsored boolean not null default false, title text, image text, price_cents integer, found_at timestamptz not null default now(),
  primary key (search_id, product_id), foreign key (team_id, search_id) references app.collect_searches (team_id, id) on delete cascade
);
call app.team_table('collect_found', '');
create policy collector on app.collect_found for insert to eqe_g_collect with check (true);
grant insert on app.collect_found to eqe_g_collect;
-- 一批里一个商品的截图。文件在数据文件夹里，按编号存，不用批次名和 ASIN 拼
create table app.collect_shots (
  team_id bigint not null, batch_id bigint not null, offer_id bigint not null,
  state text not null default 'waiting' check (state in ('waiting','ready','none')), reason text,
  seen_at timestamptz, file text, bytes integer, made_at timestamptz,          -- seen_at 对到 offer_obs：这张图是哪一次采的
  primary key (batch_id, offer_id), foreign key (team_id, batch_id) references app.collect_batches (team_id, id),
  check (state <> 'ready' or num_nulls(file, seen_at) = 0), check (state <> 'none' or reason is not null)
);
create index collect_shots_open on app.collect_shots (batch_id) where state = 'waiting';
call app.team_table('collect_shots', 'insert, update');
create policy collector on app.collect_shots for all to eqe_g_collect using (true) with check (true);
grant select, update (state, reason, seen_at, file, bytes, made_at) on app.collect_shots to eqe_g_collect;
grant delete on app.collect_shots to eqe_g_worker;                  -- 到期清理：先删图，再删行

grant select, insert, update on shared.products, shared.product_details, shared.product_offers, shared.product_signals to eqe_g_collect;
grant select, insert on shared.offer_obs, shared.collect_rejects, shared.rank_roots to eqe_g_collect;
grant select on shared.products, shared.product_details, shared.product_offers, shared.offer_obs, shared.product_signals, shared.rank_roots to eqe_g_team, eqe_g_all;
grant select on shared.collect_rejects to eqe_g_all;            -- 原文里可能有别的团队在采什么，团队自己看不到
-- 网页加一个新 ASIN 时，只能补一个空的编号，改不了资料
grant insert (source, site, asin) on shared.products to eqe_g_team;
grant insert (product_id, zip, for_team) on shared.product_offers to eqe_g_team;

-- ===== 六、在线商品，也是 SKU 登记簿：一家店的一个 SKU 一行，永不删 =====
create table app.listings (
  id bigint generated always as identity primary key,
  team_id bigint not null, shop_id bigint not null,
  sku text collate "C" not null check (sku <> ''),
  -- 货源：这个 SKU 是哪个商品。并行期由旧登记簿每小时同步过来
  minted boolean not null default false,          -- 是不是系统发的 12 位码
  source_kind text check (source_kind in ('amazon','match','own','1688')),   -- 空是不知道。不许看 SKU 长得像 ASIN 就猜
  product_id bigint references shared.products, own_key text collate "C",
  source_by text check (source_by in ('legacy','mint','person')),
  replaces_id bigint, replaced_at timestamptz,
  dead_at timestamptz, dead_reason text check (dead_reason in ('delete_verified','sku_locked','upc_conflict','sku_update','sku_update_failed')),
  -- 我们的决定。缺省只看不动：知道货源不等于可以动它
  want text not null default 'watch' check (want in ('watch','sell','stop')),
  locked_at timestamptz, locked_by text,         -- 人锁住的价和库存，自动维护不碰。和 want 分开：锁住的照样在卖，断货、违规该删的照删
  -- 平台说的。没变就不写这一行
  seen_state text not null default 'never' check (seen_state in ('never','live','off')),
  published text, lifecycle text,                -- 沃尔玛的原话：发布状态、生命周期。seen_state 由这两样算出来
  reasons text[], problem_codes text[],          -- 不在架的原因原文（全部），和归好类的代码（全部）。删不删要看全部原因，不能只看第一条
  walmart_type text, upc text collate "C", gtin text collate "C", wpid text collate "C",         -- 沃尔玛认的类目和编号
  item_id text, title text, price_cents integer, stock integer, missing_since timestamptz, gone_confirmed_at timestamptz,
  stock_missed_at timestamptz,                   -- 这一轮没读到库存的才写。没变就不写这一行，所以“读到了没变”看店铺上的 stock_checked_from
  -- 平台最近一次接受的改动。下一次拉回来之前，预览和自动维护都先看它
  set_price_cents integer, set_stock integer, set_at timestamptz, set_by text,
  problem text,                                  -- 列表上显示的那一个主要原因
  extra jsonb,                                   -- 平台给的、只在导出里用的几样：货架类目、平台自己的同款组号和同款属性
  sold_30 integer not null default 0,
  first_seen_at timestamptz not null default now(),
  moved_at timestamptz,                          -- 这家店换到别的团队了，这一行只留作历史。码跟着店走，在新团队那边重新登记
  unique (team_id, id), unique (shop_id, sku),
  foreign key (team_id, shop_id) references app.shops (team_id, id),
  foreign key (team_id, replaces_id) references app.listings (team_id, id),
  check ((dead_at is null) = (dead_reason is null)), check ((locked_at is null) = (locked_by is null)),
  check (not minted or (sku ~ '^[2-9A-HJKMNP-TV-Z]{12}$' and sku ~ '[A-Z]')),          -- 和旧系统同一套 30 个字符，没有 0 O 1 I L U。至少一个字母，和沃尔玛 12 位商品编号分得开
  check (source_by is distinct from 'mint' or num_nonnulls(product_id, own_key) = 1)   -- 自己发的码一定说得出货源
) with (fillfactor = 85, autovacuum_vacuum_scale_factor = 0.02);
create unique index listings_minted on app.listings (sku) where minted and moved_at is null;    -- 系统发的码全库不重复，作废的也不许别的店再用
create unique index listings_one_live on app.listings (shop_id, product_id)
  where minted and product_id is not null and dead_at is null and replaced_at is null;         -- 同店同货源只有一个活码
create unique index listings_one_live_own on app.listings (shop_id, own_key)
  where minted and own_key is not null and dead_at is null and replaced_at is null;            -- 跟卖和自建也一样
create unique index listings_one_heir on app.listings (replaces_id) where replaces_id is not null and dead_at is null;   -- 一个旧码只有一个接替的
-- 改码的顺序：先给旧码写 replaced_at，再插新码。从旧登记簿同步也按这个顺序：先作废的，再在换的，最后活的；
-- 这边已经作废、旧登记簿还活着的，保留这边的 dead_at
create index listings_list on app.listings (team_id, first_seen_at desc, id desc);
create index listings_product on app.listings (product_id, team_id) where product_id is not null;
create index listings_sku on app.listings (team_id, sku);
create index listings_item on app.listings (team_id, item_id) where item_id is not null;
create function app.listings_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception '登记永不删除' using errcode = 'check_violation'; end if;
  if new.sku <> old.sku or new.shop_id <> old.shop_id then raise exception 'SKU 登记以后不能改名、不能换店' using errcode = 'check_violation'; end if;
  if old.minted and not new.minted then raise exception '系统发的码不能改成不是' using errcode = 'check_violation'; end if;
  if old.moved_at is not null and new.moved_at is null then raise exception '换走的店不能在这边接着用' using errcode = 'check_violation'; end if;
  if old.dead_at is not null and new.dead_at is distinct from old.dead_at then raise exception '作废的码不能复活' using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger listings_guard before update of sku, shop_id, minted, dead_at, moved_at or delete on app.listings for each row execute function app.listings_guard();
call app.team_table('listings', 'insert, update');

-- 一次改多行的（收回执、拉在线商品、同步登记簿），同一个事务里先调它再改。改价和改库存两批同时收回执，才不会互相等死
create function app.lock_listings(p_ids bigint[]) returns void language sql
  begin atomic select 1 from app.listings where team_id = app.current_team() and id = any (p_ids) order by id for no key update; end;
grant execute on function app.lock_listings(bigint[]) to eqe_g_team;
-- 改码失败要退回时：先作废新码，再清旧码的 replaced_at

-- 一家店有几个仓时，每个仓各有多少货。listings.stock 是在用的那个仓的数。没变不写，几点读过看店铺上的 stock_checked_from
create table app.listing_nodes (
  team_id bigint not null, listing_id bigint not null, node text not null check (node <> ''),
  stock integer,                                 -- 空是没读到
  changed_at timestamptz not null default now(),
  primary key (listing_id, node), foreign key (team_id, listing_id) references app.listings (team_id, id)
);
call app.team_table('listing_nodes', 'insert, update, delete');

-- 平台说过什么：状态变一次加一行
create table app.listing_changes (
  id bigint generated always as identity primary key, team_id bigint not null, listing_id bigint not null,
  at timestamptz not null default now(), what text not null, old text, new text, seen_by text not null,
  foreign key (team_id, listing_id) references app.listings (team_id, id)
);
create index listing_changes_of on app.listing_changes (listing_id, id desc);
call app.team_table('listing_changes', 'insert');

-- 同款组号：一家店里一族商品一个号，发出去就不能变，永不删。旧系统发过的要先原样搬进来，不然同一族会被拆成两组
create table app.variant_groups (
  shop_id bigint not null, family_key text collate "C" not null, team_id bigint not null, group_code text collate "C" not null,   -- family_key 只在库里查，不发给平台
  created_at timestamptz not null default now(), primary key (shop_id, family_key), unique (shop_id, group_code),
  foreign key (team_id, shop_id) references app.shops (team_id, id)
);
call app.team_table('variant_groups', 'insert');

-- 一个 UPC 一行，全库唯一，归一个团队。用过的不删
create table app.upcs (
  upc text collate "C" primary key check (upc ~ '^[0-9]{12}$'), team_id bigint not null references app.teams,
  state text not null default 'free' check (state in ('free','held','used','burned')),
  listing_id bigint, at timestamptz not null default now(),
  -- 领给了哪家店的哪个商品。同店同商品再上，必须用回原来的号，换新号平台必拒；登记作废了也要靠这两列找回来
  shop_id bigint, product_id bigint references shared.products, own_key text collate "C",        -- 跟卖、自建的没有商品编号，记自己的货号
  why text check (why in ('conflict','deleted','locked','bad_prefix')),      -- 为什么作废
  put_on date not null default current_date,     -- 哪天放进来的。先进先用
  foreign key (team_id, listing_id) references app.listings (team_id, id), foreign key (team_id, shop_id) references app.shops (team_id, id),
  check (upc ~ '^[016789]' or state = 'burned'),                             -- 首位是 2 到 5 的沃尔玛不收
  check ((state = 'burned') = (why is not null)), check (num_nonnulls(product_id, own_key) < 2),
  check (state <> 'held' or (shop_id is not null and num_nonnulls(product_id, own_key) = 1))         -- 有登记的也要写店和商品：登记作废以后只能靠这两样找回原来的号
);
create index upcs_free on app.upcs (team_id, put_on, upc) where state = 'free';
create index upcs_owner on app.upcs (shop_id, product_id) where product_id is not null;      -- 领号先查这两个
create index upcs_owner_own on app.upcs (shop_id, own_key) where own_key is not null;
call app.team_table('upcs', 'insert, update');

-- ===== 七、订单：主表存好状态和排序时间，打开时不再现场算 =====
create table app.orders (
  id bigint generated always as identity primary key,
  team_id bigint not null, shop_id bigint not null, po text collate "C" not null, customer_order_no text collate "C",
  ordered_at timestamptz, first_seen_at timestamptz not null default now(),
  sort_at timestamptz generated always as (coalesce(ordered_at, first_seen_at)) stored,
  -- 下面四样由 app.recalc_orders 一处算，别处不许写
  status text not null default 'new', review text, total_cents integer, version integer not null default 0,
  unique (team_id, id), unique (shop_id, po), foreign key (team_id, shop_id) references app.shops (team_id, id)
);
create index orders_list on app.orders (team_id, sort_at desc, id desc);
create index orders_review on app.orders (team_id, review, sort_at desc, id desc) where review is not null;   -- 只收待审的，很小
create index orders_po on app.orders (team_id, po);
create index orders_customer on app.orders (team_id, customer_order_no);
call app.team_table('orders', 'insert, update');

create table app.order_lines (
  id bigint generated always as identity primary key,
  team_id bigint not null, order_id bigint not null,
  line_no text not null check (line_no <> ''),     -- 平台没给行号要报出来，不能悄悄并成一行
  sku text collate "C" not null, product_id bigint references shared.products, title text,
  qty integer check (qty >= 0),                    -- 空是没读到，不当成 1
  goods_cents integer,                             -- 整行的商品金额，不是单价：买 2 件，沃尔玛给的就是 2 件的钱。空是没拿到，不是 0
  status text not null default 'new' check (status in ('new','created','acknowledged','shipped','delivered','refund','cancelled')),   -- 平台说的。平台没给，或给了不认识的，记 new，并把原文报出来
  verdict text check (verdict in ('pass','reject','unsure','waiting')),   -- 机器说的。空是还没审过，和“通过”是两回事
  decision text check (decision in ('approved','rejected')),              -- 人定的，和机器的分开存
  unique (order_id, line_no), unique (team_id, id), foreign key (team_id, order_id) references app.orders (team_id, id)     -- 机审结论、人的决定、采购单都指着这一行
);
create index order_lines_sku on app.order_lines (team_id, sku);
create index order_lines_product on app.order_lines (team_id, product_id);
call app.team_table('order_lines', 'insert, update');

-- 改订单行、或者改 orders.ordered_at 的事务，三步：先 lock_orders，再改，最后 recalc_orders。待审要看下单时间在不在 3 天内，用详情接口改正了时间也要重算。
-- 拉订单也一样：先按订单号排好、插没见过的订单头（已有的什么都不做），再锁，再改。先改行再锁，会和拉订单互相等死
create function app.lock_orders(p_ids bigint[]) returns void language sql
  begin atomic select 1 from app.orders where team_id = app.current_team() and id = any (p_ids) order by id for no key update; end;
create function app.recalc_orders(p_ids bigint[]) returns integer language plpgsql as $$
declare n integer;
begin
  perform app.lock_orders(p_ids);
  update app.orders o set status = s.status, review = r.review, total_cents = s.total, version = o.version + 1
    from (select l.order_id,
                 count(coalesce(l.verdict, l.decision)) filter (where l.status in ('new','created','acknowledged')) = 0 as untouched,
                 -- 几行走得不一样快，整单算走得最慢的那一行，不然发了一半的单会从“待发货”里消失。取消的行不算，除非全取消了
                 coalesce((array['new','created','acknowledged','shipped','delivered','refund'])[min(array_position(array['new','created','acknowledged','shipped','delivered','refund'], l.status)) filter (where l.status <> 'cancelled')], 'cancelled') as status,
                 -- 待审页只收还没发货的。人定过的优先；没审过的算“等资料”，不能当成通过；几行不一样，取最要人动手的那个
                 case min(case when l.decision = 'approved' then 4 when l.decision = 'rejected' then 3
                               when l.verdict = 'unsure' then 1 when l.verdict = 'reject' then 3 when l.verdict = 'pass' then 4 else 2 end)
                      filter (where l.status in ('new','created','acknowledged'))
                      when 1 then 'decide' when 2 then 'waiting' when 3 then 'reject' when 4 then 'pass' end as review,
                 -- 有一行没拿到价，整单金额就是空，不给一个偏小的数
                 case when count(*) filter (where l.status <> 'cancelled') = count(l.goods_cents) filter (where l.status <> 'cancelled')
                      then (sum(l.goods_cents::bigint) filter (where l.status <> 'cancelled'))::integer end as total
            from app.order_lines l where l.team_id = app.current_team() and l.order_id = any (p_ids) group by l.order_id) s
         join app.orders b on b.team_id = app.current_team() and b.id = s.order_id,
         -- 机审只审最近 3 天的单。更早的、一行都没审过的不进待审页，不然启用一家店拉回 180 天，几百张老单会一直挂在“等资料”。
         -- 所以拉单时就给最近 3 天下单、没发货的新行写上 waiting，和订单行在同一个事务里，不等机审来写：写过 waiting 的不管过了几天都还在，机审停几天也不会丢单。漏写的只有 3 天内看得到，过了 3 天，下一次重算就从待审页消失，机审也不会再挑到它
         lateral (select case when s.untouched and b.sort_at < now() - interval '3 days' then null else s.review end as review) r
   where o.team_id = app.current_team() and o.id = s.order_id
     and (o.status, o.review, o.total_cents) is distinct from (s.status, r.review, s.total);
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function app.lock_orders(bigint[]), app.recalc_orders(bigint[]) to eqe_g_team;

-- ===== 八、操作：点一次一张单，清单逐个记 =====
create table app.runs (
  id bigint generated always as identity primary key, team_id bigint not null references app.teams,
  kind text not null, by_whom text not null, click_id uuid not null,      -- 点下去那一刻生成，断网重发用同一个
  month date not null default date_trunc('month', now() at time zone 'utc')::date,
  state text not null default 'draft' check (state in ('draft','queued','running','waiting','done','failed','stopped','expired')),
  attempt integer not null default 0, busy_key text, beat_at timestamptz, stop_at timestamptz,
  total integer, done integer not null default 0, skipped integer not null default 0, failed integer not null default 0,
  shop_id bigint, reason_code text, why text,    -- 没做成的原因：哪一种，和给人看的一句话
  stats jsonb not null default '{}',             -- 每种“没改”各几个，比如“运费没采到，3,000 个没改价”。没有它就没人知道
  created_at timestamptz not null default now(), started_at timestamptz, finished_at timestamptz, foreign key (team_id, shop_id) references app.shops (team_id, id), unique (team_id, id, month), unique (team_id, by_whom, click_id)
);
create unique index runs_busy on app.runs (team_id, busy_key) where busy_key is not null and state in ('queued','running');
create index runs_of_shop on app.runs (team_id, shop_id, kind, id desc);        -- 店铺页：每家店每件事最近一次的进度；开单前看这件事是不是已经在做
call app.team_table('runs', 'insert, update');
create trigger run_ended before update of state on app.runs for each row
  when (old.state in ('done','stopped','expired') and new.state <> old.state) execute function app.deny('这张单已经结束，卡住的旧线程不能把它改回来');
create table app.run_items (
  month date not null, run_id bigint not null, seq integer not null, team_id bigint not null,
  target_type text not null, target_key text not null, base jsonb, want jsonb,    -- 预览那一刻的值，和要改成的值
  state text not null default 'waiting' check (state in ('waiting','handed','accepted','refused','no_verdict','done','skipped','failed','stopped')),
  why text, primary key (month, run_id, seq),
  foreign key (team_id, run_id, month) references app.runs (team_id, id, month),
  check (state not in ('skipped','failed','refused','no_verdict') or why is not null)   -- 没成必须写原因
) partition by range (month);
call app.team_table('run_items', 'insert, update');
create trigger item_stopped before update on app.run_items for each row
  when (old.state = 'stopped' and new.state <> old.state) execute function app.deny('已经停了的，不能再往下做');

-- ===== 九、往平台提交：一本账，状态怎么走由数据库把关 =====
-- 总闸。恢复过备份就把代次加一，所有店自动变成“没放行”，核对完一家放一家
create table shared.submit_gate (only_row boolean primary key default true check (only_row),
  is_open boolean not null default false, epoch integer not null default 1, reason text);
insert into shared.submit_gate default values;
grant select on shared.submit_gate to eqe_g_team, eqe_g_all;        -- 程序自己开不了闸
-- 恢复备份以后：1 代次加一、关闸；2 去每家店查备份以后交过什么，库里没有的按旧代次补一批“准备提交”，再改成“不明”（只有这时候允许），
-- 之后照平常查编号、收口；3 核对完一家，把这家的 cleared_epoch 改成现在的代次

-- 限速：几个进程合起来数。网页、后台各数各的，加起来会超过沃尔玛的上限，整家店停一阵
create table shared.platform_calls (
  id bigint generated always as identity primary key, shop_id bigint not null references app.shops, bucket text not null, called_at timestamptz not null default clock_timestamp()
) with (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 5000);
create index platform_calls_of on shared.platform_calls (shop_id, bucket, called_at);
create table shared.platform_holds (                         -- 平台说“到几点再来”
  shop_id bigint not null references app.shops, bucket text not null, until_at timestamptz not null, primary key (shop_id, bucket));
grant select, insert, update on shared.platform_holds to eqe_g_worker;
-- 领一个名额。返回 0 是领到了，大于 0 是还要等多久。总闸和开关都通过以后再领。p_keep 是给人留的几个，自动批次用
create function shared.take_call(p_shop bigint, p_bucket text, p_cap integer, p_window interval, p_keep integer default 0) returns interval
  language plpgsql security definer set search_path = pg_catalog, shared as $$
declare t timestamptz; room integer := p_cap - p_keep; used integer; edge timestamptz;
begin
  if room < 1 then raise exception '留的名额不能大于等于上限'; end if;
  perform pg_advisory_xact_lock(hashtextextended(p_shop::text || ':' || p_bucket, 0));
  t := clock_timestamp();
  select until_at into edge from shared.platform_holds where shop_id = p_shop and bucket = p_bucket and until_at > t;
  if found then return edge - t; end if;
  delete from shared.platform_calls where shop_id = p_shop and bucket = p_bucket and called_at <= t - p_window;
  select count(*) into used from shared.platform_calls where shop_id = p_shop and bucket = p_bucket;
  if used < room then insert into shared.platform_calls (shop_id, bucket) values (p_shop, p_bucket); return interval '0'; end if;
  select called_at into edge from shared.platform_calls where shop_id = p_shop and bucket = p_bucket order by called_at offset used - room limit 1;
  return greatest(edge + p_window - t, interval '1 second');
end $$;
grant execute on function shared.take_call(bigint, text, integer, interval, integer) to eqe_g_worker;
-- 网页只在“测试连接”“换凭证”时连沃尔玛，只领得到这两种读的名额，而且只能是自己团队的店
create function shared.take_link_call(p_shop bigint, p_bucket text) returns interval
  language plpgsql security definer set search_path = pg_catalog, app, shared as $$
begin
  if p_bucket not in ('settings.partnerprofile','settings.shipnodes') then raise exception '网页只能测试连接' using errcode = 'check_violation'; end if;
  if not exists (select from app.shops where id = p_shop and team_id = app.current_team()) then raise exception '不是这个团队的店' using errcode = 'check_violation'; end if;
  return shared.take_call(p_shop, p_bucket, 5, interval '1 minute');     -- 换过去之前只许 5 个：官方 50，旧系统自己占 40，见 old/move.md 4.4 节。人点测试连接一次只用一个，够了。换过去以后要放宽，加一个迁移改这个数
end $$;
grant execute on function shared.take_link_call(bigint, text) to eqe_g_team;

create table app.submit_switches (
  team_id bigint not null, shop_id bigint not null,
  action text not null check (action in ('price','stock','price_stock','edit','list','match','resku','retire','delete')),
  is_on boolean not null default false, cleared_epoch integer,
  daily_cap integer check (daily_cap > 0), handed_over_at timestamptz, handed_over_by text,
  primary key (shop_id, action), foreign key (team_id, shop_id) references app.shops (team_id, id),
  check (not is_on or handed_over_at is not null),          -- 没确认旧系统已停同一个动作，开不了
  check (not is_on or action not in ('retire','delete') or daily_cap is not null)   -- 没填每天上限，删除和停用开不了
);
call app.team_table('submit_switches', 'insert, update');

create table app.submissions (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null,
  month date not null default date_trunc('month', now() at time zone 'utc')::date,
  action text not null check (action in ('price','stock','price_stock','edit','list','match','resku','retire','delete')),
  channel text not null check (channel in ('feed','direct')), endpoint text not null,
  epoch integer not null, item_count integer not null check (item_count > 0),
  content_hash bytea not null,                               -- 接口 + 目标 + 内容的指纹
  body_path text not null, good_until timestamptz,           -- 过了这个点不许再发（旧价格）
  state text not null default 'prepared' check (state in
    ('prepared','sending','unknown','sent','closed','refused','unconfirmed','not_sent','cancelled')),
  fact text,                                                 -- 这次变化凭什么。写完由触发器抄进流水并清空，下次必须重写
  posts smallint not null default 0 check (posts between 0 and 2),    -- 可能到过平台几次，最多 2
  token_hash bytea,                                          -- 当场那个线程的口令，开始发时写，以后不许改
  post_started_at timestamptz, probe1_at timestamptz, probe2_at timestamptz,     -- 时间都由数据库盖，程序填什么都不算
  http_status integer, feed_id text check (feed_id <> ''), deadline_at timestamptz, not_before timestamptz not null default now(),
  created_at timestamptz not null default now(), closed_at timestamptz,
  unique (team_id, id, month), foreign key (team_id, shop_id) references app.shops (team_id, id),
  check (state not in ('prepared','not_sent','cancelled') or posts = 0),    -- 可能到过平台的，永远不能说成“没发”
  check (state <> 'sent' or feed_id is not null),
  check (state not in ('sending','unknown','sent') or deadline_at is not null),    -- 没写期限的永远收不了口，商品一直占着，没人看得出来
  check (state <> 'closed' or channel = 'direct' or feed_id is not null),   -- 没拿到编号，只能等到期算“确认不了”
  check (state <> 'refused' or (posts = 1 and http_status is not null and http_status between 400 and 499 and http_status not in (401,403,408,429))),
  check ((state in ('closed','refused','unconfirmed','not_sent','cancelled')) = (closed_at is not null))
);
create unique index submissions_same on app.submissions (shop_id, endpoint, content_hash) where state in ('prepared','sending','unknown','sent');
create unique index submissions_one_sending on app.submissions (shop_id, endpoint) where state = 'sending';
create unique index submissions_feed on app.submissions (shop_id, feed_id) where feed_id is not null;
create index submissions_due on app.submissions (not_before) where state in ('prepared','sending','unknown','sent');
create index submissions_list on app.submissions (team_id, id desc);
call app.team_table('submissions', '');                     -- 网页只能看
grant insert, update (state, fact, posts, token_hash, probe1_at, probe2_at, http_status, feed_id, deadline_at, not_before, closed_at) on app.submissions to eqe_g_worker;

create table app.submission_items (
  month date not null, submission_id bigint not null, seq integer not null, team_id bigint not null,
  listing_id bigint not null, sku text not null, base jsonb, want jsonb not null, offer_seen_at timestamptz,
  set_by text, run_id bigint,                                -- 谁让交的、哪张单。待交清单落定就删，不记在这里以后查不到
  receipt text check (receipt in ('accepted','refused','absent','overdue','unreadable','unrecognized','unconfirmed','not_sent','cancelled')),
  receipt_note text, receipt_at timestamptz,                 -- 平台说的。“还在审核”不是拒绝，先空着，等有结论或到期
  error_code text, raw_status text,                          -- 主要的那个错误码；平台给的状态原文。逐条报错在 submission_errors
  effect text check (effect in ('effective','not_effective','not_judged')), effect_at timestamptz,   -- 店里实际
  primary key (month, submission_id, seq), foreign key (team_id, submission_id, month) references app.submissions (team_id, id, month)
) partition by range (month);
create index submission_items_history on app.submission_items (team_id, listing_id, month desc);
create trigger receipt_once before update on app.submission_items for each row
  when (old.receipt in ('accepted','refused') and new.receipt is distinct from old.receipt) execute function app.deny('平台明确说过的回执不许改');
call app.team_table('submission_items', '');
grant insert, update (receipt, receipt_note, receipt_at, error_code, raw_status, effect, effect_at) on app.submission_items to eqe_g_worker;
-- 平台的报错，一条一行。上架被拒要看全部字段才知道怎么改；整批退回的没有 seq
create table app.submission_errors (
  month date not null, id bigint generated always as identity, submission_id bigint not null, seq integer, team_id bigint not null,
  kind text, code text, field text, note text,
  primary key (month, id), foreign key (team_id, submission_id, month) references app.submissions (team_id, id, month)
) partition by range (month);
create index submission_errors_of on app.submission_errors (submission_id, seq);
call app.team_table('submission_errors', '');
grant insert on app.submission_errors to eqe_g_worker;
create function app.items_guard() returns trigger language plpgsql as $$
begin
  perform 1 from app.submissions s where (s.team_id, s.id, s.month) in (select distinct team_id, submission_id, month from rows_in) order by s.id for share;   -- 正在加的时候，发送要等
  if exists (select from rows_in n join app.submissions s on s.team_id = n.team_id and s.id = n.submission_id and s.month = n.month where s.state <> 'prepared') then
    raise exception '已经开始发的一批，不能再往里加' using errcode = 'check_violation'; end if;
  return null;
end $$;
create trigger items_guard after insert on app.submission_items referencing new table as rows_in for each statement execute function app.items_guard();

create table app.submission_events (
  id bigint generated always as identity primary key, team_id bigint not null, submission_id bigint not null,
  from_state text, to_state text not null, fact text not null, posts smallint not null, at timestamptz not null default clock_timestamp()
);
create index submission_events_of on app.submission_events (submission_id, id);
call app.team_table('submission_events', '');               -- 只有触发器能写，程序改不了流水

-- 待交清单：每个商品每种动作，最多一条等着、一条在路上。落定就删行
create table app.pending_changes (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null, listing_id bigint not null,
  action text not null, base jsonb, want jsonb not null, set_by text not null, run_id bigint, priority smallint not null default 0,
  submission_id bigint, created_at timestamptz not null default now(),
  foreign key (team_id, listing_id) references app.listings (team_id, id)
) with (fillfactor = 80, autovacuum_vacuum_scale_factor = 0.02);
create unique index pending_waiting on app.pending_changes (listing_id, action) where submission_id is null;
create unique index pending_on_way on app.pending_changes (listing_id, action) where submission_id is not null;
create index pending_pick on app.pending_changes (shop_id, action, priority desc, id) where submission_id is null;
create index pending_batch on app.pending_changes (submission_id) where submission_id is not null;
call app.team_table('pending_changes', 'insert, update, delete');
create trigger pending_locked before update or delete on app.pending_changes for each row
  when (old.submission_id is not null and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function app.deny('已经在路上的，只有后台能放');
create trigger pending_claim before insert or update of submission_id on app.pending_changes for each row
  when (new.submission_id is not null and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function app.deny('只有后台能把商品放上路');

-- 待删清单：一个商品一次“该删”或“该停用”。待交清单落定就删行，说不清当初为什么删；这里一直留着
create table app.removals (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null, listing_id bigint not null,
  action text not null check (action in ('retire','delete')),
  sources text[] not null check (cardinality(sources) > 0 and sources <@ array['out_of_stock','gone','wrong_item','used','channel','walmart_off','review','blocklist','sku_locked','returns','season','low_traffic','person']),
  reason text not null check (reason <> ''), detail jsonb,             -- 给人看的一句；全部依据（断货看了哪 15 天、沃尔玛的原话）
  state text not null default 'planned' check (state in ('planned','ready','sent','gone','no_effect','dropped','look')),
  state_why text, week date, wait_until timestamptz,                  -- 排在哪一周；SKU 锁死的，停用成功以后还要等 24 小时，这段时间一直留在 sent，到点才了结
  submission_id bigint, month date,
  made_by text not null, made_at timestamptz not null default now(), sent_at timestamptz, settled_at timestamptz,
  foreign key (team_id, listing_id) references app.listings (team_id, id), foreign key (team_id, shop_id) references app.shops (team_id, id),
  foreign key (team_id, submission_id, month) references app.submissions (team_id, id, month),
  check (state <> 'sent' or num_nulls(submission_id, month, sent_at) = 0),
  check (state not in ('no_effect','dropped','look') or state_why is not null),
  check ((state in ('gone','no_effect','dropped')) = (settled_at is not null))
);
-- 一个商品同时只有一条没了结的，几个来源合成一条。“要人看”也占着位子：人没说话，自动的不会再删它一遍
create unique index removals_one_open on app.removals (listing_id) where state in ('planned','ready','sent','look');
create index removals_list on app.removals (team_id, state, made_at desc, id desc);
create index removals_of on app.removals (listing_id, id desc);
call app.team_table('removals', 'insert, update');
create trigger removal_ended before update on app.removals for each row
  when (old.state in ('gone','no_effect','dropped')) execute function app.deny('已经了结的不能改，要删就另起一条');
create trigger removal_sent before update on app.removals for each row
  when ((new.state = 'sent' or old.state = 'sent') and new.state <> old.state and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function app.deny('发出去的和它的结果，只有后台能写');
create trigger removal_born before insert on app.removals for each row
  when (new.state not in ('planned','ready','look') and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function app.deny('新的一条只能从“计划”“等提交”或“要人看”开始');
create trigger removal_who before update of team_id, shop_id, listing_id on app.removals for each row
  when ((old.team_id, old.shop_id, old.listing_id) is distinct from (new.team_id, new.shop_id, new.listing_id)) execute function app.deny('说的是哪个商品，记下来以后不能改');

-- 每店每天发出去多少个删除、停用。只有触发器能写。按发出去那天算（标准时间），不按装批那天
create table app.destroy_days (
  team_id bigint not null, shop_id bigint not null, day date not null, action text not null, used integer not null default 0 check (used >= 0),
  primary key (shop_id, day, action), foreign key (team_id, shop_id) references app.shops (team_id, id));
call app.team_table('destroy_days', '');

-- 用建表账号的身份跑（流水和删除计数程序自己写不了），所以每一句都写明团队
create function app.submissions_guard() returns trigger language plpgsql security definer set search_path = pg_catalog, app, shared as $$
declare g shared.submit_gate%rowtype; s app.submit_switches%rowtype; n integer; done integer; t timestamptz := clock_timestamp(); destroys boolean := new.action in ('retire','delete');
begin
  if tg_op = 'INSERT' then
    if new.state <> 'prepared' or new.posts <> 0 or num_nonnulls(new.token_hash, new.post_started_at, new.probe1_at, new.probe2_at, new.feed_id, new.closed_at) > 0 then
      raise exception '新的一批只能从“准备提交”开始' using errcode = 'check_violation'; end if;
    if new.fact is null then raise exception '每次变化都要写明凭什么' using errcode = 'check_violation'; end if;
    return new;                                              -- 流水在插成功以后才写，见 submissions_born
  end if;
  if old.feed_id is not null and new.feed_id is distinct from old.feed_id then raise exception '平台给的编号不能改' using errcode = 'check_violation'; end if;
  if new.state <> 'sending' and old.deadline_at is not null and (new.deadline_at is null or new.deadline_at < old.deadline_at) then
    raise exception '期限只能往后推' using errcode = 'check_violation'; end if;

  if new.state = old.state then
    if new.posts <> old.posts then raise exception '状态没变，不许改发送次数' using errcode = 'check_violation'; end if;
    if new.token_hash is distinct from old.token_hash then raise exception '口令只在开始发时写' using errcode = 'check_violation'; end if;
    new.post_started_at := old.post_started_at;
    if new.probe1_at is distinct from old.probe1_at or new.probe2_at is distinct from old.probe2_at then
      if new.state <> 'unknown' then raise exception '没发过，谈不上查' using errcode = 'check_violation'; end if;
      if new.probe1_at is distinct from old.probe1_at then new.probe1_at := clock_timestamp(); end if;
      if new.probe2_at is distinct from old.probe2_at then new.probe2_at := clock_timestamp(); end if;
    end if;
    new.fact := null;
    return new;
  end if;

  if new.fact is null or new.fact is not distinct from old.fact then raise exception '每次变化都要写明凭什么' using errcode = 'check_violation'; end if;
  if (old.state, new.state) not in (('prepared','sending'),('prepared','unknown'),('prepared','not_sent'),('prepared','cancelled'),
      ('sending','prepared'),('sending','sent'),('sending','closed'),('sending','refused'),('sending','unknown'),
      ('unknown','sent'),('unknown','closed'),('unknown','sending'),('unknown','unconfirmed'),('sent','closed')) then
    raise exception '不许从 % 变成 %', old.state, new.state using errcode = 'check_violation'; end if;

  if new.state = 'sending' or old.state = 'prepared' and new.state = 'unknown' then
    select * into g from shared.submit_gate for share;       -- 关闸会等正在过闸的这一小步
    select * into s from app.submit_switches where team_id = new.team_id and shop_id = new.shop_id and action = new.action for share;
  end if;
  if new.state = 'sending' then
    if new.posts <> old.posts + 1 then raise exception '发送次数要加一' using errcode = 'check_violation'; end if;
    if g.is_open is not true or g.epoch <> new.epoch then raise exception '总闸关着，或这一批是恢复备份之前装的' using errcode = 'check_violation'; end if;
    if s.is_on is not true or s.cleared_epoch is distinct from g.epoch then raise exception '这家店的这个动作没有放行' using errcode = 'check_violation'; end if;
    if new.good_until < t then raise exception '这一批的数已经过期，要重新算' using errcode = 'check_violation'; end if;
    if new.token_hash is null then raise exception '开始发要写口令' using errcode = 'check_violation'; end if;
    if old.state = 'unknown' then                            -- 补交：只许当场那个线程，只许一次，先隔 30 秒查过两遍都没有
      if new.token_hash is distinct from old.token_hash
         or old.token_hash is distinct from sha256(convert_to(coalesce(current_setting('app.send_token', true), ''), 'utf8'))
         or old.probe1_at is null or old.probe2_at is null
         or old.probe2_at < old.probe1_at + interval '30 seconds' or old.probe2_at < t - interval '1 minute' then
        raise exception '不许补交：不是当场，或还没隔 30 秒查过两遍' using errcode = 'check_violation'; end if;
    end if;
    new.post_started_at := t;  new.probe1_at := null;  new.probe2_at := null;
  elsif old.state = 'prepared' and new.state = 'unknown' then  -- 恢复备份以后的补记：库里还是“准备提交”，其实发出去过
    if new.posts <> 1 or new.epoch >= g.epoch or s.cleared_epoch is not distinct from g.epoch then
      raise exception '只有恢复备份以后、这家店还没放行时，才能补记“可能发过”' using errcode = 'check_violation'; end if;
    new.token_hash := null;  new.post_started_at := null;  new.probe1_at := null;  new.probe2_at := null;
  else
    new.token_hash := old.token_hash;  new.post_started_at := old.post_started_at;  new.probe1_at := old.probe1_at;  new.probe2_at := old.probe2_at;
    if new.state = 'prepared' then                           -- 确定没连上，才能退回。补交时没连上不行：第一次那份可能已经到了
      if old.posts <> 1 or new.posts <> 0 then raise exception '之前可能到过平台，只能算不明' using errcode = 'check_violation'; end if;
      if old.token_hash is distinct from sha256(convert_to(coalesce(current_setting('app.send_token', true), ''), 'utf8')) then
        raise exception '只有当场发的那个线程能说没连上，别的只能算不明' using errcode = 'check_violation'; end if;
      if destroys then update app.destroy_days set used = used - new.item_count
         where team_id = new.team_id and shop_id = new.shop_id and action = new.action and day = (old.post_started_at at time zone 'utc')::date; end if;
    elsif new.posts <> old.posts then raise exception '发送次数只在开始发时加一' using errcode = 'check_violation'; end if;
    if new.state = 'unconfirmed' and (old.deadline_at is null or t < old.deadline_at) then
      raise exception '还没到期限，不能算“确认不了”' using errcode = 'check_violation'; end if;
  end if;

  if old.state = 'prepared' and new.state in ('sending','unknown') then      -- 第一次离开“准备提交”：清单要齐，每个都占住了
    select count(*), count(receipt) into n, done from app.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id;
    if n <> new.item_count then raise exception '清单有 % 个，总数写的是 %，对不上不许发', n, new.item_count using errcode = 'check_violation'; end if;
    if done > 0 then raise exception '已经写过结论（正在撤），不能再发' using errcode = 'check_violation'; end if;
    select count(distinct p.listing_id) into n from app.submission_items i join app.pending_changes p on p.listing_id = i.listing_id and p.action = new.action
     where i.team_id = new.team_id and i.month = new.month and i.submission_id = new.id and p.team_id = new.team_id and p.submission_id = new.id;
    if n <> new.item_count then raise exception '有商品没在待交清单里占住：% / %', n, new.item_count using errcode = 'check_violation'; end if;
    if destroys then                                         -- 发的这一刻算进今天的上限。补记的也算，只是不拦
      insert into app.destroy_days as d (team_id, shop_id, day, action, used) values (new.team_id, new.shop_id, (t at time zone 'utc')::date, new.action, new.item_count)
        on conflict (shop_id, day, action) do update set used = d.used + excluded.used returning used into n;
      if new.state = 'sending' and (s.daily_cap is null or n > s.daily_cap) then raise exception '超过这家店今天的删除上限' using errcode = 'check_violation'; end if;
    end if;
  end if;

  if new.closed_at is not null then                          -- 收口：每个商品都有结论，结论和发没发过对得上，占着的都放掉
    -- 平台的回执分段写，写完再另开一个事务收口：几个线程各写一半时，最后一个收口的才看得全。
    -- 撤销和过期不一样，要在一个事务里做完：先 select … where state = 'prepared' for update 锁住这一批，锁不到就不撤
    select count(*), count(*) filter (where receipt is not null and (receipt in ('not_sent','cancelled')) = (new.posts = 0)) into n, done
      from app.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id;
    if new.posts > 0 and n <> new.item_count then raise exception '清单有 % 个，总数写的是 %', n, new.item_count using errcode = 'check_violation'; end if;
    if done <> n then raise exception '还有商品没有结论，或结论和发没发过对不上：% / %', done, n using errcode = 'check_violation'; end if;
    if new.state = 'closed' and new.channel = 'direct' and exists (select from app.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id and receipt not in ('accepted','refused')) then
      raise exception '当场回结果的，要有明确的接受或拒绝才能收口' using errcode = 'check_violation'; end if;
    if exists (select from app.pending_changes where team_id = new.team_id and submission_id = new.id) then raise exception '还占着商品没放' using errcode = 'check_violation'; end if;
  end if;
  insert into app.submission_events (team_id, submission_id, from_state, to_state, fact, posts) values (new.team_id, new.id, old.state, new.state, new.fact, new.posts);
  new.fact := null;
  return new;
end $$;
create trigger submissions_guard before insert or update on app.submissions for each row execute function app.submissions_guard();
create function app.submissions_born() returns trigger language plpgsql security definer set search_path = pg_catalog, app as $$
begin
  insert into app.submission_events (team_id, submission_id, to_state, fact, posts) values (new.team_id, new.id, new.state, new.fact, new.posts);
  return null;
end $$;
create trigger submissions_born after insert on app.submissions for each row execute function app.submissions_born();

-- ===== 十、按月的小表：每天检查，提前三个月建好；到期整月拿掉 =====
create function shared.add_month(p_parent regclass, p_month date) returns text
  language plpgsql security definer set search_path = pg_catalog set lock_timeout = '3s' as $$
declare f date := date_trunc('month', p_month)::date; t date := (date_trunc('month', p_month) + interval '1 month')::date; s text; n text; bydate boolean;
begin
  perform pg_advisory_xact_lock(hashtext('shared.add_month'));       -- 两个后台同时来，后一个等一下
  select ns.nspname, c.relname || '_' || to_char(f, 'YYYYMM') into s, n from pg_class c join pg_namespace ns on ns.oid = c.relnamespace where c.oid = p_parent;
  if exists (select from pg_inherits where inhparent = p_parent and inhrelid = to_regclass(format('%I.%I', s, n))) then return n; end if;
  if to_regclass(format('%I.%I', s, n)) is not null then raise exception '% 已经摘下来了，不会自动挂回去', n; end if;
  select format_type(a.atttypid, a.atttypmod) = 'date' into bydate from pg_partitioned_table p join pg_attribute a on a.attrelid = p.partrelid and a.attnum = p.partattrs[0] where p.partrelid = p_parent;
  execute format('create table %I.%I (like %s including defaults including constraints)', s, n, p_parent);
  execute format('alter table %I.%I enable row level security', s, n);          -- 程序直接查小表什么都看不到
  -- 边界写死成标准时间，不随机器时区漂 8 小时
  if bydate then execute format('alter table %s attach partition %I.%I for values from (%L) to (%L)', p_parent, s, n, f, t);
  else execute format('alter table %s attach partition %I.%I for values from (%L) to (%L)', p_parent, s, n, f || ' 00:00+00', t || ' 00:00+00'); end if;
  return n;
end $$;
grant execute on function shared.add_month(regclass, date) to eqe_g_worker;
-- 整月拿掉：只认这五张，只许拿掉够旧的。留多久等所有者定，改这里的五个数
create function shared.drop_month(p_parent regclass, p_month date) returns text
  language plpgsql security definer set search_path = pg_catalog set lock_timeout = '3s' as $$
declare f date := date_trunc('month', p_month)::date; s text; n text; keep integer;
begin
  keep := case p_parent when 'shared.offer_obs'::regclass then 12 when 'app.collect_log'::regclass then 12 when 'app.run_items'::regclass then 6 when 'app.submission_items'::regclass then 24 when 'app.submission_errors'::regclass then 24 end;
  if keep is null then raise exception '这张表不按月拿' using errcode = 'check_violation'; end if;
  if f >= (date_trunc('month', now()) - make_interval(months => keep))::date then raise exception '还没到期，不许拿掉' using errcode = 'check_violation'; end if;
  select ns.nspname, c.relname || '_' || to_char(f, 'YYYYMM') into s, n from pg_class c join pg_namespace ns on ns.oid = c.relnamespace where c.oid = p_parent;
  if not exists (select from pg_inherits where inhparent = p_parent and inhrelid = to_regclass(format('%I.%I', s, n))) then return null; end if;
  execute format('alter table %s detach partition %I.%I', p_parent, s, n);
  execute format('drop table %I.%I', s, n);
  return n;
end $$;
grant execute on function shared.drop_month(regclass, date) to eqe_g_worker;
select shared.add_month(p, (date_trunc('month', now()) + make_interval(months => m))::date)
  from unnest(array['shared.offer_obs','app.collect_log','app.run_items','app.submission_items','app.submission_errors']::regclass[]) p, generate_series(-2, 3) m;

-- ===== 先不建的，到那一步再建。草稿在03-database.md里 =====
-- 共用的审核结论、公共黑名单：第 6 步商品库审核。类目准入和平台政策审一次大家用，团队自己的黑名单不写进来
-- 品牌和商品归哪家店：第 8 步分配。范围是一家公司还是一个团队，要等所有者说清团队是谁
-- 旧登记簿的副本和对账记录：接真店之前。行数变少就停，不许照着删
-- 店铺密钥、代理、用户、权限、规则设置：照朋友已有的表
