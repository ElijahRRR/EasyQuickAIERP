-- 模块 orders：订单。主表存好状态和排序时间，打开时不再现场算。机审、采购也归它，还没写进来。
-- 别的模块能用它的：外键能指着 orders.orders (team_id, id)、orders.order_lines (team_id, id)。
-- 它要价格，查 catalog.pub_offers；要采，调 catalog/public.py 的 want()，用途写 collect 登记的 order_check。
-- 价格变了，听 catalog.offers_changed 重审；价格没变那一声不会喊，所以还要听 collect.batch_done，这一批采完了就接着审。
-- 30 天卖了几件由它算好，从 library 和 listings 的 public.py 放进去。听到 library.products_added，给新加的也算一遍，没卖过的写 0；不写就一直是“还没算”。

create schema orders;
grant usage on schema orders to eqe_g_team, eqe_g_all;

create table orders.orders (
  id bigint generated always as identity primary key,
  team_id bigint not null, shop_id bigint not null, po text collate "C" not null, customer_order_no text collate "C",
  ordered_at timestamptz, first_seen_at timestamptz not null default now(),
  sort_at timestamptz generated always as (coalesce(ordered_at, first_seen_at)) stored,
  -- 下面这些由 orders.recalc_orders 一处算，网页和后台的账号都写不了
  status text not null default 'new' check (status in ('new','created','acknowledged','shipped','delivered','refund','cancelled')),
  -- 还没发货的几行里，各有几行等着这件事。一单里一件要买、一件不买，就同时在“要买”和“要取消”两个标签里，所以标签的数加起来可以大于总数
  n_decide smallint not null default 0,          -- 要你定：机器说拿不准，或者机器说不买、人还没定
  n_unsure smallint not null default 0,          -- 其中机器拿不准的
  n_waiting smallint not null default 0,         -- 在审
  n_cancel smallint not null default 0,          -- 要取消：人定了不买，沃尔玛那边还没取消
  n_buy smallint not null default 0,             -- 要买
  n_placed smallint not null default 0,          -- 等单号：登记了采购，沃尔玛还没显示发货
  stage text check (stage in ('decide','buy','cancel','waiting','placed','moving','closed')),       -- 只用来在列表上写一个词：要你定、要买、要取消、在审、等单号、在路上、了结。筛选和数数都不用它。空是启用店铺时拉回来的老单，从没审过，只在“全部”里
  total_cents integer, version integer not null default 0,
  unique (team_id, id), unique (shop_id, po), foreign key (team_id, shop_id) references shops.shops (team_id, id)
);
create index orders_list on orders.orders (team_id, sort_at desc, id desc);
-- 一个标签一个小索引，只收还等着这件事的，都很小。待办里订单那四种也靠它们数。
-- 查“要你定”的地方（标签、待办、菜单上的数）都要去掉关了“机审拿不准的由用户看”的店，店铺关没关不存在这里，改一次开关才不用重算整店：
--   n_decide > 0 and (shop_id <> all (关了的店) or n_decide > n_unsure)      机器说不买的照样要人定，不管关没关
--   店铺页那句“拿不准几单，没人看”正好数剩下的：n_decide > 0 and n_decide = n_unsure and shop_id = any (关了的店)
-- 查“要取消”，除了 n_cancel > 0，还要有一行没在藏着：那一行的 cancel_asked_at 是空，或者过了 1 小时
create index orders_decide on orders.orders (team_id, sort_at desc, id desc) where n_decide > 0;
create index orders_waiting on orders.orders (team_id, sort_at desc, id desc) where n_waiting > 0;
create index orders_cancel on orders.orders (team_id, sort_at desc, id desc) where n_cancel > 0;
create index orders_buy on orders.orders (team_id, sort_at desc, id desc) where n_buy > 0;
create index orders_placed on orders.orders (team_id, sort_at desc, id desc) where n_placed > 0;
create index orders_moving on orders.orders (team_id, sort_at desc, id desc) where status = 'shipped';           -- 在路上
create index orders_po on orders.orders (team_id, po);
create index orders_customer on orders.orders (team_id, customer_order_no);
-- 网页一列都写不了：订单是后台拉来的，人定的都在订单行上。上面算出来的那几样，后台也写不了。以后加一列，要写明给谁
call core.team_table('orders.orders', '');
grant insert (team_id, shop_id, po, customer_order_no, ordered_at), update (customer_order_no, ordered_at) on orders.orders to eqe_g_worker;

