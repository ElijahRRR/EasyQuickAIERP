-- 模块 catalog：亚马逊商品现在什么样、以前什么样、搜到了什么。大家共用，所有团队看到的一样；按买家邮编采的那部分只有本团队看得到。
-- 别的模块能用它的：
--   外键能指着 catalog.products (id)
--   查列表时连 catalog.pub_products、catalog.pub_offers、catalog.pub_home_offers（默认邮编那一份，一个商品最多一行，带着币种：不同币种的钱不能放在一起比大小、加减）
--   要采东西，从它的 public.py 进：先看刚采过的能不能直接用，剩下的交给 collect 装包
-- 只有写入者（eqe_g_apply）能写。网页只能补一个空的商品编号，后台每晚只能把放久了的“涨了多少”清成 0（catalog.clear_rises）。写入者真正用的几条 SQL 在同一个文件夹的 apply.sql。
-- 要紧的一条：没看到就是空，记进 missing，不猜，不补默认值。

create schema catalog;
grant usage on schema catalog to eqe_g_team, eqe_g_all, eqe_g_apply;

-- 站点，一个一行。加一行，它的商品和报价就存得进来；要真的用起来，还要一份读它页面的程序，商品库和改价也要按币种分开。金额都是这个站点的币种，存最小的单位
create table catalog.sites (
  site text primary key check (site ~ '^[A-Z0-9_]+$'), label text not null,
  source text not null check (source <> ''),     -- 从哪家来的：amazon
  currency text not null check (currency ~ '^[A-Z]{3}$'),
  zip_like text not null, code_like text not null,          -- 邮编、商品编号长什么样，存之前照它查
  default_zip text not null,                     -- 列表上显示的是送到这里的价。换了等于全部重采
  check (default_zip ~ zip_like)
);
insert into catalog.sites (site, label, source, currency, zip_like, code_like, default_zip) values ('US', '亚马逊美国', 'amazon', 'USD', '^[0-9]{5}$', '^[A-Z0-9]{10}$', '10001');
grant select on catalog.sites to eqe_g_team, eqe_g_all, eqe_g_apply;

-- ===== 一、现在的样子 =====
-- 一行一个商品。编号用自己的，“站点、商品编号”合起来唯一。300 万行。
-- 每次打开页面都写 seen_at，哪怕内容没变：这样晚到的旧结果一比就知道。它不在索引里，留了空位，是原地改
create table catalog.products (
  id bigint generated always as identity primary key,
  site text not null references catalog.sites,
  code text collate "C" not null,                -- 商品编号，亚马逊叫 ASIN。大小写不同不会存成两个，因为样子由站点那一行定
  title text, brand text, brand_key text collate "C", category_id bigint, image text,
  content_hash text,                             -- 资料变没变，决定长资料写不写。这次有一样没看到，就不算，留着上一次看全了的
  review_hash text,                              -- 要重审的那六样变没变：标题、品牌、制造商、类目、卖点、描述。同上，六样都看到了才算
  first_seen_at timestamptz not null default now(),
  content_changed_at timestamptz,
  seen_at timestamptz, parser_ver integer,       -- 最近一次打开页面是几点、哪一版解析的。新旧只比这两样
  unique (site, code), check ((seen_at is null) = (parser_ver is null))
) with (fillfactor = 85, autovacuum_vacuum_scale_factor = 0.02);
-- 卖点、描述、规格又大又很少看，单独放，列表永远不碰它。内容变了才写
create table catalog.product_details (
  product_id bigint primary key references catalog.products,
  bullets text[], description text, specs jsonb, images text[],
  manufacturer text, category_path text,         -- 亚马逊上很多品牌写 Generic，真牌子在制造商里。上架前的闸两个都查；每天重过在卖的只查品牌，多查一个就会比旧系统多删一批
  category_ids bigint[],                         -- 类目号从最细到最粗。禁一个大类要能带上它下面的全部，靠它
  seen_at timestamptz not null, parser_ver integer not null
);
-- 四十来个大类的名字。排名那一列只存编号，不然一千多万行每行都重复一遍名字。太长的不是名字，是混进了网页，不收：建不进索引，报的错还像是数据库断了
create table catalog.rank_roots (
  id smallint generated always as identity primary key, site text not null references catalog.sites, name text not null check (name <> '' and length(name) <= 200), unique (site, name)
);
-- 评分、评论数、最近一次的排名。常变，所以不放进商品资料，也不进列表
create table catalog.product_signals (
  product_id bigint primary key references catalog.products,
  rating numeric(2,1) check (rating between 0 and 5), reviews integer, rank integer, rank_root smallint references catalog.rank_roots, list_price_cents integer,
  seen_at timestamptz not null, parser_ver integer not null
) with (fillfactor = 70, autovacuum_vacuum_scale_factor = 0.02);

