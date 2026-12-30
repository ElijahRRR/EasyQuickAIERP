-- 模块 work：点一次一张单，要做的先存成清单，后台照着一个一个记。谁的按钮、谁的定时都用它，它不懂清单里是什么。
-- 别的模块能用它的：外键能指着 work.runs (team_id, id, month)。单的种类（kind）由各模块自己起名，它不管。

create schema work;
grant usage on schema work to eqe_g_team, eqe_g_all;

create table work.runs (
  id bigint generated always as identity primary key, team_id bigint not null references core.teams,
  kind text not null, by_whom text not null, click_id uuid not null,      -- 点下去那一刻生成，断网重发用同一个
  by_system boolean not null default false,      -- 系统到点自己排的，没有人点。留多久按它分
  month date not null default date_trunc('month', now() at time zone 'utc')::date,
  state text not null default 'draft' check (state in ('draft','asked','queued','running','waiting','done','failed','stopped','expired')),
  good_until timestamptz not null default now() + interval '1 hour',      -- 预览留到几点。过了没人确认就作废，要重新算一遍。请人点头的留 24 小时。按时确认了的，数据库改成再过 24 小时：这么久还没轮到开始，也作废
  needs_nod boolean not null default false,      -- 要管理员点头才能开始。成员做的、会毁东西的，建单时就写真；到过 asked 的，数据库自己写真
  nod_by text, nod_at timestamptz,               -- asked 是做好了预览、等管理员点头。谁点的头，几点
  attempt integer not null default 0, busy_key text, beat_at timestamptz, stop_at timestamptz,
  total integer, done integer not null default 0, skipped integer not null default 0, failed integer not null default 0,
  shop_id bigint, reason_code text, why text,    -- 没做成的原因：哪一种，和给人看的一句话
  stats jsonb not null default '{}',             -- 每种“没改”各几个，比如“运费没采到，3,000 个没改价”。没有它就没人知道
  created_at timestamptz not null default now(), started_at timestamptz, finished_at timestamptz,      -- started_at 是头一回真的开始做，由数据库写，程序填什么都不算
  foreign key (team_id, shop_id) references shops.shops (team_id, id), unique (team_id, id, month), unique (team_id, by_whom, click_id),
  check ((nod_by is null) = (nod_at is null))
);
create unique index runs_busy on work.runs (team_id, busy_key) where busy_key is not null and state in ('queued','running');
create index runs_of_shop on work.runs (team_id, shop_id, kind, id desc);        -- 店铺页：每家店每件事最近一次的进度；开单前看这件事是不是已经在做
create index runs_live on work.runs (team_id, id desc) where state in ('queued','running','waiting');     -- “在做”标签和进度卡，反复问
create index runs_bad on work.runs (team_id, id desc) where state = 'failed' or failed > 0;               -- “没做成”标签
create index runs_asked on work.runs (team_id, created_at) where state = 'asked';        -- 待办“同事请你点头”
create index runs_unsure on work.runs (good_until) where state in ('draft','asked','queued') and started_at is null;      -- 每分钟把过了点还没开始的写成作废
-- 网页只写人定的：做什么、排不排队、点头、叫停、几个、为什么。做什么、哪家店、谁建的，只在建的时候写。是不是系统排的、几点建的、几个做成了，只有后台能写
call core.team_table('work.runs', 'insert (team_id, kind, by_whom, click_id, state, good_until, needs_nod, busy_key, shop_id, total, why), update (state, needs_nod, nod_by, nod_at, stop_at, good_until, total, why)');
grant insert, update on work.runs to eqe_g_worker;
-- 一张单能不能往下走，只在这里判。绕路也不行：改回草稿、先写成没做成、中间跳一步，都要过这几句
create function work.run_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'INSERT' then new.started_at := null;                               -- 建的时候自己填的不算，不然过了点还能做
  else
    if old.state in ('done','stopped','expired') and new.state <> old.state then
      raise exception '这张单已经结束，卡住的旧线程不能把它改回来' using errcode = 'check_violation'; end if;
    -- 从没开始过的，过了时间就不能再做，不管现在走到哪；也不能把时间往后推。真做过、没做成再重试的不算
    if old.started_at is null and old.good_until < now()
       and (new.good_until is distinct from old.good_until
            or new.state <> old.state and new.state not in ('stopped','expired') and (new.state <> 'failed' or old.state in ('draft','asked'))) then
      raise exception '预览过了时间，只能停掉或作废，要做就重新算一遍' using errcode = 'check_violation'; end if;
    if old.needs_nod and not new.needs_nod then raise exception '要管理员点头的，不许改回不用点头' using errcode = 'check_violation'; end if;
    if old.needs_nod and old.state <> 'draft' and new.state <> 'draft' and (new.kind, new.shop_id, new.total) is distinct from (old.kind, old.shop_id, old.total) then
      raise exception '请人点头的单，做什么、哪家店、几个都不能换，要改先退回草稿' using errcode = 'check_violation'; end if;
    if new.state in ('draft','asked') and new.state <> old.state then new.nod_by := null; new.nod_at := null;                 -- 退回去重做的，点过的头不算了
    elsif old.nod_by is not null and old.state not in ('draft','asked') and (new.nod_by, new.nod_at) is distinct from (old.nod_by, old.nod_at) then
      raise exception '谁点的头、几点点的，记下来以后不能改' using errcode = 'check_violation'; end if;
    new.started_at := old.started_at;
  end if;
  if new.state in ('draft','asked') then new.started_at := null;                 -- 退回去重做的，也不算开始过
  elsif new.state in ('running','waiting') then new.started_at := coalesce(new.started_at, now()); end if;
  -- 按时确认了的，给 24 小时轮到它。不给的话，快到点才确认的、排着队时停过一次机的，就再也开始不了
  if new.state = 'queued' and (tg_op = 'INSERT' or old.state in ('draft','asked')) then new.good_until := greatest(new.good_until, now() + interval '24 hours'); end if;
  new.needs_nod := new.needs_nod or new.state = 'asked';
  if new.needs_nod and new.nod_by is null and new.state in ('queued','running','waiting','done') then
    raise exception '这一份要管理员点头，没写是谁点的，不能开始' using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger run_guard before insert or update on work.runs for each row execute function work.run_guard();