create table orders.order_lines (
  id bigint generated always as identity primary key,
  team_id bigint not null, order_id bigint not null,
  line_no text not null check (line_no <> ''),     -- 平台没给行号要报出来，不能悄悄并成一行
  sku text collate "C" not null, product_id bigint references catalog.products, title text,
  qty integer check (qty >= 0),                    -- 空是没读到，不当成 1
  goods_cents integer,                             -- 整行的商品金额，不是单价：买 2 件，沃尔玛给的就是 2 件的钱。空是没拿到，不是 0
  status text not null default 'new' check (status in ('new','created','acknowledged','shipped','delivered','refund','cancelled')),   -- 平台说的。平台没给，或给了不认识的，记 new，并把原文报出来
  verdict text check (verdict in ('pass','reject','unsure','waiting')),   -- 机器说的，只是建议：reject 也要人定，不会自己变成“要取消”。空是还没审过，和“通过”是两回事
  decision text check (decision in ('approved','rejected')),              -- 人定的，和机器的分开存。人定过的，机器重审也不动它
  bought_at timestamptz,                           -- 采购登记够数的那一刻，只有 orders.put_bought 写得进。买了一半的还是空
  cancel_asked_at timestamptz,                     -- 人点了“我去取消了”。“要取消”里先藏 1 小时，到点沃尔玛还没取消就再出来。人改决定时清空
  unique (order_id, line_no), unique (team_id, id), foreign key (team_id, order_id) references orders.orders (team_id, id)     -- 机审结论、人的决定、采购单都指着这一行
);
create index order_lines_sku on orders.order_lines (team_id, sku);
create index order_lines_product on orders.order_lines (team_id, product_id);
-- 网页只写人定的三样：买不买、我去取消了、货源。平台说的、机器说的只有后台能写；买够没有，从 orders.put_bought 进
call core.team_table('orders.order_lines', 'update (decision, cancel_asked_at, product_id)');
grant insert (team_id, order_id, line_no, sku, product_id, title, qty, goods_cents, status, verdict), update (sku, title, qty, goods_cents, status, verdict) on orders.order_lines to eqe_g_worker;

-- 改订单行、或者改 orders.ordered_at 的事务，三步：先 lock_orders，再改，最后 recalc_orders。“在审”要看下单时间在不在 3 天内，用详情接口改正了时间也要重算。
-- 拉订单也一样：先按订单号排好、插没见过的订单头（已有的什么都不做），再锁，再改。先改行再锁，会和拉订单互相等死
-- 下面三个用建表账号的身份跑（算出来的那几列程序自己写不了），所以每一句都写明团队
create function orders.lock_orders(p_ids bigint[]) returns void language sql security definer set search_path = pg_catalog
  begin atomic select 1 from orders.orders where team_id = core.current_team() and id = any (p_ids) order by id for no key update; end;
