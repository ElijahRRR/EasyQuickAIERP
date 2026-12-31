-- 模块 core：团队、隔离、按天和按月分开存的表。别的模块都踩在它上面，它谁都不认识。
-- 别的模块能用它的：
--   外键能指着 core.teams (id)
--   core.current_team()              这个事务是哪个团队
--   core.team_table('模块.表', …)     给一张团队表装上隔离，全系统只有这一个写法
--   core.timed_table('模块.表', …)    登记一张按天或按月分开存的表，留多久也写在这一行
--   core.deny('一句话')               当触发器用，碰到就拒绝
--   core.is_on('模块', 团队)          这一块开着没有。全系统只有这一个判断，不许自己去查 core.switches
--   core.site_ok()                   这份库认过没有。往外发之前都要问
--   core.put_counts(…)               标签上的数字存在这里，每个模块写自己的
--   core.put_sealed(…)               网页把一份密钥交给后台，自己读不回来
--   core.report_health(…)            报一声“我还活着”，或者“磁盘快满了”
--
-- ===== 这一套文件怎么用 =====
-- 目标表结构，PostgreSQL 18。定结构用的，不是迁移文件：正式改表仍然一次加一个 migrations/versions/ 里的文件，改完要和这里对得上。
-- 一个模块一个文件，一个文件一个 schema，名字一样。按文件名次序执行，从空库就能建起来。号码小的在下面，上面的能用下面的，下面的绝不提上面的。
-- 规则的测试在 tests/schema/ 里和模块同名的那个文件，跟着 pytest 一起跑。加一条规则、改一条规则，都要有一条改坏就红的测试，自己先改坏试一遍。
-- 表名一律写全“模块.表”。程序连库时 search_path 只留 jobs（任务队列自己的触发器要靠它找表），别的漏写一个当场报错。测试连库时整个清空。
-- 三类数据分开放：现在的样子（小、每次改）、发生过的事（只加，按月分）、给网页看的窄表。
-- 一个模块要用别的模块的东西，在数据库里只有两样：外键指着它文件开头写明的键；查它的 pub_ 视图。
-- 数据库函数只给自己那一块的程序调，别的模块从它的 public.py 进。例外只有两种：core 的函数谁都能调；建表文件里能调 core.team_table、core.timed_table、core.deny，和 library.add_metric、library.drop_metric。
-- 视图都要写 with (security_invoker = true)，不写就按建视图的人算，网页会看到全部团队。
-- 触发器只守自己模块的规矩，不替别的模块写表。要告诉别的模块“变了”，由程序在同一个事务里喊一声。
-- 喊一声就是往队列里排任务。队列的表由 Procrastinate 自己建在 jobs 里，不在这套文件里：后台要整张表，网页和写入者能往里加，采集接口碰不到。
-- “种类”（别的功能会往里加的）登记成表里的一行；“状态”（自己走到哪一步）写死在 check 里。
-- 只写要紧的列。用户、密钥、代理、审核结论这些还没写进来的表，见 03-database.md

-- ===== 一、账号 =====
-- 七个组。登录账号挂在组里：网页、后台、采集接口、写入者、看门各一个，互不通用。
do $$ declare r text; begin
  foreach r in array array['eqe_g_team','eqe_g_worker','eqe_g_all','eqe_g_collect','eqe_g_apply','eqe_g_audit','eqe_g_watch'] loop
    if not exists (select from pg_catalog.pg_roles where rolname = r) then execute format('create role %I nologin', r); end if;
  end loop;
