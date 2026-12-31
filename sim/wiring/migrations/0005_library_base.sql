create schema library;
-- 商品库列表。价格是从 catalog 抄来的，抄的是几点采到的也记着
create table library.items (
  team_id bigint not null references core.teams,
  product_id bigint not null references catalog.products,
  cost_cents integer, stock integer,
  seen_at timestamptz, parser integer,
  primary key (team_id, product_id)
);
-- 别的模块算的数不在这张名单里，以后加的列也一样：只有 put_metric 写得进
call core.team_table('library.items', 'insert (team_id, product_id), update (cost_cents, stock, seen_at, parser)');

-- 列表上别的模块算的数，一个数一行登记、一列存放。空是还没算，不是 0
create table library.metrics (
  code text primary key check (code ~ '^[a-z0-9_]+$'), label text not null, owner text not null,
  unit text not null check (unit in ('cents', 'count', 'percent_x10', 'score_x10', 'yes_no')),
  can_filter boolean not null
);
-- 别的模块在自己的迁移里 call 它：加列和登记一次做完。新加的能筛，不能排：能排的要有索引，每天变的列多一个索引，每次改就多写一处
create procedure library.add_metric(p_code text, p_label text, p_owner text, p_unit text, p_can_filter boolean) language plpgsql as $$
begin
  execute format('alter table library.items add column %I integer', p_code);
  insert into library.metrics (code, label, owner, unit, can_filter) values (p_code, p_label, p_owner, p_unit, p_can_filter);
end $$;
-- 和 add_metric 成对。真的拆掉一块时，在它自己的迁移里 call：登记和列一起拿掉
create procedure library.drop_metric(p_code text) language plpgsql as $$
begin
  delete from library.metrics where code = p_code;
  if not found then raise exception '没登记的数：%', p_code; end if;
  execute format('alter table library.items drop column %I', p_code);
end $$;
-- 写数的唯一入口。只改自己团队的，没变的不写。先按次序锁，两个后台同时写才不会互相等死
create function library.put_metric(p_code text, p_ids bigint[], p_values integer[]) returns void language plpgsql security definer set search_path = pg_catalog as $$
begin
  if not exists (select from library.metrics where code = p_code) then raise exception '没登记的数：%', p_code; end if;
  perform 1 from library.items where team_id = core.current_team() and product_id = any (p_ids) order by product_id for no key update;
  execute format('update library.items t set %1$I = v.n from unnest($1, $2) as v(id, n) where t.team_id = core.current_team() and t.product_id = v.id and t.%1$I is distinct from v.n', p_code) using p_ids, p_values;
end $$;
-- 商品库里有哪些商品
create view library.pub_items with (security_invoker = true) as select team_id, product_id from library.items;
grant usage on schema library to eqe_g_team, eqe_g_all;
grant select on library.metrics, library.pub_items to eqe_g_team, eqe_g_all;
