-- 模块 shops：一家店一行，店现在什么状态，最近几点核对过。平台的次数也在这里数。凭证、代理、搬砖规则也归它，还没写进来。
-- 别的模块能用它的：外键能指着 shops.shops (team_id, id)，这样甲团队的东西挂不到乙团队的店上；查列表时连 shops.pub_shops；有哪几家平台、次数按什么算，看 shops.pub_platforms；连平台之前领一个名额，调 shops/public.py，它再调这里的 shops.take_call。

create schema shops;
grant usage on schema shops to eqe_g_team, eqe_g_all;

-- 平台，一家一行。多一家平台：这里加一行，再写它的接口怎么调，不改这张店铺表，也不在别的块里写“如果是某某平台”
create table shops.platforms (
  code text primary key check (code ~ '^[a-z]+$'), label text not null,
  needs_shipnode boolean not null,               -- 启用之前要不要先选发货的仓库
  counts_by text not null check (counts_by in ('shop','app'))          -- 平台限的次数按什么算：一家店一份，还是一个开发者应用一份、几家店合用
);
insert into shops.platforms (code, label, needs_shipnode, counts_by) values ('walmart','沃尔玛',true,'shop'), ('ebay','eBay',false,'app');
grant select on shops.platforms to eqe_g_team, eqe_g_all;

-- 出口：这台机器自己的公网地址，或者一台中转。不填代理的店从哪出去，必须指到一行，空着就不连，见 18-deploy.md 第三节
-- 大家共用，所以网页账号只能看，不能加也不能改：不然一个团队改了地址，别的团队的店就换了出口。超级用户在网页上点了，地址走 core.put_sealed，后台查过是超级用户再写进来
create table shops.exits (
  id bigint generated always as identity primary key, label text not null unique check (label <> ''),
  kind text not null check (kind in ('self','relay')),
  address_sealed bytea not null,                 -- 登记的公网地址，和中转怎么连。加密存，网页读不回来，只能整条换
  is_on boolean not null default true,
  checked_at timestamptz, is_right boolean,      -- 最近一次问“别人看到我是哪个地址”，和登记的一样吗。空是还没问过，没问过也不连
  created_by text not null, created_at timestamptz not null default now(),
  check ((checked_at is null) = (is_right is null))
);
grant select (id, label, kind, is_on, checked_at, is_right, created_by, created_at) on shops.exits to eqe_g_team, eqe_g_all;
grant select (address_sealed), insert (label, kind, address_sealed, is_on, created_by), update (label, address_sealed, is_on, checked_at, is_right) on shops.exits to eqe_g_worker;
create function shops.exit_changed() returns trigger language plpgsql as $$
begin new.checked_at := null; new.is_right := null; return new; end $$;
create trigger exit_changed before update of address_sealed on shops.exits for each row execute function shops.exit_changed();      -- 换了地址，要重新核对过才用

-- 凭证 shops.shop_keys、代理 shops.proxies 这两张还没写进来。补的时候表照已有的，授权照下面几条，不能直接调 core.team_table 就完事，它会把整张表的读给网页：
--   写：只有后台（eqe_g_worker）。网页上填的先锁上，走 core.put_sealed，后台测通了才写进这两张，没通过之前一直用旧的
--   读：网页（eqe_g_team、eqe_g_all）只给编号、哪个团队、哪家店、代理自己起的名字、哪天填的。账号、地址、端口、密文一列都不给，页面只写“已填，哪天填的”，不显示任何一位
--   钥匙：网页只有“锁上”的那半，解开的那半只给后台，和 erp move load、erp move pack、erp key rotate 三条命令。所以网页就算读到密文也解不开

-- 一行一家店。永不删，解绑改状态
create table shops.shops (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams,
  platform text not null default 'walmart' references shops.platforms,
  name text not null check (name <> ''),
  external_id text,                              -- 沃尔玛 Partner ID、eBay 用户编号
  status text not null default 'draft' check (status in ('draft','active','paused','closed')),
  platform_state text,                           -- 平台说的：在营、暂停、终止。连得上不等于没被暂停
  platform_state_at timestamptz,
  payment_state text, payment_state_at timestamptz,                  -- 支付状态，和上面分开存：店还在营、钱先停，多半是被投诉侵权
  currency text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),        -- 这家店卖的是哪种钱。登记时定，以后不改。成本不是这种钱的，不算价
  goes_by text not null default 'proxy' check (goes_by in ('proxy','exit')),       -- 从哪出去。缺省是走自己的代理：代理没填齐就不连，不会悄悄改成直连
  exit_id bigint references shops.exits,         -- 写明不用代理的，指到一个登记过的出口
  -- 下面两样只有命令行能改，网页和后台都改不了。换过去那天，同一条命令把这两列的缺省也换掉，以后新登记的店就直接算新系统的
  old_runs_it boolean not null default true,     -- 旧系统还在管这家店。是的话，待办、菜单上的数、推送都不算它，页面上每一行标“练手，去飞书办”
  quota text not null default 'share' check (quota in ('share','full')),       -- 平台的次数能用多少。share 是给旧系统让路，full 是完整的。每个接口两个数，写在平台的程序里
  in_plan boolean not null default true,         -- 参不参加选品分配。不靠店名里的字判断
  sell_off boolean not null default false,       -- 整店停售：每天维护把库存都写成 0。放在店上不放在规则里，规则是几家店共用的，改一次会停掉好几家
  setup_limit integer not null default 5000 check (setup_limit > 0),       -- 沃尔玛给这家店的商品数上限
  items_checked_from timestamptz,                -- 最近一次完整核对在线商品，从几点开始读
  items_checked_to timestamptz,                  -- 几点读完
  stock_checked_from timestamptz, stock_checked_to timestamptz,      -- 库存同理。判断库存改没改成，用它和提交的时间比
  unique (team_id, id),
  check ((goes_by = 'exit') = (exit_id is not null))
);
-- 同一家平台店，同一时间只能有一个团队在用
create unique index shops_external on shops.shops (platform, external_id) where status in ('active','paused');
-- 解绑了也算。重新登记就接回原来那一行，不然订单会存两份。次序：先存草稿；发现有旧行，在一个事务里先把草稿的编号清空、状态改成 closed（只清编号不行，草稿还占着店名，会撞 shops_name），再把旧行改回 active，店名、凭证、代理和别的设置都换成草稿上刚填的。旧行不是草稿，所以这几步由后台做
create unique index shops_once_per_team on shops.shops (team_id, platform, external_id) where status <> 'draft' and external_id is not null;
create unique index shops_name on shops.shops (team_id, name) where status <> 'closed';     -- 同一个团队里店名不重复，解绑了的不算
-- 能写哪几列逐个写明。以后加一列，要不要让网页写，在这里定
call core.team_table('shops.shops', '');
grant insert (team_id, platform, name, external_id, status, currency, goes_by, exit_id, in_plan, sell_off, setup_limit),
      update (name, external_id, status, goes_by, exit_id, in_plan, sell_off, setup_limit) on shops.shops to eqe_g_team;
