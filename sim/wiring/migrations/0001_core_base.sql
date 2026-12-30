-- 团队、隔离、开关、失败记录。账号名里的 eqe_g_ 在小样里会换成这个测试库自己的前缀。
create schema core;

create function core.current_team() returns bigint language sql stable parallel safe
  return nullif(current_setting('app.team_id', true), '')::bigint;

-- 每张团队表都用这一个模板：本团队一条，看全部一条，规则里没有“或者”
create procedure core.team_table(p_table regclass, p_grant text) language plpgsql as $$
begin
  execute format('alter table %s enable row level security', p_table);
  execute format('create policy one_team on %s for all to eqe_g_team using (team_id = (select core.current_team())) with check (team_id = (select core.current_team()))', p_table);
  execute format('create policy all_teams on %s for select to eqe_g_all using (true)', p_table);
  execute format('grant select on %s to eqe_g_team, eqe_g_all', p_table);
  if p_grant <> '' then execute format('grant %s on %s to eqe_g_team', p_grant, p_table); end if;
end $$;

create table core.teams (id bigint generated always as identity primary key, name text not null unique);
-- 一行是一个关着的模块，没有行就是开着。team_id 空是整个系统都关，写了团队就只对它关
create table core.switches (
  module text not null, team_id bigint references core.teams,
  why text not null, by_whom text not null, at timestamptz not null default now(),
  unique nulls not distinct (module, team_id)
);
-- 这一块开着没有。程序都问它，不各自查表
create function core.is_on(p_module text, p_team bigint default null) returns boolean language sql stable security definer set search_path = pg_catalog as $$
  select not exists (select from core.switches s where s.module = p_module and (s.team_id is null or s.team_id = p_team))
$$;
-- 没做成的任务：哪个模块、什么参数、什么错。关着时轮到、要存下来的也记在这里。修好了写 fixed_at，不删
create table core.failures (
  job_id bigint primary key, module text not null, task text not null, args jsonb not null, team_id bigint references core.teams,
  error text not null, times integer not null default 1,
  first_at timestamptz not null default now(), last_at timestamptz not null default now(), fixed_at timestamptz, fixed_by text,
  check ((fixed_at is null) = (fixed_by is null))
);
-- 重做会多出东西的任务，在这里记一笔“做过了”
create table core.done_jobs (job_id bigint primary key, at timestamptz not null default now());

grant usage on schema core to eqe_g_team, eqe_g_all, eqe_g_apply, eqe_g_collect;
grant select on core.teams to eqe_g_all, eqe_g_team;
grant select, insert, delete on core.switches to eqe_g_team;
grant select, insert, update on core.failures to eqe_g_team;
grant select, insert on core.done_jobs to eqe_g_team;

-- 队列。后台要整张表；写入者只往里加，收件箱那边喊一声用
grant usage on schema jobs to eqe_g_team, eqe_g_apply;
grant select, insert, update, delete on all tables in schema jobs to eqe_g_team;
grant usage on all sequences in schema jobs to eqe_g_team, eqe_g_apply;
grant select, insert on jobs.procrastinate_jobs, jobs.procrastinate_events to eqe_g_apply;