create function catalog.code_like() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from catalog.sites s where s.site = new.site and new.code !~ s.code_like) then
    raise exception '% 不像 % 的商品编号', new.code, new.site using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger code_like before insert on catalog.products for each row execute function catalog.code_like();
create trigger who_is_fixed before update of site, code on catalog.products for each row
  when ((old.site, old.code) is distinct from (new.site, new.code)) execute function core.deny('是哪个站点的哪个商品，存进来以后不能改');

-- 旧的不许盖新的，资料也一样。新旧只比（采到时间，解析版本），不看谁先到；这一句会改到 0 行，程序据此知道“这份作废”。
-- 解析改对了要重放：时间一样，解析版本加一，就盖得上。时间、版本都一样，值又不同的，不收。
-- 建表账号要修数据，先写明 set local app.fix_offers = 'on'；不写明就和别人一样。搬旧数据也用建表账号跑，不然昨天的旧价会把今天刚采的盖回去，没有任何报错
create function catalog.fixing(p_table regclass) returns boolean language sql stable set search_path = pg_catalog
  return coalesce(current_setting('app.fix_offers', true), '') = 'on' and pg_has_role(current_user, (select relowner from pg_class where oid = p_table), 'usage');
grant execute on function catalog.fixing(regclass) to eqe_g_apply;
create function catalog.newer_only() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if old.seen_at is not null and (new.seen_at, new.parser_ver) > (old.seen_at, old.parser_ver) is not true
     and new is distinct from old and not catalog.fixing(tg_relid) then return null; end if;
  return new;
end $$;
create trigger newer_only before update on catalog.products for each row execute function catalog.newer_only();
create trigger newer_only before update on catalog.product_details for each row execute function catalog.newer_only();
create trigger newer_only before update on catalog.product_signals for each row execute function catalog.newer_only();