end $$;
-- eqe_g_team    网页和后台：一次只看得到、只能写一个团队
-- eqe_g_worker  只给后台：往平台提交的账本只有它能写，网页写不了
-- eqe_g_all     看全部团队：只读，一个写的权限都没有
-- eqe_g_collect 采集接口：只碰 collect 里的几张表。商品、订单、店铺、密钥一张都碰不到
-- eqe_g_apply   写入者：把收件箱里的结果写进 catalog。只有它能写 catalog
-- eqe_g_audit   写共用的审核结论，只给审核后台。那张表第 6 步才建，现在它什么权限都没有
-- eqe_g_watch   看门：只读和写 core.health，另外能读任务队列。数据库里别的都碰不到
-- 建库和登录账号示例（密码在建库命令里生成）。<库名>_owner 是建表账号：
--   create database <库名> owner <库名>_owner;
--   revoke connect on database <库名> from public;       组是整个 PostgreSQL 共用的，库又缺省谁都连得上。不收掉，演练库、开发库的账号就能直接连进正式库，读得到也改得动
--   create role <库名>_web login in role eqe_g_team;      grant eqe_g_all to <库名>_web with inherit false, set true;
--   create role <库名>_worker login in role eqe_g_team, eqe_g_worker;   grant eqe_g_all to <库名>_worker with inherit false, set true;
--   create role <库名>_collector login in role eqe_g_collect;
--   create role <库名>_apply login in role eqe_g_apply;
--   create role <库名>_audit login in role eqe_g_team, eqe_g_audit;    grant eqe_g_all to <库名>_audit with inherit false, set true;   第 6 步起，审核后台用。不挂 worker：审核用不着提交账本
--   create role <库名>_watch login in role eqe_g_watch;
--   create role <库名>_backup login replication;       只能整份抄走，一张表都查不了。备份做没做成，由敲命令的那个程序去记
--   grant connect on database <库名> to <库名>_web, <库名>_worker, <库名>_collector, <库名>_apply, <库名>_watch;       只给自己这个库的账号。第 6 步起加上 <库名>_audit。备份不用给：它抄的是整份，不进哪一个库
--   谁能连是跟着库走的，照一个库复制出来的新库不带着它，revoke 和 grant 这两句要重新跑一遍
--   alter role <库名>_web set statement_timeout = '5s';  alter role <库名>_web set lock_timeout = '3s';
--   后台单独设更长的上限。inherit false 不能省，省了“看全部”会自动落到网页账号头上。
--   写入者每一句都是拿着编号找几十行，下面四种“整张翻”的走法一种都用不着，在它的账号上关掉。不关的话，新库、刚倒进一大批、还没统计过的时候，数据库以为表很小，会去翻整张表，一份从 1 毫秒变成 180 毫秒（实测）。别的账号不关
--   alter role <库名>_apply set enable_hashjoin = off;  alter role <库名>_apply set enable_mergejoin = off;  alter role <库名>_apply set enable_seqscan = off;  alter role <库名>_apply set enable_bitmapscan = off;
--   任务队列的表谁能用，在 jobs-grants.sql：Procrastinate 的表建好以后，用建表账号执行一次
-- 建表账号（跑迁移的）不受隔离限制，不然补数据会改到 0 行还显示成功。所以有两条规矩：
--   1. 网页、后台、采集绝不用建表账号。程序启动时查一遍自己的账号，是建表账号或管理员就不启动
--   2. 受控函数（security definer）里每一句都要自己写团队条件
-- 建团队只在命令行里做，用建表账号。

create schema core;
alter default privileges revoke execute on functions from public;   -- 新函数缺省谁都不能调，用到的逐个给
grant usage on schema core to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply, eqe_g_audit, eqe_g_watch;

-- 本事务是哪个团队。程序在事务第一句写进来，事务结束就没了；没写就是空，一行都看不到。
create function core.current_team() returns bigint language sql stable parallel safe
  return nullif(current_setting('app.team_id', true), '')::bigint;
grant execute on function core.current_team() to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply, eqe_g_audit;

create function core.deny() returns trigger language plpgsql as $$
begin raise exception '%', tg_argv[0] using errcode = 'check_violation'; end $$;

