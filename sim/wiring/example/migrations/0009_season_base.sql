create schema season;
create table season.marks (
  team_id bigint not null references core.teams,
  product_id bigint not null references catalog.products,
  hot boolean not null,
  primary key (team_id, product_id)
);
call core.team_table('season.marks', 'insert, update');
grant usage on schema season to eqe_g_team, eqe_g_all;
-- 商品库列表上多一个数，不用改商品库
call library.add_metric('season_hot', '当季', 'season', 'yes_no', true);
-- 上线时先关着。打开时自动从头算一遍，补上以前的商品
insert into core.switches (module, why, by_whom) values ('season', '刚上线，还没打开', '迁移');