create table work.run_items (
  month date not null, run_id bigint not null, seq integer not null, team_id bigint not null,
  target_type text not null, target_key text not null, base jsonb, want jsonb,    -- 预览那一刻的值，和要改成的值
  state text not null default 'waiting' check (state in ('waiting','handed','accepted','refused','no_verdict','done','skipped','failed','stopped')),
  why text, primary key (month, run_id, seq),
  foreign key (team_id, run_id, month) references work.runs (team_id, id, month),
  check (state not in ('skipped','failed','refused','no_verdict') or why is not null)   -- 没成必须写原因
) partition by range (month);
call core.team_table('work.run_items', 'insert (month, run_id, seq, team_id, target_type, target_key, base, want, state, why), update (base, want, state, why)');     -- 是哪张单的哪一个，记下来以后谁都改不了
create trigger item_stopped before update on work.run_items for each row
  when (old.state = 'stopped' and new.state <> old.state) execute function core.deny('已经停了的，不能再往下做');
-- 请人点头的单，点头的人看到哪几个，做的就是哪几个。不是草稿以后，清单不许加，要改成的值不许换，跳过的也不许再拿回来做；做到哪一步、为什么，照样能写
create function work.items_fixed() returns trigger language plpgsql as $$
declare touched bigint[];
begin
  select array_agg(distinct run_id) into touched from rows_in;                   -- 先看是哪几张单，再去问单。一个一个问，1 万个要多花半秒
  perform 1 from work.runs r where r.id = any (touched) order by r.id for share;           -- 正在加的时候，点头要等
  if exists (select from work.runs r where r.id = any (touched) and r.needs_nod and r.state <> 'draft') then
    raise exception '请人点头的单，清单不能再加，要改先退回草稿' using errcode = 'check_violation'; end if;
  return null;
end $$;
create trigger items_fixed after insert on work.run_items referencing new table as rows_in for each statement execute function work.items_fixed();
create function work.item_fixed() returns trigger language plpgsql as $$
declare touched bigint[];
begin
  select array_agg(distinct n.run_id) into touched from rows_new n join rows_old o on o.month = n.month and o.run_id = n.run_id and o.seq = n.seq
   where (o.base, o.want) is distinct from (n.base, n.want) or o.state = 'skipped' and n.state <> 'skipped';
  if touched is null then return null; end if;                                   -- 只记做到哪一步的，不碰那张单
  perform 1 from work.runs r where r.id = any (touched) order by r.id for share;           -- 正在换的时候，点头也要等
  if exists (select from work.runs r where r.id = any (touched) and r.needs_nod and r.state <> 'draft') then
    raise exception '请人点头的单，清单不能换，要改先退回草稿' using errcode = 'check_violation'; end if;
  return null;
end $$;
create trigger item_fixed after update on work.run_items referencing old table as rows_old new table as rows_new for each statement execute function work.item_fixed();
call core.timed_table('work.run_items', 'month', 6, 3);
-- 清旧单：系统自己排的、全做成的留 7 个月，人点的和没做成的留 2 年，从做完那天算。每家店每 10 分钟拉一次单就多一行，不清会一直涨。
-- 比清单多留一个月，因为清单指着它：先拿掉清单的旧月份，再调这个。全系统一起清，一次最多删 p_max 张，返回删了几张，后台接着调到 0
create function work.clear_runs(p_max integer) returns integer language sql security definer set search_path = pg_catalog as $$
  with old as (
    select r.id from work.runs r
     where r.state in ('done','failed','stopped','expired')
       and coalesce(r.finished_at, r.created_at) < now() - case when r.by_system and r.state = 'done' and r.failed = 0 then interval '7 months' else interval '2 years' end
       and not exists (select from work.run_items i where i.month = r.month and i.run_id = r.id)
     order by r.id limit p_max),
  gone as (delete from work.runs r using old where r.id = old.id returning 1)
  select count(*)::integer from gone
$$;
grant execute on function work.clear_runs(integer) to eqe_g_worker;
