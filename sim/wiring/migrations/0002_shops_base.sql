create schema shops;
-- 登记平台。加一家平台：这里加一行，platforms/ 下面加一个文件夹
create table shops.platforms (
  code text primary key, label text not null,
  needs_shipnode boolean not null,             -- 改库存要不要写明是哪个仓库
  counts_by text not null check (counts_by in ('shop', 'app'))      -- 平台的次数按店算，还是按开发者应用算
);
insert into shops.platforms values ('walmart', '沃尔玛', true, 'shop');
create table shops.shops (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams,
  name text not null,
  platform text not null default 'walmart' references shops.platforms,
  status text not null default 'draft' check (status in ('draft', 'active')),
  link_checked_at timestamptz,
  unique (team_id, id)
);
call core.team_table('shops.shops', 'insert, update');
create view shops.pub_shops with (security_invoker = true) as
  select team_id, id, name, status, platform from shops.shops;
grant usage on schema shops to eqe_g_team, eqe_g_all;
grant select on shops.platforms to eqe_g_team, eqe_g_all;
grant select on shops.pub_shops to eqe_g_team, eqe_g_all;