-- 一行：一个商品送到一个邮编，现在什么样。每次采集原地换掉。每天会变的列都不建索引，每页留一半空位：一包里的编号挨着，一起改的行在同一页上。
create table catalog.offers (
  id bigint generated always as identity primary key,
  product_id bigint not null references catalog.products,
  site text not null,                            -- 照商品填，由触发器写，填什么都不算
  zip text not null,
  for_team bigint references core.teams,         -- 空是默认邮编，大家共用。审单要按买家邮编采的填团队号，别的团队看不到
  price_cents integer,
  ship_cents integer,                            -- 只记人人都要付的运费：0 是对谁都免，空是没看到，或只对会员免
  prime_free boolean,                            -- 会员免运费。空是没看到
  cost_cents integer generated always as (case when prime_free then price_cents else price_cents + ship_cents end) stored,        -- 按会员算，因为下单的账号是会员。有一样没采到，成本就是空，不当免运费
  stock integer,                                 -- 几件。空是没读到，0 是真的没货。有货但不知道几件，是 stock_state 写有货、这里空
  stock_state text check (stock_state in ('in_stock','out_of_stock','unavailable','no_buybox')),       -- no_buybox：有人卖，但没有默认卖家。如实存，算不算有货由用的人定
  days smallint, channel text check (channel in ('FBA','FBM')), condition text,
  seller_id text,
  missing text[],                                -- 该有却没看到的几样，名字和 collect.kinds 里那一套一样。空是还没采过，{} 是都看到了
  seen_at timestamptz, parser_ver integer,       -- 上面这些是几点采到的、哪一版解析的。几点用的是我们的钟，采集机的钟差写入者先扣掉了
  tried_at timestamptz, outcome text check (outcome in ('ok','gone','failed')), reason text references collect.reasons,               -- 最近一次去采的结果，没采到也记。每次采都要写 tried_at，和 seen_at 用同一个时钟
  gone_at timestamptz,                           -- 亚马逊上没有了，从几点起。由触发器写：再采到才清空，被拦、没采到都不算“又有了”
  known_cost_cents integer, known_since timestamptz,         -- 最近一次知道的成本，从几点起就是这个数。都由触发器写
  up_cents integer,                              -- 变成这个数的时候涨了多少，降了是负的。成本真的变了才改：价没变再采一次、这次没看到价，都不动它。第一次是空。一星期没再变，每晚清成 0
  unique nulls not distinct (product_id, zip, for_team),
  check ((seen_at is null) = (parser_ver is null)), check (seen_at is null or missing is not null), check (prime_free is not true or ship_cents is null)
) with (fillfactor = 50, autovacuum_vacuum_scale_factor = 0.02);
alter table catalog.offers enable row level security;
create policy shared_or_mine on catalog.offers for select to eqe_g_team using (for_team is null or for_team = (select core.current_team()));
create policy all_teams on catalog.offers for select to eqe_g_all using (true);
create policy across on catalog.offers for all to eqe_g_apply using (true) with check (true);
create trigger who_is_fixed before update of product_id, site, zip, for_team on catalog.offers for each row
  when ((old.product_id, old.site, old.zip, old.for_team) is distinct from (new.product_id, new.site, new.zip, new.for_team)) execute function core.deny('是哪个商品送到哪儿，存进来以后不能改');

create function catalog.offer_rules() returns trigger language plpgsql set search_path = pg_catalog as $$
declare s catalog.sites%rowtype; newer boolean; redo boolean; cost integer; base integer;
begin
  if tg_op = 'INSERT' then
    select x.* into s from catalog.products p join catalog.sites x on x.site = p.site where p.id = new.product_id;
    if not found then raise exception '没有这个商品：%', new.product_id using errcode = 'foreign_key_violation'; end if;
    new.site := s.site;
    if new.zip !~ s.zip_like then raise exception '% 不像 % 的邮编', new.zip, s.site using errcode = 'check_violation'; end if;
    if new.for_team is null and new.zip <> s.default_zip then raise exception '% 不是默认邮编，要写明是哪个团队要的', new.zip using errcode = 'check_violation'; end if;
    newer := new.seen_at is not null;  new.gone_at := null;  new.known_cost_cents := null;  new.known_since := null;  new.up_cents := null;
  else
    if catalog.fixing(tg_relid) then return new; end if;
    newer := coalesce(old.seen_at is null and new.seen_at is not null or (new.seen_at, new.parser_ver) > (old.seen_at, old.parser_ver), false);
    if new.tried_at < old.tried_at
       or not newer and (new.seen_at, new.parser_ver, new.price_cents, new.ship_cents, new.prime_free, new.stock, new.stock_state, new.days, new.channel, new.condition, new.seller_id, new.missing)
              is distinct from (old.seen_at, old.parser_ver, old.price_cents, old.ship_cents, old.prime_free, old.stock, old.stock_state, old.days, old.channel, old.condition, old.seller_id, old.missing) then return null; end if;
    new.gone_at := old.gone_at;  new.known_cost_cents := old.known_cost_cents;  new.known_since := old.known_since;  new.up_cents := old.up_cents;
  end if;
  if new.outcome = 'gone' then new.gone_at := coalesce(new.gone_at, new.tried_at, now());
  elsif new.outcome = 'ok' then new.gone_at := null; end if;
  if newer then
    -- 同一次采集改了解析：那一次带来的涨跌先退掉，再和更早的那次比，不和自己比
    redo := tg_op = 'UPDATE' and new.seen_at = old.seen_at and old.known_since = old.seen_at;
    base := case when redo then old.known_cost_cents - old.up_cents else new.known_cost_cents end;
    cost := case when new.prime_free then new.price_cents else new.price_cents + new.ship_cents end;
    if redo or cost is not null and cost is distinct from base then
      new.known_cost_cents := coalesce(cost, base);  new.up_cents := new.known_cost_cents - base;
      new.known_since := case when new.known_cost_cents is not null then new.seen_at end; end if;
  end if;
  return new;