-- 每张团队表都用这一个模板：本团队一条，看全部一条，规则里没有“或者”。
-- p_across 是要跨团队干活的组（采集接口、写入者），多给一条不看团队的规则。它能做什么仍然要在那张表后面逐列写明
create procedure core.team_table(p_table regclass, p_grant text, p_across text default '') language plpgsql as $$
begin
  execute format('alter table %s enable row level security', p_table);
  execute format('create policy one_team on %s for all to eqe_g_team using (team_id = (select core.current_team())) with check (team_id = (select core.current_team()))', p_table);
  execute format('create policy all_teams on %s for select to eqe_g_all using (true)', p_table);
  execute format('grant select on %s to eqe_g_team, eqe_g_all', p_table);
  if p_grant <> '' then execute format('grant %s on %s to eqe_g_team', p_grant, p_table); end if;
  if p_across <> '' then execute format('create policy across on %s for all to %s using (true) with check (true)', p_table, p_across); end if;
end $$;

-- ===== 二、团队 =====
create table core.teams (
  id bigint generated always as identity primary key,
  name text not null unique check (name <> ''),
  created_at timestamptz not null default now()
);
alter table core.teams enable row level security;
create policy one_team on core.teams for select to eqe_g_team using (id = (select core.current_team()));
create policy all_teams on core.teams for select to eqe_g_all using (true);
grant select on core.teams to eqe_g_team, eqe_g_all;

-- ===== 三、按天、按月分开存的表 =====
-- 会到几千万行的表，一天或一个月是单独一小张，到期整张拿掉。登记在这里的才会建、才拿得掉。加一张，就是在那个模块的文件里多调一次 core.timed_table
create table core.timed_tables (
  parent regclass primary key,
  every text not null check (every in ('day','month')),
  keep integer not null check (keep >= 1),       -- 留几天，或几个月。要改留多久，改这个数
  ahead integer not null check (ahead >= 1)      -- 提前建好几个
);
grant select on core.timed_tables to eqe_g_worker;

-- 一张登记过的表，某一天落在哪一小张：从哪天到哪天、叫什么。没登记的直接报错
create function core.part_at(p_parent regclass, p_on date, out from_day date, out to_day date, out space text, out part text, out keep_from date)
  language plpgsql stable set search_path = pg_catalog as $$
declare r core.timed_tables%rowtype; one interval;
begin
  select * into r from core.timed_tables where parent = p_parent;
  if not found then raise exception '% 没登记成按天或按月分开存的表', p_parent using errcode = 'check_violation'; end if;
  one := ('1 ' || r.every)::interval;
  from_day := date_trunc(r.every, p_on::timestamp)::date;  to_day := (from_day + one)::date;
  keep_from := (date_trunc(r.every, now() at time zone 'utc') - r.keep * one)::date;
  select n.nspname, c.relname || '_' || to_char(from_day, case r.every when 'day' then 'YYYYMMDD' else 'YYYYMM' end) into space, part
    from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.oid = p_parent;
end $$;

create function core.add_part(p_parent regclass, p_on date) returns text
  language plpgsql security definer set search_path = pg_catalog set lock_timeout = '3s' as $$
declare p record; bydate boolean;
begin
  perform pg_advisory_xact_lock(hashtext('core.add_part'));          -- 两个后台同时来，后一个等一下
  select * into p from core.part_at(p_parent, p_on);
  if exists (select from pg_inherits where inhparent = p_parent and inhrelid = to_regclass(format('%I.%I', p.space, p.part))) then return p.part; end if;
  if to_regclass(format('%I.%I', p.space, p.part)) is not null then raise exception '% 已经摘下来了，不会自动挂回去', p.part; end if;
  select format_type(a.atttypid, a.atttypmod) = 'date' into bydate from pg_partitioned_table t join pg_attribute a on a.attrelid = t.partrelid and a.attnum = t.partattrs[0] where t.partrelid = p_parent;
  execute format('create table %I.%I (like %s including defaults including constraints including generated including storage)', p.space, p.part, p_parent);
  execute format('alter table %I.%I enable row level security', p.space, p.part);          -- 程序直接查小表什么都看不到
  -- 边界写死成标准时间，不随机器时区漂 8 小时
  if bydate then execute format('alter table %s attach partition %I.%I for values from (%L) to (%L)', p_parent, p.space, p.part, p.from_day, p.to_day);
  else execute format('alter table %s attach partition %I.%I for values from (%L) to (%L)', p_parent, p.space, p.part, p.from_day || ' 00:00+00', p.to_day || ' 00:00+00'); end if;
  return p.part;