create function orders.recalc_orders(p_ids bigint[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare n integer;
begin
  perform orders.lock_orders(p_ids);
  update orders.orders o
     set status = s.status, stage = r.stage, total_cents = s.total, version = o.version + 1,
         n_decide = s.n_decide, n_unsure = s.n_unsure, n_waiting = w.n_waiting, n_cancel = s.n_cancel, n_buy = s.n_buy, n_placed = s.n_placed
    from (select l.order_id,
                 count(coalesce(l.verdict, l.decision)) filter (where a.at is not null) = 0 as untouched,
                 -- 几行走得不一样快，整单算走得最慢的那一行，不然发了一半的单会从“待发货”里消失。取消的行不算，除非全取消了
                 coalesce((array['new','created','acknowledged','shipped','delivered','refund'])[min(array_position(array['new','created','acknowledged','shipped','delivered','refund'], l.status)) filter (where l.status <> 'cancelled')], 'cancelled') as status,
                 count(a.at) as n_open, count(*) filter (where a.at in ('unsure','reject')) as n_decide, count(*) filter (where a.at = 'unsure') as n_unsure,
                 count(*) filter (where a.at = 'waiting') as n_waiting, count(*) filter (where a.at = 'cancel') as n_cancel,
                 count(*) filter (where a.at = 'buy') as n_buy, count(*) filter (where a.at = 'placed') as n_placed,
                 -- 有一行没拿到价，整单金额就是空，不给一个偏小的数
                 case when count(*) filter (where l.status <> 'cancelled') = count(l.goods_cents) filter (where l.status <> 'cancelled')
                      then (sum(l.goods_cents::bigint) filter (where l.status <> 'cancelled'))::integer end as total
            from orders.order_lines l,
                 -- 一行在等哪件事，发了货的不等。人定了不买的排在“买过了”前面：登记采购以后又改成不买，还是要去沃尔玛取消。没审过的算在审，不能当成要买
                 lateral (select case when l.status not in ('new','created','acknowledged') then null when l.decision = 'rejected' then 'cancel' when l.bought_at is not null then 'placed'
                                      when l.decision = 'approved' or l.verdict = 'pass' then 'buy' when l.verdict in ('unsure','reject') then l.verdict else 'waiting' end as at) a
           where l.team_id = core.current_team() and l.order_id = any (p_ids) group by l.order_id) s
         join orders.orders b on b.team_id = core.current_team() and b.id = s.order_id,
         -- 机审只审最近 3 天的单。更早的、一行都没审过的不算在审，不然启用一家店拉回 180 天，几百张老单会一直挂在“在审”。
         -- 所以拉单时就给最近 3 天下单、没发货的新行写上 waiting，和订单行在同一个事务里，不等机审来写：写过 waiting 的不管过了几天都还在，机审停几天也不会丢单。漏写的只有 3 天内看得到，过了 3 天，下一次重算就从“在审”消失，机审也不会再挑到它
         lateral (select case when s.untouched and b.sort_at < now() - interval '3 days' then 0 else s.n_waiting end as n_waiting) w,
         -- 几行在等不一样的事，写最要人动手的那一个
         lateral (select case when s.n_decide > 0 then 'decide' when s.n_buy > 0 then 'buy' when s.n_cancel > 0 then 'cancel' when w.n_waiting > 0 then 'waiting' when s.n_placed > 0 then 'placed'
                              when s.n_open > 0 then null when s.status = 'shipped' then 'moving' else 'closed' end as stage) r
   where o.team_id = core.current_team() and o.id = s.order_id
     and (o.status, o.stage, o.total_cents, o.n_decide, o.n_unsure, o.n_waiting, o.n_cancel, o.n_buy, o.n_placed)
         is distinct from (s.status, r.stage, s.total, s.n_decide, s.n_unsure, w.n_waiting, s.n_cancel, s.n_buy, s.n_placed);
  get diagnostics n = row_count;  return n;
end $$;
-- 登记采购：这几行，每一行一共买了几件。几笔加起来，取消、退掉的不算。买够了才写 bought_at，这一单从“要买”到“等单号”；没买够、退了不够了，就是空，还在“要买”。
-- 沃尔玛没给要几件的（qty 空），分不清买没买够，也算没买够。要几件变了，再调一次。它自己把锁、改、重算三步都做了，返回改了几行。
-- 第 4 步建 orders.purchases（一笔采购一行）时，改成由它自己把那几笔加起来，不再由程序给总数
create function orders.put_bought(p_lines bigint[], p_qtys integer[]) returns integer language plpgsql security definer set search_path = pg_catalog as $$
declare o bigint[]; n bigint;
begin
  if cardinality(p_lines) is distinct from cardinality(p_qtys) then raise exception '订单行和件数个数不一样' using errcode = 'check_violation'; end if;
  if exists (select from unnest(p_qtys) q where q is null or q < 0) then raise exception '买了几件没写，或者写成了负数' using errcode = 'check_violation'; end if;
  select array_agg(distinct l.order_id), count(*) into o, n from orders.order_lines l where l.team_id = core.current_team() and l.id = any (p_lines);
  if n is distinct from cardinality(p_lines) then raise exception '有的订单行找不到，或者写了两遍' using errcode = 'check_violation'; end if;
  perform orders.lock_orders(o);
  update orders.order_lines l set bought_at = case when l.bought_at is null then now() end
    from unnest(p_lines, p_qtys) as v(id, n)
   where l.team_id = core.current_team() and l.id = v.id and (l.bought_at is null) = coalesce(v.n > 0 and v.n >= l.qty, false);        -- 只改变了的：原来空、现在够了的写上，原来有、现在不够的清空
  get diagnostics n = row_count;
  perform orders.recalc_orders(o);  return n;
end $$;
grant execute on function orders.lock_orders(bigint[]), orders.recalc_orders(bigint[]), orders.put_bought(bigint[], integer[]) to eqe_g_team;