end $$;
create trigger offer_rules before insert or update on catalog.offers for each row execute function catalog.offer_rules();

-- “涨了多少”留 7 天。成本一星期没再变就清成 0，不然“涨价多的在前”永远堆着老账。每晚从头算的那一遍由后台调它：一次看一段，从编号 p_after 后面起看 p_most 行。
-- 返回看到了哪个编号，下一次从它往后；是空就是看完了。改了的是哪几个商品也返回，照着喊 catalog.offers_changed。写入者正在改的先跳过，明晚再说
create function catalog.clear_rises(p_after bigint, p_most integer default 20000, out upto bigint, out product_ids bigint[])
  language plpgsql security definer set search_path = pg_catalog as $$
begin
  perform set_config('app.fix_offers', 'on', true);          -- 只有这几句按“修数据”算，做完就关
  with part as (select o.id from catalog.offers o where o.id > p_after order by o.id limit p_most),
  old as (select o.id from catalog.offers o join part on part.id = o.id where o.up_cents <> 0 and o.known_since < now() - interval '7 days' for no key update of o skip locked),
  gone as (update catalog.offers o set up_cents = 0 from old where o.id = old.id returning o.product_id)
  select (select max(id) from part), (select coalesce(array_agg(distinct g.product_id), '{}') from gone g) into upto, product_ids;
  perform set_config('app.fix_offers', 'off', true);
end $$;
grant execute on function catalog.clear_rises(bigint, integer) to eqe_g_worker;

-- ===== 二、发生过的事 =====
-- 一行：采了一次，看到了什么。成功和失败都留，只加，按月分，整月拿掉。只有解析改对了重放同一次，才盖掉那一行。
-- 走势图、断货多久、争议查证都读它。“采了没变”和“没采到”分得开，靠的就是每次都加一行。
-- 不写是哪一批：默认邮编的所有团队都能读，写了就把别的团队的名单漏出去。哪一批看 collect.batch_log
create table catalog.offer_obs (
  offer_id bigint not null, seen_at timestamptz not null, parser_ver integer not null,
  price_cents integer, ship_cents integer, prime_free boolean, stock integer, days smallint,
  outcome text not null check (outcome in ('ok','gone','failed')),
  stock_state text, channel text, condition text, seller_id text, reason text,
  rank integer, rank_root smallint,              -- 大类排名，和是哪个大类（对到 catalog.rank_roots）。判断过季要看每天的排名，过后补不回来
  for_team bigint,                               -- 是哪个团队要的，照 catalog.offers 那一行抄，由触发器写，填什么都不算。空是默认邮编，大家共用；按买家邮编采的，只有那个团队看得到
  primary key (offer_id, seen_at)                -- 同一份结果交两次，第二次自动不加
) partition by range (seen_at);
alter table catalog.offer_obs enable row level security;
create policy shared_or_mine on catalog.offer_obs for select to eqe_g_team using (for_team is null or for_team = (select core.current_team()));
create policy all_teams on catalog.offer_obs for select to eqe_g_all using (true);
create policy across on catalog.offer_obs for all to eqe_g_apply using (true) with check (true);
create function catalog.obs_whose() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  select o.for_team into new.for_team from catalog.offers o where o.id = new.offer_id;
  if not found then raise exception '没有这条报价：%', new.offer_id using errcode = 'foreign_key_violation'; end if;
  return new;
