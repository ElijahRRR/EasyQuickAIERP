create schema orders;
create table orders.lines (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams,
  shop_id bigint not null,
  product_id bigint not null references catalog.products,
  sold_cents integer not null,
  verdict text check (verdict in ('pass', 'hold', 'reject')),
  cost_cents integer,                          -- 判的时候看到的成本
  foreign key (team_id, shop_id) references shops.shops (team_id, id)
);
create index lines_product on orders.lines (team_id, product_id);
call core.team_table('orders.lines', 'insert, update');
-- 一家店拉到哪了
create table orders.pulls (
  team_id bigint not null, shop_id bigint not null,
  first_at timestamptz not null default now(), checked_at timestamptz,
  primary key (team_id, shop_id),
  foreign key (team_id, shop_id) references shops.shops (team_id, id)
);
call core.team_table('orders.pulls', 'insert, update');
grant usage on schema orders to eqe_g_team, eqe_g_all;
-- 商品库列表上多一个数，不用改商品库
call library.add_metric('sold', '卖过几单', 'orders', 'count', true);
