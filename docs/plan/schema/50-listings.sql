-- 模块 listings：SKU 登记簿。一家店的一个 SKU 一行，永不删。所有平台都在这一张表，沃尔玛和 eBay 用同一本账、同一套开关。
-- 别的模块能用它的：外键能指着 listings.listings (team_id, id) 和 listings.listings (team_id, shop_id, id)；自己那一行也写着店的，要用三列的那个，店写错就放不进去；查列表时连 listings.pub_listings；要改这里的行（收回执、放 30 天卖了几件），从 listings/public.py 进。这个文件里的函数只给本模块的程序调。
-- 只有某个平台才有的列，不往这张表上加，另放一张，也归本模块，一行对一行，指着这里的编号：eBay 的叫 listings.ebay_details，做 eBay 那一步再建。
-- 例外只有两列：walmart_type 和 wpid 是沃尔玛独有的，留在主表。导出、审核归类、核对换码都要用，拆出去每次多连一张表；eBay 的行这两列是空。

create schema listings;
grant usage on schema listings to eqe_g_team, eqe_g_all;

create table listings.listings (
  id bigint generated always as identity primary key,
  team_id bigint not null, shop_id bigint not null,
  sku text collate "C" not null check (sku <> ''),
  -- 货源：这个 SKU 是哪个商品。并行期由旧登记簿每小时同步过来
  minted boolean not null default false,          -- 是不是系统发的 12 位码
  source_kind text check (source_kind in ('amazon','match','own','1688')),   -- 空是不知道。不许看 SKU 长得像 ASIN 就猜
  product_id bigint references catalog.products, own_key text collate "C",
  source_by text check (source_by in ('legacy','mint','person')),
  replaces_id bigint, replaced_at timestamptz,
  dead_at timestamptz, dead_reason text check (dead_reason in ('delete_verified','sku_locked','upc_conflict','sku_update','sku_update_failed')),
  -- 我们的决定。缺省只看不动：知道货源不等于可以动它
  want text not null default 'watch' check (want in ('watch','sell','stop')),
  locked_at timestamptz, locked_by text,         -- 人锁住的价和库存，自动维护不碰。和 want 分开：锁住的照样在卖，断货、违规该删的照删
  locked_until timestamptz,                      -- 锁到几点。空是一直锁到人放开。到点了就当没锁，不用谁来清
  -- 平台说的。没变就不写这一行
  seen_state text not null default 'never' check (seen_state in ('never','live','off')),
  published text, lifecycle text,                -- 平台的原话：发布状态、生命周期。seen_state 由这两样算出来
  reasons text[], problem_codes text[],          -- 不在架的原因原文（全部），和归好类的代码（全部）。删不删要看全部原因，不能只看第一条
  walmart_type text, upc text collate "C", gtin text collate "C", wpid text collate "C",         -- 平台认的编号。walmart_type 和 wpid 只有沃尔玛有，为什么放在这里见文件开头
  item_id text, title text, price_cents integer, stock integer, missing_since timestamptz, gone_confirmed_at timestamptz,
  stock_missed_at timestamptz,                   -- 这一轮没读到库存的才写。没变就不写这一行，所以“读到了没变”看店铺上的 stock_checked_from
  -- 平台最近一次接受的改动。下一次拉回来之前，预览和自动维护都先看它
  set_price_cents integer, set_stock integer, set_at timestamptz, set_by text,
  problem text,                                  -- 列表上显示的那一个主要原因
  extra jsonb,                                   -- 平台给的、只在导出里用的几样：货架类目、平台自己的同款组号和同款属性
  sold_30 integer,                               -- 30 天卖了几件，订单算的。网页写不了，后台只从 listings.put_sold 进。空是还没算，0 是真的没卖过
  first_seen_at timestamptz not null default now(),
  moved_at timestamptz,                          -- 这家店换到别的团队了，这一行只留作历史
  unique (team_id, id), unique (team_id, shop_id, id), unique (shop_id, sku),
  foreign key (team_id, shop_id) references shops.shops (team_id, id),
  foreign key (team_id, shop_id, replaces_id) references listings.listings (team_id, shop_id, id),       -- 换码只在同一家店里换
  check ((dead_at is null) = (dead_reason is null)), check ((locked_at is null) = (locked_by is null)), check (locked_until is null or coalesce(locked_until > locked_at, false)),
  check (not minted or (sku ~ '^[2-9A-HJKMNP-TV-Z]{12}$' and sku ~ '[A-Z]')),          -- 和旧系统同一套 30 个字符，没有 0 O 1 I L U。至少一个字母，和沃尔玛 12 位商品编号分得开
  check (source_by is distinct from 'mint' or num_nonnulls(product_id, own_key) = 1)   -- 自己发的码一定说得出货源
) with (fillfactor = 85, autovacuum_vacuum_scale_factor = 0.02);
create unique index listings_minted on listings.listings (sku) where minted and moved_at is null;    -- 系统发的码全库不重复，作废的也不许别的店再用
create unique index listings_one_live on listings.listings (shop_id, product_id)
  where minted and product_id is not null and dead_at is null and replaced_at is null;         -- 同店同货源只有一个活码