end $$;
create trigger obs_whose before insert on catalog.offer_obs for each row execute function catalog.obs_whose();
create function catalog.obs_kept() returns trigger language plpgsql as $$
begin
  if new.parser_ver <= old.parser_ver or (new.offer_id, new.seen_at, new.for_team) is distinct from (old.offer_id, old.seen_at, old.for_team) then return null; end if;
  return new;
end $$;
create trigger obs_kept before update on catalog.offer_obs for each row execute function catalog.obs_kept();
call core.timed_table('catalog.offer_obs', 'month', 12, 3);

-- 关键词、卖家：一行一个要搜的。排队在 collect.packages 里，那边只拿着这里的编号
create table catalog.searches (
  id bigint generated always as identity primary key, team_id bigint not null, batch_id bigint not null,
  kind text not null references collect.kinds, site text not null references catalog.sites, query jsonb not null,
  state text not null default 'waiting' check (state in ('waiting','done','failed')), reason text references collect.reasons,        -- failed 以后可能还会再来，再来搜成了就改成 done
  found integer, pages_done smallint not null default 0, truncated boolean not null default false,        -- 亚马逊只给看前面几十页，被截断了要告诉人
  skipped integer not null default 0 check (skipped >= 0),           -- 搜到的里面有几个不像商品编号，认不出，没存。页面上说得出有几个
  done_at timestamptz,
  unique (team_id, id), foreign key (team_id, batch_id) references collect.batches (team_id, id),
  check (state <> 'failed' or reason is not null)
);
create index searches_of on catalog.searches (batch_id, id);
call core.team_table('catalog.searches', 'insert', 'eqe_g_apply');
grant select, update (state, reason, found, skipped, pages_done, truncated, done_at) on catalog.searches to eqe_g_apply;
-- 一次搜索搜到的一个商品：第几页第几个，是不是广告
create table catalog.found (
  team_id bigint not null, search_id bigint not null, product_id bigint not null references catalog.products,
  page_no smallint not null, rank integer not null, sponsored boolean not null default false, title text, image text, price_cents integer, found_at timestamptz not null default now(),
  primary key (search_id, product_id), foreign key (team_id, search_id) references catalog.searches (team_id, id) on delete cascade
);
call core.team_table('catalog.found', '', 'eqe_g_apply');
grant select, insert on catalog.found to eqe_g_apply;

-- ===== 三、谁能读谁能写 =====
grant select on catalog.products, catalog.product_details, catalog.offers, catalog.offer_obs, catalog.product_signals, catalog.rank_roots to eqe_g_team, eqe_g_all;
grant select, insert, update on catalog.products, catalog.product_details, catalog.offers, catalog.product_signals, catalog.offer_obs to eqe_g_apply;
grant select, insert on catalog.rank_roots to eqe_g_apply;
-- 网页加一个新 ASIN 时，只能补一个空的编号，改不了资料，也不用先占报价：排队按编号和邮编排，报价由写入者建
grant insert (site, code) on catalog.products to eqe_g_team;

-- ===== 四、给别的模块看的 =====
create view catalog.pub_products with (security_invoker = true) as
  select id, site, code, title, brand, brand_key, category_id, image, review_hash, seen_at from catalog.products;
create view catalog.pub_offers with (security_invoker = true) as
  select id, product_id, site, zip, for_team, price_cents, ship_cents, prime_free, cost_cents, up_cents, stock, stock_state, days, channel, condition, seller_id, missing, seen_at, tried_at, outcome, reason, gone_at from catalog.offers;
-- 默认邮编那一份。哪个站点用哪个邮编，查的人不用知道
create view catalog.pub_home_offers with (security_invoker = true) as
  select o.product_id, o.cost_cents, o.up_cents, o.stock, o.stock_state, o.days, o.seen_at, o.gone_at, s.currency
    from catalog.offers o join catalog.sites s on s.site = o.site and s.default_zip = o.zip where o.for_team is null;
grant select on catalog.pub_products, catalog.pub_offers, catalog.pub_home_offers to eqe_g_team, eqe_g_all;
