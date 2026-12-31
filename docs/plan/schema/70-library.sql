-- 模块 library：商品库。一个团队的一个商品一行，只放列表要显示和筛选的；标题搜索也归它。
-- 它只从 catalog 的公开视图抄，自己的表只有自己写。采集不知道有它。
-- 别的模块能用它的：
--   往列表上加一个数字：在自己的建表文件里 call library.add_metric(…)，加列和登记一次做完，不用改这里
--   拆掉自己那一块时把数字拿走：在拆它的那个迁移里 call library.drop_metric(…)，拿掉登记和列，和上面成对
--   把数字放进来：调 library/public.py 的 put_metric（跟卖、自建的用 put_metric_own）
--   把商品加进商品库：也从 library/public.py 进
-- 这个文件里别的函数只给本模块的程序调。
-- 加商品时：同一个事务里加行，给自己排一个任务，再喊一声 library.products_added。那个任务抄价格（copy_offers）、补词（refresh_words）、数几家店在卖；往列表放数的模块听到喊声，补上自己的数，没有的写 0。
-- 不许在加行的那一刻顺手抄：正好有别的事务在改价时，抄到的是旧价，而那边喊的时候这一行还没存好，两头都错过，会一直停在旧价。
-- catalog 喊“报价变了”“资料变了”时，听众按编号调 copy_offers 和 refresh_words。
-- 都能从头算一遍：把编号全给一遍，没变的不写。漏听了一声，靠每晚这一遍补上。

create schema library;
grant usage on schema library to eqe_g_team, eqe_g_all;
create extension if not exists btree_gin with schema public;

-- ===== 一、列表 =====
create table library.team_products (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams,
  product_id bigint references catalog.products,
  own_key text collate "C",                      -- 跟卖填 GTIN，自建填自己的货号
  site text,                                     -- 哪个站点的，和成本一起从 catalog 抄，成本就是这个站点的币种。跟卖、自建的是空。登记了第二个站点以后，按成本筛和排都要先定一个站点，按成本排的索引那时再加上站点重建
  brand_key text collate "C", category_id bigint,
  cost_cents integer, up_cents integer, stock integer, days smallint,
  state text not null default 'waiting' check (state in ('waiting','decide','pass','reject')),      -- 等审核、等人决定、能上、不能上
  state_at timestamptz not null default now(), state_reason text,
  live_shops integer, sold_30 integer,           -- 几家店在卖、30 天卖了几件。登记在 library.metrics，只有 put_metric 写得进。空是还没算，页面写“还没算”，不写 0
  added_at timestamptz not null default now(),   -- 加进来的时间，以后不变。默认按它排
  check (num_nonnulls(product_id, own_key) = 1)
) with (fillfactor = 85, autovacuum_vacuum_scale_factor = 0.02);
create unique index team_products_product on library.team_products (product_id, team_id) where product_id is not null;
create unique index team_products_own on library.team_products (team_id, own_key) where own_key is not null;
create index tp_added on library.team_products (team_id, added_at desc, id desc);
create index tp_state on library.team_products (team_id, state, state_at desc, id desc);
create index tp_brand on library.team_products (team_id, brand_key, id desc);
create index tp_category on library.team_products (team_id, category_id, id desc);
-- 每天会变的列只许这三个有索引，因为页面要按它们排：卖得多、成本、涨价。改一次要多写几处，不许再加第四个
create index tp_sold on library.team_products (team_id, sold_30 desc nulls last, id desc);            -- 还没算的排最后。查询也要写 desc nulls last，少写就用不上
create index tp_cost on library.team_products (team_id, cost_cents, id) where cost_cents is not null;
create index tp_up on library.team_products (team_id, up_cents desc, id desc) where up_cents > 0;
-- 站点、别的模块算的数字、涨了多少，不在这张名单里：以后加的列也一样，不写进来就只有下面的函数能写
call core.team_table('library.team_products', 'insert (team_id, product_id, own_key, brand_key, category_id, cost_cents, stock, days, state, state_at, state_reason), delete, update (state, state_at, state_reason, brand_key, category_id, cost_cents, stock, days)');
create trigger who_is_fixed before update of team_id, product_id, own_key on library.team_products for each row
  when ((old.team_id, old.product_id, old.own_key) is distinct from (new.team_id, new.product_id, new.own_key)) execute function core.deny('是哪个团队的哪个商品，加进来以后不能改');