grant update (platform_state, platform_state_at, payment_state, payment_state_at, items_checked_from, items_checked_to, stock_checked_from, stock_checked_to) on shops.shops to eqe_g_worker;
-- 从哪出去、平台编号，网页只能在草稿上填。不是草稿以后只有后台能换：新的先测通才换上，没通过之前一直用旧的；换了凭证编号对不上，就是另一家店，不许换
create trigger link_by_worker before update of external_id, goes_by, exit_id on shops.shops for each row
  when (old.status <> 'draft' and (old.external_id, old.goes_by, old.exit_id) is distinct from (new.external_id, new.goes_by, new.exit_id)
        and pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member'))
  execute function core.deny('这家店不是草稿了，从哪出去和平台编号要后台测通了才换');
create trigger never_draft_again before update of status on shops.shops for each row
  when (old.status <> 'draft' and new.status = 'draft') execute function core.deny('不是草稿以后，不能再改回草稿');        -- 不然先改回草稿、换掉、再启用，就绕过去了

-- ===== 平台的次数 =====
-- 限速：几份后台合起来数。各数各的，加起来会超过平台的上限，整家店停一阵。网页不连平台，测试连接和换凭证也是排任务给后台做
-- 放在这一块，因为测试连接、拉在线商品、拉订单、往平台提交都要领，只有这里人人够得着。别的模块从 shops/public.py 进
-- 名额记在谁头上，由调用的给一段字：按店算的写 shop:12，按开发者应用算的写 app:名字，用同一个应用的几家店就合起来数。哪个平台按哪种算，看 shops.pub_platforms 的 counts_by
create table shops.calls (
  id bigint generated always as identity primary key, key text not null check (key ~ '^(shop|app):.+$'), bucket text not null, called_at timestamptz not null default clock_timestamp()
) with (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 5000);
create index calls_of on shops.calls (key, bucket, called_at);
create table shops.holds (                         -- 平台说“到几点再来”
  key text not null check (key ~ '^(shop|app):.+$'), bucket text not null, until_at timestamptz not null, primary key (key, bucket));
grant select, insert, update on shops.holds to eqe_g_worker;
-- 领一个名额。返回 0 是领到了，大于 0 是还要等多久。会改店铺的，先过总闸和开关，再来领。p_keep 是给人留的几个，自动批次用
create function shops.take_call(p_key text, p_bucket text, p_cap integer, p_window interval, p_keep integer default 0) returns interval
  language plpgsql security definer set search_path = pg_catalog as $$
declare t timestamptz; room integer := p_cap - p_keep; used integer; edge timestamptz;
begin
  if not core.site_ok() then raise exception '这份库没认过，不许连平台' using errcode = 'check_violation'; end if;
  if room < 1 then raise exception '留的名额不能大于等于上限'; end if;
  perform pg_advisory_xact_lock(hashtextextended(p_key || ' ' || p_bucket, 0));
  t := clock_timestamp();
  select until_at into edge from shops.holds where key = p_key and bucket = p_bucket and until_at > t;
  if found then return edge - t; end if;
  delete from shops.calls where key = p_key and bucket = p_bucket and called_at <= t - p_window;
  select count(*) into used from shops.calls where key = p_key and bucket = p_bucket;
  if used < room then insert into shops.calls (key, bucket) values (p_key, p_bucket); return interval '0'; end if;
  select called_at into edge from shops.calls where key = p_key and bucket = p_bucket order by called_at offset used - room limit 1;
  return greatest(edge + p_window - t, interval '1 second');
end $$;
grant execute on function shops.take_call(text, text, integer, interval, integer) to eqe_g_worker;

-- 给别的模块看的
create view shops.pub_shops with (security_invoker = true) as
  select id, team_id, platform, name, status, platform_state, payment_state, goes_by, in_plan, sell_off, setup_limit,
         items_checked_from, items_checked_to, stock_checked_from, stock_checked_to, currency, quota, old_runs_it
    from shops.shops;
create view shops.pub_platforms with (security_invoker = true) as select code, label, needs_shipnode, counts_by from shops.platforms;
grant select on shops.pub_shops, shops.pub_platforms to eqe_g_team, eqe_g_all;