create unique index listings_one_live_own on listings.listings (shop_id, own_key)
  where minted and own_key is not null and dead_at is null and replaced_at is null;            -- 跟卖和自建也一样
create unique index listings_one_heir on listings.listings (replaces_id) where replaces_id is not null and dead_at is null;   -- 一个旧码只有一个接替的
-- 改码的顺序：先给旧码写 replaced_at，再插新码。从旧登记簿同步也按这个顺序：先作废的，再在换的，最后活的；
-- 这边已经作废、旧登记簿还活着的，保留这边的 dead_at
create index listings_list on listings.listings (team_id, first_seen_at desc, id desc);
create index listings_product on listings.listings (product_id, team_id) where product_id is not null;
create index listings_sku on listings.listings (team_id, sku);
create index listings_item on listings.listings (team_id, item_id) where item_id is not null;
create function listings.listings_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception '登记永不删除' using errcode = 'check_violation'; end if;
  if new.sku <> old.sku or new.shop_id <> old.shop_id then raise exception 'SKU 登记以后不能改名、不能换店' using errcode = 'check_violation'; end if;
  if old.minted and not new.minted then raise exception '系统发的码不能改成不是' using errcode = 'check_violation'; end if;
  if old.moved_at is not null and new.moved_at is null then raise exception '换走的店不能在这边接着用' using errcode = 'check_violation'; end if;
  if old.dead_at is not null and new.dead_at is distinct from old.dead_at then raise exception '作废的码不能复活' using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger listings_guard before update of sku, shop_id, minted, dead_at, moved_at or delete on listings.listings for each row execute function listings.listings_guard();
-- 网页只改人定的这几列：认领货源、卖不卖、锁不锁。发码、作废、平台说的、归类、30 天卖了几件，都只有后台能写。为什么要停要删，人写在 submit.removals 上。以后加一列，网页缺省写不了，要写就加在这里
call core.team_table('listings.listings', 'update (source_kind, product_id, own_key, source_by, want, locked_at, locked_by, locked_until)');
grant insert, update on listings.listings to eqe_g_worker;

-- 一次改多行的（收回执、拉在线商品、同步登记簿），同一个事务里先调它再改。改价和改库存两批同时收回执，才不会互相等死
create function listings.lock_listings(p_ids bigint[]) returns void language sql
  begin atomic select 1 from listings.listings where team_id = core.current_team() and id = any (p_ids) order by id for no key update; end;
grant execute on function listings.lock_listings(bigint[]) to eqe_g_team;
-- 改码失败要退回时：先作废新码，再清旧码的 replaced_at
-- 店换团队：码、同款组号、UPC 都跟着店走，用一条命令 erp shop move-team（建表账号），一个事务里做完：旧登记写 moved_at；新团队那家店照原样登记同样的 SKU，组号照抄一份；UPC 的团队、店、登记一起改过去。漏了 UPC，新团队只能领新号，沃尔玛必拒

-- 放 30 天卖了几件，程序里只有这一处写。只改本团队的，没变的不写，返回改了几行
create function listings.put_sold(p_ids bigint[], p_values integer[]) returns integer language plpgsql as $$
declare n integer;
begin
  if cardinality(p_ids) is distinct from cardinality(p_values) then raise exception '商品和数字个数不一样' using errcode = 'check_violation'; end if;
  perform listings.lock_listings(p_ids);
  update listings.listings t set sold_30 = v.n from unnest(p_ids, p_values) as v(id, n) where t.team_id = core.current_team() and t.id = v.id and t.sold_30 is distinct from v.n;
  get diagnostics n = row_count;  return n;
end $$;
grant execute on function listings.put_sold(bigint[], integer[]) to eqe_g_worker;

-- 一家店有几个仓时，每个仓各有多少货。listings.stock 是在用的那个仓的数。没变不写，几点读过看店铺上的 stock_checked_from
create table listings.listing_nodes (
  team_id bigint not null, listing_id bigint not null, node text not null check (node <> ''),
  stock integer,                                 -- 空是没读到
  changed_at timestamptz not null default now(),
  primary key (listing_id, node), foreign key (team_id, listing_id) references listings.listings (team_id, id)
);
call core.team_table('listings.listing_nodes', '');
grant insert, update, delete on listings.listing_nodes to eqe_g_worker;          -- 平台说的，网页只看

-- 平台说过什么：状态变一次加一行
create table listings.listing_changes (
  id bigint generated always as identity primary key, team_id bigint not null, listing_id bigint not null,
  at timestamptz not null default now(), what text not null, old text, new text, seen_by text not null,
  foreign key (team_id, listing_id) references listings.listings (team_id, id)
);
create index listing_changes_of on listings.listing_changes (listing_id, id desc);
call core.team_table('listings.listing_changes', '');
grant insert on listings.listing_changes to eqe_g_worker;

