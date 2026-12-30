create schema ads;
-- 一家店的一个广告计划，花了多少、带来多少，都是平台说的
create table ads.plans (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams, shop_id bigint not null,
  code text collate "C" not null,              -- 平台那边的编号。交给平台的是它，不是我们的 id
  product_id bigint not null references catalog.products,
  spent_cents integer not null, sold_cents integer not null,
  bid_send bigint, bid_state text check (bid_state in ('asked', 'done', 'refused')), bid_why text,      -- 最近一次改出价：账本里哪一条，成没成
  check ((bid_send is null) = (bid_state is null)),
  unique (team_id, shop_id, code),
  foreign key (team_id, shop_id) references shops.shops (team_id, id)
);
call core.team_table('ads.plans', 'insert, update');
grant usage on schema ads to eqe_g_team, eqe_g_all;
-- 商品库列表上多一个数，不用改商品库
call library.add_metric('ads_spent', '广告费', 'ads', 'cents', true);
-- 多一个会改店铺的动作：不毁东西，对着的是广告计划，只归广告这一块放
insert into submit.actions (action, label, destroys, about_kind, put_by) values ('ad_bid', '改广告出价', false, 'ad_plan', 'ads');