-- 把价格抄进列表，只有这一处。先锁再读：几个后台同时抄时，慢的那个不会用旧价盖掉新价。state 由后台按团队的规则另算
create function library.copy_offers(p_ids bigint[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare n integer;
begin
  perform 1 from library.team_products where team_id = core.current_team() and product_id = any (p_ids) order by product_id for no key update;
  update library.team_products t set site = p.site, cost_cents = o.cost_cents, up_cents = o.up_cents, stock = o.stock, days = o.days, brand_key = p.brand_key, category_id = p.category_id
    from catalog.pub_products p left join catalog.pub_home_offers o on o.product_id = p.id
   where t.team_id = core.current_team() and t.product_id = any (p_ids) and p.id = t.product_id
     and (t.site, t.cost_cents, t.up_cents, t.stock, t.days, t.brand_key, t.category_id) is distinct from (p.site, o.cost_cents, o.up_cents, o.stock, o.days, p.brand_key, p.category_id);
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function library.copy_offers(bigint[]) to eqe_g_worker;
-- 按涨价排，查询里写上 up_cents > 0，不要另写 nulls last。搜标题分步走时，这个条件要写在最里面那一层，不然用不上索引
-- 写查询时注意：有隔离在，like 'ABC%' 用不上索引，开头匹配要写 own_key ^@ 'ABC'；按成本排要写上 cost_cents is not null
-- “最近看过”不放这里：价格没变就不碰这一行，几点采的由这一页的 50 个去 catalog.pub_offers 取

-- ===== 二、别的模块放到列表上的数字 =====
-- 登记在这里的，页面照着画列和筛选。只显示、不筛选的数字不用放进来，由页面另取这 50 个
-- 算它的那一块关着的时候，这个数停在关之前那一刻，所以不显示、不能筛、不能排。页面和接口取登记时都写上这个条件，缺了它，人会照着旧数做事：
--   select code, col, label, unit, can_filter, can_sort from library.metrics where core.is_on(owner, 团队)
-- 筛选的网址里带着一个关着的数，就回“这个数现在没有”，不当成没写条件
create table library.metrics (
  code text primary key check (code ~ '^[a-z0-9_]+$'),
  col name not null unique, label text not null,
  owner text not null,                           -- 谁算的，写那一块的英文名。它关没关靠这个名字查
  unit text not null check (unit in ('cents','count','percent_x10','score_x10','yes_no')),          -- 列里都是整数，页面照单位显示：1250 分是 12.50，百分数和评分存 10 倍（12.5% 存 125，4.5 分存 45），yes_no 存 1 和 0
  can_filter boolean not null, can_sort boolean not null            -- 能排序的要有索引，见上面那一条
);
grant select on library.metrics to eqe_g_team, eqe_g_all;
create function library.metric_has_column() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if new.col in ('cost_cents','up_cents','stock') or not exists (select from pg_attribute where attrelid = 'library.team_products'::regclass and attname = new.col and atttypid = 'integer'::regtype and not attisdropped) then
    raise exception '列表上没有可以放数字的这一列：%', new.col using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger metric_has_column before insert or update on library.metrics for each row execute function library.metric_has_column();
insert into library.metrics (code, col, label, owner, unit, can_filter, can_sort) values ('live_shops', 'live_shops', '几家店在卖', 'library', 'count', true, false), ('sold_30', 'sold_30', '30 天卖了几件', 'orders', 'count', true, true);
-- 加一个数字：代号、名字、谁算的、单位、能不能筛。别的模块在自己的建表文件里 call 它，加列和登记一次做完，不用重写整张表。
-- 新加的能筛、不能排，因为能排就要多一个索引，见上面那一条。要让它能排，得换掉现有三个里的一个
create procedure library.add_metric(p_code text, p_label text, p_owner text, p_unit text, p_can_filter boolean) language plpgsql set search_path = pg_catalog as $$
begin
  execute format('alter table library.team_products add column %I integer', 'm_' || p_code);
  insert into library.metrics (code, col, label, owner, unit, can_filter, can_sort) values (p_code, 'm_' || p_code, p_label, p_owner, p_unit, p_can_filter, false);
end $$;
-- 拿走一个数字：登记和列一起去掉，存着的数也没了。真的拆一块时用，只是关掉一块不用它。live_shops、sold_30 是商品库自己的列，有别的地方要用，不从这里拿
create procedure library.drop_metric(p_code text) language plpgsql set search_path = pg_catalog as $$
begin
  delete from library.metrics where code = p_code and col = 'm_' || p_code;
  if not found then raise exception '不是用 add_metric 加的数字，拿不掉：%', p_code using errcode = 'check_violation'; end if;
  execute format('alter table library.team_products drop column %I', 'm_' || p_code);
end $$;
-- 唯一的入口。只改自己团队的，没变的不写，返回改了几行。登记过的才写得进。
-- 有商品编号的按编号给；跟卖和自建的没有编号，按货号给，用下面那一个
create function library.metric_col(p_code text, p_n integer, p_values integer[]) returns name language plpgsql stable set search_path = pg_catalog as $$
declare c name;
begin
  select m.col into c from library.metrics m where m.code = p_code;
  if not found then raise exception '没登记的数字：%', p_code using errcode = 'check_violation'; end if;
  if p_n is distinct from cardinality(p_values) then raise exception '商品和数字个数不一样' using errcode = 'check_violation'; end if;
  return c;
end $$;
create function library.put_metric(p_code text, p_ids bigint[], p_values integer[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare c name := library.metric_col(p_code, cardinality(p_ids), p_values); n integer;
begin
  perform 1 from library.team_products where team_id = core.current_team() and product_id = any (p_ids) order by product_id for no key update;
  execute format('update library.team_products t set %1$I = v.n from unnest($1, $2) as v(id, n) where t.team_id = core.current_team() and t.product_id = v.id and t.%1$I is distinct from v.n', c) using p_ids, p_values;
  get diagnostics n = row_count;  return n;
end $$;
create function library.put_metric_own(p_code text, p_keys text[], p_values integer[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare c name := library.metric_col(p_code, cardinality(p_keys), p_values); n integer;
begin
  perform 1 from library.team_products where team_id = core.current_team() and own_key = any (p_keys) order by own_key for no key update;      -- 先按次序锁，两块同时放数不会互相等死
  execute format('update library.team_products t set %1$I = v.n from unnest($1, $2) as v(k, n) where t.team_id = core.current_team() and t.own_key = v.k and t.%1$I is distinct from v.n', c) using p_keys, p_values;
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function library.put_metric(text, bigint[], integer[]), library.put_metric_own(text, text[], integer[]) to eqe_g_worker;

-- ===== 三、标题搜索 =====
-- 词和“哪些团队有它”放在一个索引里。只有进了某个团队商品库的商品才有行。300 万行，表 645MB、索引 56MB（实测）
create table library.product_search (
  product_id bigint primary key references catalog.products,
  team_ids integer[] not null check (cardinality(team_ids) > 0),
  words tsvector not null
);
create index product_search_gin on library.product_search using gin (team_ids, words);
create function library.words_of(p_brand text, p_title text) returns tsvector language sql immutable parallel safe
  return to_tsvector('pg_catalog.english', coalesce(p_brand, '') || ' ' || coalesce(p_title, ''));
-- 加进来就补上词，拿掉就摘下自己团队，最后一个团队也拿掉就删行。先按编号排好再锁，两个团队同时加同一批才不会互相等死
create function library.team_products_follow() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
begin
  if tg_op = 'INSERT' then
    insert into library.product_search as s (product_id, team_ids, words)
      select p.id, n.teams, library.words_of(p.brand, p.title)
        from (select product_id, array_agg(distinct team_id::integer) as teams from rows_in where product_id is not null group by product_id) n join catalog.pub_products p on p.id = n.product_id order by p.id
      on conflict (product_id) do update set team_ids = s.team_ids || array(select x from unnest(excluded.team_ids) x where x <> all (s.team_ids));
  else
    perform 1 from library.product_search where product_id in (select product_id from rows_out) order by product_id for update;
    delete from library.product_search s using (select product_id, array_agg(team_id::integer) as teams from rows_out where product_id is not null group by product_id) o where s.product_id = o.product_id and s.team_ids <@ o.teams;
    update library.product_search s set team_ids = array(select x from unnest(s.team_ids) x where x <> all (o.teams)) from (select product_id, array_agg(team_id::integer) as teams from rows_out where product_id is not null group by product_id) o where s.product_id = o.product_id;
  end if;
  return null;
end $$;
create trigger follow_add after insert on library.team_products referencing new table as rows_in for each statement execute function library.team_products_follow();
create trigger follow_drop after delete on library.team_products referencing old table as rows_out for each statement execute function library.team_products_follow();
-- 资料变了，把词重算一遍。没进过任何商品库的不管。返回改了几行
create function library.refresh_words(p_ids bigint[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare n integer;
begin
  perform 1 from library.product_search where product_id = any (p_ids) order by product_id for no key update;
  update library.product_search s set words = library.words_of(p.brand, p.title) from catalog.pub_products p
   where s.product_id = any (p_ids) and p.id = s.product_id and s.words is distinct from library.words_of(p.brand, p.title);
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function library.refresh_words(bigint[]) to eqe_g_worker;

-- 网页账号不能直接读 product_search（里面有别的团队的编号），只能通过下面的函数，团队由数据库自己认。
-- 列表页搜标题分步走，每一步都有上限，顺序一定对（写法见 docs/plan/11-queries.md 第二节）：
--   1 沿排序看 3,000 行，用 titles_hit 挑，凑够一页就给
--   2 对得上的不到 1 万个：search_titles(词, 10001) 取全，和本团队取交集再排序
--   3 别的条件筛出来不到 2 万个：先筛，再用 titles_hit 挑
--   4 沿排序看 2 万行；还不够，才用不设上限的 search_titles 取整个交集
-- p_cap 只用来数“是不是超过 1 万个”。传了上限的结果不许接着筛选和排序，会漏掉最新的
create function library.search_titles(p_query text, p_cap integer default null) returns setof bigint
  language sql stable security definer set search_path = pg_catalog
  begin atomic
    select product_id from library.product_search
     where team_ids @> array[core.current_team()::integer] and words @@ websearch_to_tsquery('english', p_query)
     limit p_cap;
  end;
create function library.titles_hit(p_ids bigint[], p_query text) returns setof bigint
  language sql stable security definer set search_path = pg_catalog
  begin atomic
    select product_id from library.product_search
     where product_id = any (p_ids) and team_ids @> array[core.current_team()::integer] and words @@ websearch_to_tsquery('english', p_query);
  end;
grant execute on function library.search_titles(text, integer), library.titles_hit(bigint[], text) to eqe_g_team;
-- 看全部团队时用这两个，只有 eqe_g_all 能调。列表照旧每个团队各取一段再合起来
create function library.search_titles_all(p_query text, p_cap integer default null) returns setof bigint
  language sql stable security definer set search_path = pg_catalog
  begin atomic
    select product_id from library.product_search where words @@ websearch_to_tsquery('english', p_query) limit p_cap;
  end;
create function library.titles_hit_all(p_ids bigint[], p_query text) returns setof bigint
  language sql stable security definer set search_path = pg_catalog
  begin atomic
    select product_id from library.product_search where product_id = any (p_ids) and words @@ websearch_to_tsquery('english', p_query);
  end;
grant execute on function library.search_titles_all(text, integer), library.titles_hit_all(bigint[], text) to eqe_g_all;