-- 同款组号：一家店里一族商品一个号，发出去就不能变，永不删。旧系统发过的要先原样搬进来，不然同一族会被拆成两组
create table listings.variant_groups (
  shop_id bigint not null, family_key text collate "C" not null, team_id bigint not null, group_code text collate "C" not null,   -- family_key 只在库里查，不发给平台
  created_at timestamptz not null default now(), primary key (shop_id, family_key), unique (shop_id, group_code),
  foreign key (team_id, shop_id) references shops.shops (team_id, id)
);
call core.team_table('listings.variant_groups', '');
grant insert on listings.variant_groups to eqe_g_worker;         -- 只有后台能加，谁都不能改

-- 一个 UPC 一行，全库唯一，归一个团队。用过的不删
create table listings.upcs (
  upc text collate "C" primary key check (upc ~ '^[0-9]{12}$'), team_id bigint not null references core.teams,
  state text not null default 'free' check (state in ('free','held','used','burned')),
  listing_id bigint, at timestamptz not null default now(),
  -- 领给了哪家店的哪个商品。同店同商品再上，必须用回原来的号，换新号平台必拒；登记作废了也要靠这两列找回来
  shop_id bigint, product_id bigint references catalog.products, own_key text collate "C",        -- 跟卖、自建的没有商品编号，记自己的货号
  why text check (why in ('conflict','deleted','locked','bad_prefix','unwanted')),      -- 为什么作废：撞库、商品删了、SKU 锁死、首位不收、人标的不要
  put_on date not null default current_date,     -- 哪天放进来的。先进先用
  foreign key (team_id, shop_id, listing_id) references listings.listings (team_id, shop_id, id), foreign key (team_id, shop_id) references shops.shops (team_id, id),
  check (listing_id is null or shop_id is not null),                         -- 写了是哪条登记，就要写是哪家店：少写一格，上面那条就不查了
  check (upc ~ '^[016789]' or state = 'burned'),                             -- 首位是 2 到 5 的沃尔玛不收
  check ((state = 'burned') = (why is not null)), check (num_nonnulls(product_id, own_key) < 2),
  check (state <> 'held' or (shop_id is not null and num_nonnulls(product_id, own_key) = 1))         -- 有登记的也要写店和商品：登记作废以后只能靠这两样找回原来的号
);
create index upcs_free on listings.upcs (team_id, put_on, upc) where state = 'free';
create index upcs_owner on listings.upcs (shop_id, product_id) where product_id is not null;      -- 领号先查这两个
create index upcs_owner_own on listings.upcs (shop_id, own_key) where own_key is not null;
call core.team_table('listings.upcs', 'insert (upc, team_id), update (state, why, at)');
grant insert, update on listings.upcs to eqe_g_worker;
-- 网页只做两件事：放新号进来（放进来就是空号），把空号标成不要
create trigger upcs_web before update on listings.upcs for each row
  when (pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member') and row(old.state, new.state, new.why) is distinct from row('free', 'burned', 'unwanted'))
  execute function core.deny('网页只能把没用过的号标成不要');
-- 一个号只往前走，后台也一样。空号能占住；占住的能还回去，只有三种：交之前就没做成、反查两次确认没到、平台明确说不收。用掉的只能再作废，作废的到头了
create trigger upcs_forward before update on listings.upcs for each row
  when (new.upc <> old.upc or (old.state = 'used' and new.state not in ('used', 'burned')) or (old.state = 'burned' and new.state <> 'burned'))
  execute function core.deny('用过的号不能改回没用过，号本身也不能改');
-- 占住以后，写着的店和商品不能换、不能抹掉，原来空着的可以补。要给别的商品，先还回去再领。换 SKU 不换号，所以指着哪条登记可以改，外键保证还是同一家店
-- 拦的是网页和后台。建表账号不拦：每小时照旧库搬时号可能已经换了主，店换团队也要改，都用它
create trigger upcs_owner_kept before update on listings.upcs for each row
  when (pg_has_role(current_user, 'eqe_g_team', 'member') and old.state <> 'free' and new.state <> 'free' and ((old.shop_id is not null and new.shop_id is distinct from old.shop_id)
    or (old.product_id is not null and new.product_id is distinct from old.product_id) or (old.own_key is not null and new.own_key is distinct from old.own_key)))
  execute function core.deny('这个号给过别的店或者别的商品，不能换');

-- 给别的模块看的
create view listings.pub_listings with (security_invoker = true) as
  select id, team_id, shop_id, sku, product_id, own_key, source_kind, want, locked_at, dead_at, replaced_at, moved_at, seen_state, item_id, title,
         price_cents, stock, missing_since, set_price_cents, set_stock, set_at, problem, sold_30, first_seen_at,
         locked_until, (locked_at is not null and (locked_until is null or locked_until > now())) as locked          -- 现在锁没锁，看 locked，不要自己算
    from listings.listings;
grant select on listings.pub_listings to eqe_g_team, eqe_g_all;