end $$;

-- 整张拿掉：只认登记过的，只许拿掉够旧的
create function core.drop_part(p_parent regclass, p_on date) returns text
  language plpgsql security definer set search_path = pg_catalog set lock_timeout = '3s' as $$
declare p record;
begin
  select * into p from core.part_at(p_parent, p_on);
  if p.from_day >= p.keep_from then raise exception '还没到期，不许拿掉' using errcode = 'check_violation'; end if;
  if not exists (select from pg_inherits where inhparent = p_parent and inhrelid = to_regclass(format('%I.%I', p.space, p.part))) then return null; end if;
  execute format('alter table %s detach partition %I.%I', p_parent, p.space, p.part);
  execute format('drop table %I.%I', p.space, p.part);
  return p.part;
end $$;

-- 每天的后台任务照着它做：缺哪几张要建，哪几张到期了要拿掉。一张一个事务，做完再问一遍，应当是空的
create function core.parts_todo() returns table (parent regclass, on_day date, todo text)
  language plpgsql stable security definer set search_path = pg_catalog as $$
begin
  return query select t.parent, d::date, 'add' from core.timed_tables t join pg_class r on r.oid = t.parent,      -- 整个模块拿掉以后，留下的登记不算数
      generate_series(date_trunc(t.every, now() at time zone 'utc'), date_trunc(t.every, now() at time zone 'utc') + t.ahead * ('1 ' || t.every)::interval, ('1 ' || t.every)::interval) d,
      core.part_at(t.parent, d::date) p
    where not exists (select from pg_inherits i where i.inhparent = t.parent and i.inhrelid = to_regclass(format('%I.%I', p.space, p.part)));
  return query select t.parent, to_date(substring(c.relname from '\d+$'), case t.every when 'day' then 'YYYYMMDD' else 'YYYYMM' end), 'drop'
    from core.timed_tables t join pg_inherits i on i.inhparent = t.parent join pg_class c on c.oid = i.inhrelid
    where to_date(substring(c.relname from '\d+$'), case t.every when 'day' then 'YYYYMMDD' else 'YYYYMM' end) < (core.part_at(t.parent, current_date)).keep_from;
end $$;
grant execute on function core.add_part(regclass, date), core.drop_part(regclass, date), core.parts_todo() to eqe_g_worker;

-- 登记一张，顺手把前两个到后几个都建好。别的模块的文件里调它
create procedure core.timed_table(p_parent regclass, p_every text, p_keep integer, p_ahead integer) language plpgsql set search_path = pg_catalog as $$
begin
  insert into core.timed_tables (parent, every, keep, ahead) values (p_parent, p_every, p_keep, p_ahead);
  perform core.add_part(p_parent, (date_trunc(p_every, now() at time zone 'utc') + n * ('1 ' || p_every)::interval)::date) from generate_series(-2, p_ahead) n;
end $$;

-- ===== 四、关掉一块，没做成的，做过的 =====
-- 一行是一个关着的模块，没有行就是开着。team_id 空是整个系统都关，写了团队就只对它关
create table core.switches (
  module text not null check (module ~ '^[a-z_]+$'), team_id bigint references core.teams,
  why text not null check (why <> ''), by_whom text not null, at timestamptz not null default now(),
  unique nulls not distinct (module, team_id)
);
alter table core.switches enable row level security;
create policy shared_or_mine on core.switches for select to eqe_g_team using (team_id is null or team_id = (select core.current_team()));
create policy all_teams on core.switches for select to eqe_g_all using (true);
create policy across on core.switches for all to eqe_g_worker, eqe_g_apply using (true) with check (true);
grant select on core.switches to eqe_g_team, eqe_g_all, eqe_g_apply;
grant insert, delete on core.switches to eqe_g_worker;              -- 网页上点了关，排一个任务让后台来写：关哪一块要对着登记卡查，网页账号自己改不了
-- 这一块开着没有。写了团队，只要“全部关”或“只对它关”有一条就是关着；没写团队，只看“全部关”。程序都问它，不各自查表
create function core.is_on(p_module text, p_team bigint default null) returns boolean language sql stable security definer set search_path = pg_catalog as $$
  select not exists (select from core.switches s where s.module = p_module and (s.team_id is null or s.team_id = p_team))
