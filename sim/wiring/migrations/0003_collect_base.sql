create schema collect;
-- 能采的东西。别的模块在自己的迁移里加一行，就多一种
create table collect.kinds (kind text primary key, label text not null);
-- 采集交上来的原样放这里。写入者再一份一份写进各模块的表
create table collect.inbox (
  id bigint generated always as identity primary key,
  parcel uuid not null unique,                 -- 采集给的编号，重交一次不会多一份
  kind text not null references collect.kinds,
  body jsonb not null,
  state text not null default 'waiting' check (state in ('waiting', 'done', 'failed')),
  error text,
  at timestamptz not null default now()
);
create index inbox_waiting on collect.inbox (id) where state = 'waiting';
grant usage on schema collect to eqe_g_collect, eqe_g_apply, eqe_g_team;
grant select on collect.kinds to eqe_g_collect;
grant insert, select on collect.inbox to eqe_g_collect;
grant select, update on collect.inbox to eqe_g_apply;
grant select, update, delete on collect.inbox to eqe_g_team;
