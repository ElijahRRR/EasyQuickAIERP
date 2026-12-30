-- 只给模拟用的几张表。正式的建表文件和队列的授权都在 docs/plan/schema/，这里一个字不改它。

create schema sim;
grant usage on schema sim to eqe_g_team, eqe_g_all;
-- 占位的订单：哪一张要哪几个商品、送到哪。正式的是订单行
create table sim.order_wants (
  team_id bigint not null, batch_id bigint not null, key text not null,
  product_id bigint not null, zip text not null,
  primary key (batch_id, key)
);
create index order_wants_of on sim.order_wants (product_id);
call core.team_table('sim.order_wants', 'insert');
-- 占位的审单：每个商品是多少钱、那个价是几点采的；at 是几点头一回知道的
create table sim.order_prices (
  team_id bigint not null, batch_id bigint not null, key text not null, outcome text not null,
  cost_cents integer, seen_at timestamptz, at timestamptz not null default clock_timestamp(),
  primary key (batch_id, key)
);
call core.team_table('sim.order_prices', 'insert, update (outcome, cost_cents, seen_at)');
-- 故意会坏的听众：坏不坏，做过哪几个
create table sim.flaky (broken boolean not null);
insert into sim.flaky values (true);
create table sim.flaky_seen (product_id bigint primary key);
grant select, update on sim.flaky to eqe_g_team;
grant select, insert on sim.flaky_seen to eqe_g_team;

-- ===== 加一种能采的东西：评分页 =====
-- 连同 kinds/ratings/ 里的两个文件，一共就这些。别的程序一个字没改
insert into collect.kinds values ('ratings', '评分页', '{rating,reviews}');
insert into collect.purposes (purpose, label, owner, kind, lane, needs, max_age, max_requests, pack, log_all)
  values ('ratings', '看评分', 'publish', 'ratings', 1, '{rating,reviews}', '7 days', 4, 50, true);