$$;
grant execute on function core.is_on(text, bigint) to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply, eqe_g_audit;

-- 重试完还不行的任务：哪个模块、什么参数、什么错。修好了写 fixed_at，不删。参数里只有编号，没有内容，所以能给看全部的人看
create table core.failures (
  job_id bigint primary key, module text not null, task text not null, args jsonb not null, team_id bigint references core.teams,
  error text not null, times integer not null default 1 check (times > 0),
  first_at timestamptz not null default now(), last_at timestamptz not null default now(), fixed_at timestamptz, fixed_by text,
  check ((fixed_at is null) = (fixed_by is null))
);
create index failures_open on core.failures (module, last_at desc) where fixed_at is null;
alter table core.failures enable row level security;
create policy all_teams on core.failures for select to eqe_g_all using (true);
create policy across on core.failures for all to eqe_g_worker, eqe_g_audit using (true) with check (true);
grant select on core.failures to eqe_g_all;
grant select, insert, update on core.failures to eqe_g_worker, eqe_g_audit;

-- 重做一遍会多出东西的任务，做完在同一个事务里记一笔。再来一次，看见有这一笔就不做
create table core.done_jobs (job_id bigint primary key, at timestamptz not null default now());
grant select, insert on core.done_jobs to eqe_g_worker, eqe_g_audit;

-- ===== 五、这是不是认过的那份库 =====
-- 认的是三样：数据放在哪个文件夹、时间线、库名。从备份恢复，时间线会加一；拷到别处，文件夹会变；照正式库复制一份，库名会变。
-- 有一样对不上，就什么都不往外发：不连平台、不发采集的活、不发提醒、不花 AI 的钱。前两样由数据库拦（shops、submit、collect 的函数开头都问），后两样由发的程序问。
-- 只有命令行（建表账号）能认。建表账号要加入 pg_read_all_settings，不然读不到数据在哪个文件夹
create table core.site (
  only_row boolean primary key default true check (only_row),
  kind text not null check (kind in ('real','rehearsal','dev')),      -- 正式、演练、开发。程序启动时照它查地址。dev：平台只许填假的，采集可以接真代理，但只走测试那一档。rehearsal：平台、采集、提醒都只许填假的
  data_dir text not null, timeline integer not null, db_name text not null,
  by_whom text not null, why text not null check (why <> ''), at timestamptz not null default now()
);
create function core.site_kind() returns text language sql stable security definer set search_path = pg_catalog as $$
  select s.kind from core.site s where s.data_dir = current_setting('data_directory') and s.db_name = current_database() and s.timeline = (select c.timeline_id from pg_control_checkpoint() c)
$$;
create function core.site_ok() returns boolean language sql stable security definer set search_path = pg_catalog as $$ select core.site_kind() is not null $$;
grant execute on function core.site_kind(), core.site_ok() to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply, eqe_g_audit, eqe_g_watch;
-- 认这一份。返回 new 是头一次，same 是和上次一样，moved 是换过地方或恢复过：命令行看到 moved，要在同一个事务里关总闸、代次加一，关不成就整个退回
create function core.confirm_site(p_kind text, p_by text, p_why text) returns text language plpgsql set search_path = pg_catalog as $$
declare was text;
begin
  was := case when core.site_ok() then 'same' when exists (select from core.site) then 'moved' else 'new' end;
  insert into core.site (kind, data_dir, timeline, db_name, by_whom, why) select p_kind, current_setting('data_directory'), c.timeline_id, current_database(), p_by, p_why from pg_control_checkpoint() c
    on conflict (only_row) do update set kind = excluded.kind, data_dir = excluded.data_dir, timeline = excluded.timeline, db_name = excluded.db_name, by_whom = excluded.by_whom, why = excluded.why, at = now();
  return was;
