create schema catalog;
create table catalog.products (
  id bigint generated always as identity primary key,
  code text collate "C" not null unique,
  title text
);
create table catalog.offers (
  product_id bigint primary key references catalog.products,
  price_cents integer,                         -- 空是没采到，不是 0
  stock integer,
  seen_at timestamptz not null, parser integer not null
);
create view catalog.pub_offers with (security_invoker = true) as
  select p.id as product_id, p.code, p.title, o.price_cents, o.stock, o.seen_at, o.parser
    from catalog.products p join catalog.offers o on o.product_id = p.id;
-- 登记：收件箱里的 offer 归这块写
insert into collect.kinds (kind, label) values ('offer', '价格和库存');
grant usage on schema catalog to eqe_g_team, eqe_g_all, eqe_g_apply;
-- 只有写入者能写。security_invoker 的视图要求看的人对底下的表也有读的权限
grant select, insert, update on catalog.products, catalog.offers to eqe_g_apply;
grant select on catalog.products, catalog.offers, catalog.pub_offers to eqe_g_team, eqe_g_all;
