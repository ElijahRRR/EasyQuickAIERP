-- 模块 board：待办和提醒。待办有哪几件不存在这里：每一种是一句查询，查那个模块自己的表，状态一变它就没了，不会和真的对不上。
-- 这里只记两样查不出来的：谁把哪一件放一放到几点，哪一件已经推过。别的模块不许指着它。

create schema board;
grant usage on schema board to eqe_g_team, eqe_g_all;

-- 先放一放。target 是那一种待办自己的编号，一件一行。team_id 空是机器、后台活那几种，只由后台替超级用户写。
-- 几点放的、第几次，都由数据库写，网页写不了，也删不了。每种待办登记时交一个“这几个还在不在”的函数，后台每 10 分钟拿它问一遍，那一件没了就把这里和下面那张表的行都删掉，下次再出现又能放两次
create table board.snoozes (
  team_id bigint references core.teams, todo text not null check (todo ~ '^[a-z_.]+$'), target text not null,
  until timestamptz not null, why text not null check (why <> ''), by_whom text not null, at timestamptz not null default now(),
  times smallint not null default 1 check (times between 1 and 2),             -- 同一件最多放两次
  unique nulls not distinct (team_id, todo, target), check (until >= at and until <= at + interval '7 days')
);
call core.team_table('board.snoozes', 'insert (team_id, todo, target, until, why, by_whom), update (until, why, by_whom)', 'eqe_g_worker');
grant delete on board.snoozes to eqe_g_worker;
create function board.snooze_again() returns trigger language plpgsql as $$
begin
  if new.until <= now() then new.until := least(old.until, now()); return new; end if;     -- 提前拿回来：马上到点，不算又放一次，也不清零
  new.times := old.times + 1;  new.at := now();  return new;
end $$;
create trigger snooze_again before update of until on board.snoozes for each row execute function board.snooze_again();

-- 推过没有。只有后台写。那一件没了就删掉这一行，下次再出现才会再推。机器和规则数据那几种不属于哪个团队，team_id 空
create table board.pushes (
  team_id bigint references core.teams, todo text not null check (todo ~ '^[a-z_.]+$'), target text not null,
  how text not null check (how in ('now','digest')), at timestamptz not null default now(), message_id text,
  unique nulls not distinct (team_id, todo, target)
);
call core.team_table('board.pushes', '', 'eqe_g_worker');
grant select, insert, delete on board.pushes to eqe_g_worker;
