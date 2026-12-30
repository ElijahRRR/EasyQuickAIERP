create schema submit;
-- 能对店铺做的动作，一种一行。没登记的存不进来。每种怎么拼、调哪个接口，写在 platforms/<平台>/send.py
create table submit.actions (
  action text primary key, label text not null, destroys boolean not null,
  about_kind text not null default 'listing' check (about_kind ~ '^[a-z_]+$'),    -- 对着哪一类东西做：在卖的商品、广告计划、一条消息
  put_by text not null,                        -- 归哪一块放。别的块往账本里放它，检查会拦
  stopped boolean not null default false,      -- 用它的那一块拆了。账本里交过，所以不删；新的记不进来
  unique (action, about_kind)
);
-- 小样没有改价那一块，这两样是人在账本页上点的，所以归 submit 自己
insert into submit.actions (action, label, destroys, put_by) values ('price', '改价', false, 'submit'), ('retire', '停用', true, 'submit');
-- 账本。先记下来再交，交到一半断了也查得到
create table submit.sends (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams, shop_id bigint not null,
  action text not null, body jsonb not null,
  about text not null check (about ~ '^[a-z_]+:[1-9][0-9]*$'),       -- 对着什么：listing:12、ad_plan:9
  about_kind text not null generated always as (split_part(about, ':', 1)) stored,
  state text not null default 'ready' check (state in ('ready', 'sending', 'sent', 'done', 'refused')),
  receipt text, why text,                      -- 平台给的收条号；没交的原因
  foreign key (team_id, shop_id) references shops.shops (team_id, id),
  foreign key (action, about_kind) references submit.actions (action, about_kind)     -- 改价不能对着广告计划
);
call core.team_table('submit.sends', 'insert, update');
create function submit.not_stopped() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from submit.actions a where a.action = new.action and a.stopped) then
    raise exception '% 这个动作已经停用', new.action using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger not_stopped before insert on submit.sends for each row execute function submit.not_stopped();
grant usage on schema submit to eqe_g_team, eqe_g_all;
grant select on submit.actions to eqe_g_team, eqe_g_all;