end $$;

-- ===== 六、标签上的数字 =====
-- 每个列表的每个标签各有几个，数好存着，不现场数（一百多万个商品现场数要半秒）。放在 core，因为店铺、在卖、订单、商品库都要存，谁也不该去写别人的表
create table core.list_counts (
  team_id bigint not null references core.teams,
  module text not null check (module ~ '^[a-z_]+$'), list text not null, tab text not null,
  shop_id bigint,                                -- 空是全部店合起来
  n integer not null check (n >= 0), counted_at timestamptz not null default now(),
  unique nulls not distinct (team_id, module, list, tab, shop_id)
);
call core.team_table('core.list_counts', '');
-- 一个列表的全部标签一次交齐，整份换掉。只有后台能写，只写得了自己这个事务的团队
create function core.put_counts(p_module text, p_list text, p_tabs text[], p_shops bigint[], p_ns integer[]) returns void language plpgsql security definer set search_path = pg_catalog as $$
begin
  if core.current_team() is null then raise exception '没写是哪个团队' using errcode = 'check_violation'; end if;
  if cardinality(p_tabs) <> cardinality(p_shops) or cardinality(p_tabs) <> cardinality(p_ns) then raise exception '标签、店、数，个数不一样' using errcode = 'check_violation'; end if;
  perform pg_advisory_xact_lock(hashtextextended('core.list_counts ' || core.current_team() || ' ' || p_module || ' ' || p_list, 0));
  delete from core.list_counts where team_id = core.current_team() and module = p_module and list = p_list;
  insert into core.list_counts (team_id, module, list, tab, shop_id, n) select core.current_team(), p_module, p_list, t, s, n from unnest(p_tabs, p_shops, p_ns) v(t, s, n);
end $$;
grant execute on function core.put_counts(text, text, text[], bigint[], integer[]) to eqe_g_worker;

-- ===== 七、还活着没有 =====
-- 一行是一个程序，或看门量的一样东西（磁盘、备份多久没做）。后台、写入者、采集接口每 30 秒各报一次，看门只看这一张，两分钟没报就提醒
create table core.health (
  item text primary key check (item ~ '^[a-z_]+(:[A-Za-z0-9_.-]+)?$'),       -- 比如 worker:main、apply、disk、backup
  good boolean not null, says text not null check (says <> ''), version text, at timestamptz not null default now()
);
grant select on core.health to eqe_g_all, eqe_g_watch;
create function core.report_health(p_item text, p_good boolean, p_says text, p_version text default null) returns void language sql security definer set search_path = pg_catalog as $$
  insert into core.health (item, good, says, version) values (p_item, p_good, p_says, p_version)
    on conflict (item) do update set good = excluded.good, says = excluded.says, version = excluded.version, at = now();
$$;
grant execute on function core.report_health(text, boolean, text, text) to eqe_g_team, eqe_g_worker, eqe_g_collect, eqe_g_apply, eqe_g_audit, eqe_g_watch;

-- ===== 八、网页交给后台的密钥 =====
-- 店铺密钥、代理地址、出口怎么连：网页上填的人只能交，读不回来。网页先加密再存进来，任务里只带编号（没做成的任务会把参数记进 failures，所以参数里不许有内容）。
-- 后台取出来用，做完就删；一小时没人取的，后台每分钟清掉
create table core.sealed (
  id bigint generated always as identity primary key, module text not null check (module ~ '^[a-z_]+$'), what text not null check (what <> ''),
  body bytea not null, by_whom text not null, at timestamptz not null default now()
);
grant select, delete on core.sealed to eqe_g_worker;
create function core.put_sealed(p_module text, p_what text, p_body bytea, p_by text) returns bigint language sql security definer set search_path = pg_catalog as $$
  insert into core.sealed (module, what, body, by_whom) values (p_module, p_what, p_body, p_by) returning id
$$;
grant execute on function core.put_sealed(text, text, bytea, text) to eqe_g_team;
