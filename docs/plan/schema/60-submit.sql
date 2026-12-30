-- 模块 submit：往平台交东西，全系统唯一的出口。一本账，状态怎么走由数据库把关，不靠程序自觉。
-- 别的模块能用它的：外键能指着 submit.submissions (team_id, id, month)；要改店里的东西、要停用删除，调它的 public.py，它往 submit.pending_changes 或 submit.removals 放一条。别的模块不自己写这里的表，也不直接调这里的函数。
-- 连平台之前还要领一个名额。名额在店铺那一块（shops.take_call），不在这里：测试连接、拉在线商品也要领，那两样在这一块下面，用不到这里的东西。
-- 多一种动作、多一个提议停用删除的来源：各加一行登记，写在用它的那一块自己的文件里，不改表也不改函数。
-- 账本不只管在卖的商品。每一条都写明“对着什么”（about），比如 listing:12、message:55、ad_plan:9，冒号前面是哪一类，后面是那一类自己的编号。占位、去重、一批里不许重复，都按它数。
-- 对着在卖商品的，另外填 listing_id，数据库查三样对不对得上：团队、店、和 about 里那一个。对着别的，listing_id 空着；那个东西是不是这家店的，由放进来的那一块自己先查，账本不认识它。
-- 谁关心结果，听 submit.settled，再到 public.py 问那一批成没成。由程序在收口的那个事务里喊，账本不认识任何一个听的人。

create schema submit;
grant usage on schema submit to eqe_g_team, eqe_g_all;

-- ===== 一、登记表 =====
-- 能对店铺做的动作，一种一行。没登记的一律拒绝。destroys 没有缺省值：加动作的人必须回答“它毁不毁东西”，毁东西的要有每天上限
create table submit.actions (
  action text primary key check (action ~ '^[a-z_]+$'), label text not null,
  destroys boolean not null,
  old_on text[] not null,                        -- 旧系统在哪些平台上做这件事。在这些平台上，没写明旧系统已经停了，开关打不开。旧系统没做过的新动作也写上平台名：写空的，旧系统还在管的店也打得开。换过去满 14 天，旧系统确定不用了，命令行把这一列全清空，以后登记的店就不用再写
  put_by text not null check (put_by ~ '^[a-z_]+$'),                       -- 归哪一块往待交清单里放，一种动作只归一块。别的块要做同样的事，从那一块的 public.py 递进去。数据库分不出是谁放的，由接线检查拿它和代码里真放的那一块比
  about_kind text not null default 'listing' check (about_kind ~ '^[a-z_]+$'),         -- 对着哪一类东西做。缺省是在卖的商品；回消息写 message，改广告计划写 ad_plan
  stopped boolean not null default false,        -- 用它的那一块拆了。账本里交过，所以只停用、不删。停用的不能再放进待交清单，也就占不了位、发不出去；还有在等的、在路上的，停用不了，先清完
  unique (action, destroys), unique (action, about_kind, stopped)
);
-- 平台名写错一个字，那个平台上就没人问旧系统停了没有，所以对着登记表查
create function submit.platforms_known() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from unnest(new.old_on) x where not exists (select from shops.pub_platforms p where p.code = x)) then
    raise exception '有没登记的平台：%', new.old_on using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger platforms_known before insert or update of old_on on submit.actions for each row execute function submit.platforms_known();
-- 现在九种。第 7 步再加一种“恢复在卖”，归 upkeep 放，旧系统没做过，old_on 照样写 walmart
insert into submit.actions (action, label, destroys, old_on, put_by) values
  ('price','改价',false,'{walmart}','upkeep'), ('stock','改库存',false,'{walmart}','upkeep'), ('price_stock','价和库存一起改',false,'{walmart}','upkeep'), ('edit','改资料',false,'{walmart}','upkeep'),
  ('list','上架',false,'{walmart}','publish'), ('match','跟卖',false,'{walmart}','publish'), ('resku','换 SKU',false,'{walmart}','publish'), ('retire','停用',true,'{walmart}','upkeep'), ('delete','删除',true,'{walmart}','upkeep');

-- 谁提议停用、删除，一个来源一行。提的只进待删清单 submit.removals；真往待交清单里放的，只有上面写的 upkeep
create table submit.removal_sources (code text primary key check (code ~ '^[a-z_]+$'), label text not null, owner text not null);
insert into submit.removal_sources (code, label, owner) values
  ('out_of_stock','断货','upkeep'), ('gone','亚马逊上没有了','upkeep'), ('wrong_item','货不对板','upkeep'), ('used','只剩二手','upkeep'), ('channel','发货方式不对','upkeep'),
  ('walmart_off','平台下架','upkeep'), ('review','审核没过','review'), ('blocklist','黑名单','review'), ('sku_locked','SKU 锁死','publish'), ('returns','退货多','money'),
  ('season','过季','publish'), ('low_traffic','没人看','publish'), ('person','人点的','library');

grant select on submit.actions, submit.removal_sources to eqe_g_team, eqe_g_all;

-- ===== 二、总闸 =====
-- 总闸。恢复过备份就把代次加一，所有店自动变成“没放行”，核对完一家放一家
create table submit.gate (only_row boolean primary key default true check (only_row),
  is_open boolean not null default false, epoch integer not null default 1, reason text);
insert into submit.gate default values;
grant select on submit.gate to eqe_g_team, eqe_g_all;        -- 程序自己开不了闸
-- 恢复备份以后：1 命令行认这份库，发现换过地方，就在同一个事务里关闸、代次加一（core.confirm_site 返回 moved）；没认过的库，谁都领不到名额（shops.take_call），这里也不让往外发；2 去每家店查备份以后交过什么，库里没有的按旧代次补一批“准备提交”，再改成“不明”（只有这时候允许），
-- 之后照平常查编号、收口；3 核对完一家，用命令把这家的 cleared_epoch 改成现在的代次；全部核对完，把这一列的缺省也改成现在的代次，以后新登记的店才不用再敲

-- ===== 三、开关：一家店的一个动作一行，默认关 =====
-- 网页只管开没开、每天上限。交接的那两格和放行到第几代，只有命令行能写：网页能写的话，点错一下，旧系统还在管的店就会被两个系统一起提交
create table submit.switches (
  team_id bigint not null, shop_id bigint not null,
  action text not null references submit.actions,
  is_on boolean not null default false,
  cleared_epoch integer not null default 1,      -- 放行到第几代。没恢复过备份的，新开的就是第 1 代，不用谁来放行
  daily_cap integer check (daily_cap > 0), handed_over_at timestamptz, handed_over_by text,
  primary key (shop_id, action), foreign key (team_id, shop_id) references shops.shops (team_id, id),
  no_cap boolean generated always as (case when is_on and daily_cap is null then false end) stored,
  constraint needs_cap foreign key (action, no_cap) references submit.actions (action, destroys)      -- 开着又没填每天上限的，只能是登记成“不毁东西”的动作
);
call core.team_table('submit.switches', 'insert (team_id, shop_id, action, is_on, daily_cap), update (is_on, daily_cap)');
create function submit.switch_handover() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from submit.actions a join shops.pub_shops s on s.platform = any (a.old_on) where a.action = new.action and s.team_id = new.team_id and s.id = new.shop_id) then
    raise exception '没写明旧系统已经停了同一个动作，开不了' using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger switch_handover before insert or update on submit.switches for each row when (new.is_on and new.handed_over_at is null) execute function submit.switch_handover();

-- ===== 四、账本 =====
create table submit.submissions (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null,
  month date not null default date_trunc('month', now() at time zone 'utc')::date,
  action text not null references submit.actions,
  channel text not null check (channel in ('feed','direct')), endpoint text not null,
  epoch integer not null, item_count integer not null check (item_count > 0),
  content_hash bytea not null,                               -- 接口 + 目标 + 内容的指纹
  body_path text not null, good_until timestamptz,           -- 过了这个点不许再发（旧价格）
  state text not null default 'prepared' check (state in
    ('prepared','sending','unknown','sent','closed','refused','unconfirmed','not_sent','cancelled')),
  fact text,                                                 -- 这次变化凭什么。写完由触发器抄进流水并清空，下次必须重写
  posts smallint not null default 0 check (posts between 0 and 2),    -- 可能到过平台几次，最多 2
  token_hash bytea,                                          -- 当场那个线程的口令，开始发时写，以后不许改
  post_started_at timestamptz, probe1_at timestamptz, probe2_at timestamptz,     -- 时间都由数据库盖，程序填什么都不算
  http_status integer, feed_id text check (feed_id <> ''), deadline_at timestamptz, not_before timestamptz not null default now(),
  created_at timestamptz not null default now(), closed_at timestamptz,
  seen_by text, seen_at timestamptz,                         -- 整批被拒、确认不了的，有人点了“看过了”，待办才消失。状态再变就清空，要重新看
  unique (team_id, id, month), foreign key (team_id, shop_id) references shops.shops (team_id, id),
  check ((seen_by is null) = (seen_at is null)),
  check (state not in ('prepared','not_sent','cancelled') or posts = 0),    -- 可能到过平台的，永远不能说成“没发”
  check (state <> 'sent' or feed_id is not null),
  check (state not in ('sending','unknown','sent') or deadline_at is not null),    -- 没写期限的永远收不了口，商品一直占着，没人看得出来
  check (state <> 'closed' or channel = 'direct' or feed_id is not null),   -- 没拿到编号，只能等到期算“确认不了”
  check (state <> 'refused' or (posts = 1 and http_status is not null and http_status between 400 and 499 and http_status not in (401,403,408,429))),
  check ((state in ('closed','refused','unconfirmed','not_sent','cancelled')) = (closed_at is not null))
);
create unique index submissions_same on submit.submissions (shop_id, endpoint, content_hash) where state in ('prepared','sending','unknown','sent');
create unique index submissions_one_sending on submit.submissions (shop_id, endpoint) where state = 'sending';
create unique index submissions_feed on submit.submissions (shop_id, feed_id) where feed_id is not null;
create index submissions_due on submit.submissions (not_before) where state in ('prepared','sending','unknown','sent');
create index submissions_list on submit.submissions (team_id, id desc);
create index submissions_unseen on submit.submissions (team_id, id desc) where state in ('refused','unconfirmed') and seen_at is null;      -- 待办“交给沃尔玛没下文”。另一半是过了 deadline_at 还没收口的，靠 submissions_due 找
call core.team_table('submit.submissions', 'update (seen_by, seen_at)');         -- 网页只能看，和点“看过了”
grant insert, update (state, fact, posts, token_hash, probe1_at, probe2_at, http_status, feed_id, deadline_at, not_before, closed_at) on submit.submissions to eqe_g_worker;

create table submit.submission_items (
  month date not null, submission_id bigint not null, seq integer not null, team_id bigint not null,
  shop_id bigint not null, about text collate "C" not null check (about ~ '^[a-z_]+:.+$'),              -- 店和这一批的店一样，由 items_guard 查；对着什么，写法见文件开头
  listing_id bigint, sku text, base jsonb, want jsonb not null, offer_seen_at timestamptz,
  set_by text, run_id bigint,                                -- 谁让交的、哪张单。待交清单落定就删，不记在这里以后查不到
  receipt text check (receipt in ('accepted','refused','absent','overdue','unreadable','unrecognized','unconfirmed','not_sent','cancelled')),
  receipt_note text, receipt_at timestamptz,                 -- 平台说的。“还在审核”不是拒绝，先空着，等有结论或到期
  error_code text, raw_status text,                          -- 主要的那个错误码；平台给的状态原文。逐条报错在 submission_errors
  effect text check (effect in ('effective','not_effective','not_judged')), effect_at timestamptz,   -- 店里实际
  primary key (month, submission_id, seq), foreign key (team_id, submission_id, month) references submit.submissions (team_id, id, month),
  foreign key (team_id, shop_id, listing_id) references listings.listings (team_id, shop_id, id),
  check (coalesce(about = 'listing:' || listing_id::text, about not like 'listing:%')),                 -- 填了在卖编号，就是 about 里那一个；about 写着在卖的，编号不许空
  check (listing_id is null or sku is not null)
) partition by range (month);
create index submission_items_history on submit.submission_items (team_id, about, month desc);          -- 一个东西交过几次
create index submission_items_run on submit.submission_items (run_id) where run_id is not null;         -- 一张单交了几个、店里变了几个。记录页和进度卡反复问
create trigger receipt_once before update on submit.submission_items for each row
  when (old.receipt in ('accepted','refused') and new.receipt is distinct from old.receipt) execute function core.deny('平台明确说过的回执不许改');
call core.team_table('submit.submission_items', '');
grant insert, update (receipt, receipt_note, receipt_at, error_code, raw_status, effect, effect_at) on submit.submission_items to eqe_g_worker;
-- 平台的报错，一条一行。上架被拒要看全部字段才知道怎么改；整批退回的没有 seq
create table submit.submission_errors (
  month date not null, id bigint generated always as identity, submission_id bigint not null, seq integer, team_id bigint not null,
  kind text, code text, field text, note text,
  primary key (month, id), foreign key (team_id, submission_id, month) references submit.submissions (team_id, id, month)
) partition by range (month);
create index submission_errors_of on submit.submission_errors (submission_id, seq);
call core.team_table('submit.submission_errors', '');
grant insert on submit.submission_errors to eqe_g_worker;
create function submit.items_guard() returns trigger language plpgsql as $$
declare touched bigint[];
begin
  select array_agg(distinct submission_id) into touched from rows_in;
  perform 1 from submit.submissions s where s.id = any (touched) order by s.id for share;   -- 正在加的时候，发送要等
  if exists (select from submit.submissions s where s.id = any (touched) and s.state <> 'prepared') then
    raise exception '已经开始发的一批，不能再往里加' using errcode = 'check_violation'; end if;
  if exists (select from (select distinct submission_id, shop_id from rows_in) n join submit.submissions s on s.id = n.submission_id where s.shop_id <> n.shop_id) then
    raise exception '写的店和这一批的店不一样' using errcode = 'check_violation'; end if;
  return null;
end $$;
create trigger items_guard after insert on submit.submission_items referencing new table as rows_in for each statement execute function submit.items_guard();

create table submit.submission_events (
  id bigint generated always as identity primary key, team_id bigint not null, submission_id bigint not null,
  from_state text, to_state text not null, fact text not null, posts smallint not null, at timestamptz not null default clock_timestamp()
);
create index submission_events_of on submit.submission_events (submission_id, id);
call core.team_table('submit.submission_events', '');               -- 只有触发器能写，程序改不了流水

-- 待交清单：一个东西一种动作，最多一条等着、一条在路上。落定就删行
create table submit.pending_changes (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null,
  about text collate "C" not null check (about ~ '^[a-z_]+:.+$'), listing_id bigint,         -- 对着什么，写法见文件开头
  about_kind text generated always as (split_part(about, ':', 1)) stored, stopped boolean generated always as (false) stored,
  action text not null, base jsonb, want jsonb not null, set_by text not null, run_id bigint, priority smallint not null default 0,
  submission_id bigint, created_at timestamptz not null default now(),
  foreign key (action, about_kind, stopped) references submit.actions (action, about_kind, stopped),           -- 没登记的、停用了的动作放不进来，对着的不是登记的那一类也放不进来
  foreign key (team_id, shop_id) references shops.shops (team_id, id),
  foreign key (team_id, shop_id, listing_id) references listings.listings (team_id, shop_id, id),        -- 团队、店、商品三样对得上才放得进来，不然会用甲店的开关去改乙店的商品
  check (coalesce(about = 'listing:' || listing_id::text, about not like 'listing:%'))
) with (fillfactor = 80, autovacuum_vacuum_scale_factor = 0.02);
-- 不带店：冒号后面是那一类自己的编号，全库不重复。带上店的话，同一条消息写成两家店，就会交两遍
create unique index pending_waiting on submit.pending_changes (about, action) where submission_id is null;
create unique index pending_on_way on submit.pending_changes (about, action) where submission_id is not null;
create index pending_pick on submit.pending_changes (shop_id, action, priority desc, id) where submission_id is null;
create index pending_batch on submit.pending_changes (submission_id) where submission_id is not null;
-- 这一张整张给网页，是例外：一行就是人要交的一件事，落定就删
call core.team_table('submit.pending_changes', 'insert, update, delete');
-- 下面拦的是网页。建表账号不拦：补记旧系统交出去还没结论的（erp move pending）、搬旧数据都用它
create trigger pending_locked before update or delete on submit.pending_changes for each row
  when (old.submission_id is not null and pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function core.deny('已经在路上的，只有后台能放');
create trigger pending_claim before insert or update of submission_id on submit.pending_changes for each row
  when (new.submission_id is not null and pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function core.deny('只有后台能把商品放上路');

-- 待删清单：一个商品一次“该删”或“该停用”。待交清单落定就删行，说不清当初为什么删；这里一直留着
create table submit.removals (
  id bigint generated always as identity primary key, team_id bigint not null, shop_id bigint not null, listing_id bigint not null,
  action text not null, destroys boolean generated always as (true) stored, foreign key (action, destroys) references submit.actions (action, destroys),      -- 只收登记成“毁东西”的动作
  sources text[] not null check (cardinality(sources) > 0),
  reason text not null check (reason <> ''), detail jsonb,             -- 给人看的一句；全部依据（断货看了哪 15 天、沃尔玛的原话）
  state text not null default 'planned' check (state in ('planned','ready','sent','gone','no_effect','dropped','look')),
  state_why text, week date, wait_until timestamptz,                  -- 排在哪一周；SKU 锁死的，停用成功以后还要等 24 小时，这段时间一直留在 sent，到点才了结
  submission_id bigint, month date,
  made_by text not null, made_at timestamptz not null default now(), sent_at timestamptz, settled_at timestamptz,
  foreign key (team_id, shop_id, listing_id) references listings.listings (team_id, shop_id, id),
  foreign key (team_id, submission_id, month) references submit.submissions (team_id, id, month),
  check (state <> 'sent' or num_nulls(submission_id, month, sent_at) = 0),
  check (state not in ('no_effect','dropped','look') or state_why is not null),
  check ((state in ('gone','no_effect','dropped')) = (settled_at is not null))
);
-- 一个商品同时只有一条没了结的，几个来源合成一条。“要人看”也占着位子：人没说话，自动的不会再删它一遍
create unique index removals_one_open on submit.removals (listing_id) where state in ('planned','ready','sent','look');
create index removals_list on submit.removals (team_id, state, made_at desc, id desc);
create index removals_of on submit.removals (listing_id, id desc);
-- 网页只写提议和人的决定。交上去的编号、几点发的、等到几点，只有后台能写
call core.team_table('submit.removals', 'insert (team_id, shop_id, listing_id, action, sources, reason, detail, state, state_why, week, made_by), update (action, sources, reason, detail, state, state_why, week, settled_at)');
grant insert, update on submit.removals to eqe_g_worker;
create function submit.sources_known() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from unnest(new.sources) x where not exists (select from submit.removal_sources r where r.code = x)) then
    raise exception '有没登记的来源：%', new.sources using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger sources_known before insert or update of sources on submit.removals for each row execute function submit.sources_known();
create trigger removal_ended before update on submit.removals for each row
  when (old.state in ('gone','no_effect','dropped')) execute function core.deny('已经了结的不能改，要删就另起一条');
create trigger removal_sent before update on submit.removals for each row
  when ((new.state in ('sent','gone','no_effect') or old.state = 'sent') and new.state <> old.state and pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function core.deny('发出去的和它的结果，只有后台能写');
create trigger removal_born before insert on submit.removals for each row
  when (new.state not in ('planned','ready','look') and pg_has_role(current_user, 'eqe_g_team', 'member') and not pg_has_role(current_user, 'eqe_g_worker', 'member')) execute function core.deny('新的一条只能从“计划”“等提交”或“要人看”开始');
create trigger removal_who before update of team_id, shop_id, listing_id on submit.removals for each row
  when ((old.team_id, old.shop_id, old.listing_id) is distinct from (new.team_id, new.shop_id, new.listing_id)) execute function core.deny('说的是哪个商品，记下来以后不能改');

-- 每店每天发出去多少个删除、停用。只有触发器能写。按发出去那天算（标准时间），不按装批那天
create table submit.destroy_days (
  team_id bigint not null, shop_id bigint not null, day date not null, action text not null references submit.actions, used integer not null default 0 check (used >= 0),
  primary key (shop_id, day, action), foreign key (team_id, shop_id) references shops.shops (team_id, id));
call core.team_table('submit.destroy_days', '');

-- 用建表账号的身份跑（流水和删除计数程序自己写不了），所以每一句都写明团队
create function submit.submissions_guard() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
declare g submit.gate%rowtype; s submit.switches%rowtype; n integer; done integer; t timestamptz := clock_timestamp(); destroys boolean;
begin
  select a.destroys into destroys from submit.actions a where a.action = new.action;
  if not found then raise exception '没登记的动作：%', new.action using errcode = 'check_violation'; end if;
  if tg_op = 'INSERT' then
    if new.state <> 'prepared' or new.posts <> 0 or num_nonnulls(new.token_hash, new.post_started_at, new.probe1_at, new.probe2_at, new.feed_id, new.closed_at) > 0 then
      raise exception '新的一批只能从“准备提交”开始' using errcode = 'check_violation'; end if;
    if new.fact is null then raise exception '每次变化都要写明凭什么' using errcode = 'check_violation'; end if;
    return new;                                              -- 流水在插成功以后才写，见 submissions_born
  end if;
  if old.feed_id is not null and new.feed_id is distinct from old.feed_id then raise exception '平台给的编号不能改' using errcode = 'check_violation'; end if;
  if new.state <> 'sending' and old.deadline_at is not null and (new.deadline_at is null or new.deadline_at < old.deadline_at) then
    raise exception '期限只能往后推' using errcode = 'check_violation'; end if;

  if new.state = old.state then
    if new.posts <> old.posts then raise exception '状态没变，不许改发送次数' using errcode = 'check_violation'; end if;
    if new.token_hash is distinct from old.token_hash then raise exception '口令只在开始发时写' using errcode = 'check_violation'; end if;
    new.post_started_at := old.post_started_at;
    if new.probe1_at is distinct from old.probe1_at or new.probe2_at is distinct from old.probe2_at then
      if new.state <> 'unknown' then raise exception '没发过，谈不上查' using errcode = 'check_violation'; end if;
      if new.probe1_at is distinct from old.probe1_at then new.probe1_at := clock_timestamp(); end if;
      if new.probe2_at is distinct from old.probe2_at then new.probe2_at := clock_timestamp(); end if;
    end if;
    new.fact := null;
    return new;
  end if;

  if new.fact is null or new.fact is not distinct from old.fact then raise exception '每次变化都要写明凭什么' using errcode = 'check_violation'; end if;
  if (old.state, new.state) not in (('prepared','sending'),('prepared','unknown'),('prepared','not_sent'),('prepared','cancelled'),
      ('sending','prepared'),('sending','sent'),('sending','closed'),('sending','refused'),('sending','unknown'),
      ('unknown','sent'),('unknown','closed'),('unknown','sending'),('unknown','unconfirmed'),('sent','closed')) then
    raise exception '不许从 % 变成 %', old.state, new.state using errcode = 'check_violation'; end if;

  new.seen_by := null;  new.seen_at := null;
  if new.state = 'sending' and not core.site_ok() then raise exception '这份库没认过，不许往外发' using errcode = 'check_violation'; end if;
  if new.state = 'sending' or old.state = 'prepared' and new.state = 'unknown' then
    select * into g from submit.gate for share;       -- 关闸会等正在过闸的这一小步
    select * into s from submit.switches where team_id = new.team_id and shop_id = new.shop_id and action = new.action for share;
  end if;
  if new.state = 'sending' then
    if new.posts <> old.posts + 1 then raise exception '发送次数要加一' using errcode = 'check_violation'; end if;
    if g.is_open is not true or g.epoch <> new.epoch then raise exception '总闸关着，或这一批是恢复备份之前装的' using errcode = 'check_violation'; end if;
    if s.is_on is not true or s.cleared_epoch is distinct from g.epoch then raise exception '这家店的这个动作没有放行' using errcode = 'check_violation'; end if;
    if new.good_until < t then raise exception '这一批的数已经过期，要重新算' using errcode = 'check_violation'; end if;
    if new.token_hash is null then raise exception '开始发要写口令' using errcode = 'check_violation'; end if;
    if old.state = 'unknown' then                            -- 补交：只许当场那个线程，只许一次，先隔 30 秒查过两遍都没有
      if new.token_hash is distinct from old.token_hash
         or old.token_hash is distinct from sha256(convert_to(coalesce(current_setting('app.send_token', true), ''), 'utf8'))
         or old.probe1_at is null or old.probe2_at is null
         or old.probe2_at < old.probe1_at + interval '30 seconds' or old.probe2_at < t - interval '1 minute' then
        raise exception '不许补交：不是当场，或还没隔 30 秒查过两遍' using errcode = 'check_violation'; end if;
    end if;
    new.post_started_at := t;  new.probe1_at := null;  new.probe2_at := null;
  elsif old.state = 'prepared' and new.state = 'unknown' then  -- 恢复备份以后的补记：库里还是“准备提交”，其实发出去过
    if new.posts <> 1 or new.epoch >= g.epoch or s.cleared_epoch is not distinct from g.epoch then
      raise exception '只有恢复备份以后、这家店还没放行时，才能补记“可能发过”' using errcode = 'check_violation'; end if;
    new.token_hash := null;  new.post_started_at := null;  new.probe1_at := null;  new.probe2_at := null;
  else
    new.token_hash := old.token_hash;  new.post_started_at := old.post_started_at;  new.probe1_at := old.probe1_at;  new.probe2_at := old.probe2_at;
    if new.state = 'prepared' then                           -- 确定没连上，才能退回。补交时没连上不行：第一次那份可能已经到了
      if old.posts <> 1 or new.posts <> 0 then raise exception '之前可能到过平台，只能算不明' using errcode = 'check_violation'; end if;
      if old.token_hash is distinct from sha256(convert_to(coalesce(current_setting('app.send_token', true), ''), 'utf8')) then
        raise exception '只有当场发的那个线程能说没连上，别的只能算不明' using errcode = 'check_violation'; end if;
      if destroys then update submit.destroy_days set used = used - new.item_count
         where team_id = new.team_id and shop_id = new.shop_id and action = new.action and day = (old.post_started_at at time zone 'utc')::date; end if;
    elsif new.posts <> old.posts then raise exception '发送次数只在开始发时加一' using errcode = 'check_violation'; end if;
    if new.state = 'unconfirmed' and (old.deadline_at is null or t < old.deadline_at) then
      raise exception '还没到期限，不能算“确认不了”' using errcode = 'check_violation'; end if;
  end if;

  if old.state = 'prepared' and new.state in ('sending','unknown') then      -- 第一次离开“准备提交”：清单要齐，每个都占住了
    select count(*), count(receipt) into n, done from submit.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id;
    if n <> new.item_count then raise exception '清单有 % 个，总数写的是 %，对不上不许发', n, new.item_count using errcode = 'check_violation'; end if;
    if done > 0 then raise exception '已经写过结论（正在撤），不能再发' using errcode = 'check_violation'; end if;
    -- 清单里有、又被这一批占住的，一共几个东西。同一个东西写两遍只算一个，个数就对不上。两边各取一次再比，不写成连表：连表时数据库会挑成一个一个去找，1 万个慢五倍（实测 44 毫秒，这样写 8 毫秒）
    select count(*) into n from (
      select i.about from submit.submission_items i where i.team_id = new.team_id and i.month = new.month and i.submission_id = new.id
      intersect
      select p.about from submit.pending_changes p where p.team_id = new.team_id and p.submission_id = new.id and p.shop_id = new.shop_id and p.action = new.action) held;
    if n <> new.item_count then raise exception '有的没在待交清单里占住，或者写了两遍：% / %', n, new.item_count using errcode = 'check_violation'; end if;
    if destroys then                                         -- 发的这一刻算进今天的上限。补记的也算，只是不拦
      insert into submit.destroy_days as d (team_id, shop_id, day, action, used) values (new.team_id, new.shop_id, (t at time zone 'utc')::date, new.action, new.item_count)
        on conflict (shop_id, day, action) do update set used = d.used + excluded.used returning used into n;
      if new.state = 'sending' and (s.daily_cap is null or n > s.daily_cap) then raise exception '超过这家店今天的删除上限' using errcode = 'check_violation'; end if;
    end if;
  end if;

  if new.closed_at is not null then                          -- 收口：每个商品都有结论，结论和发没发过对得上，占着的都放掉
    -- 平台的回执分段写，写完再另开一个事务收口：几个线程各写一半时，最后一个收口的才看得全。
    -- 撤销和过期不一样，要在一个事务里做完：先 select … where state = 'prepared' for update 锁住这一批，锁不到就不撤
    select count(*), count(*) filter (where receipt is not null and (receipt in ('not_sent','cancelled')) = (new.posts = 0)) into n, done
      from submit.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id;
    if new.posts > 0 and n <> new.item_count then raise exception '清单有 % 个，总数写的是 %', n, new.item_count using errcode = 'check_violation'; end if;
    if done <> n then raise exception '还有商品没有结论，或结论和发没发过对不上：% / %', done, n using errcode = 'check_violation'; end if;
    if new.state = 'closed' and new.channel = 'direct' and exists (select from submit.submission_items where team_id = new.team_id and month = new.month and submission_id = new.id and receipt not in ('accepted','refused')) then
      raise exception '当场回结果的，要有明确的接受或拒绝才能收口' using errcode = 'check_violation'; end if;
    if exists (select from submit.pending_changes where team_id = new.team_id and submission_id = new.id) then raise exception '还占着商品没放' using errcode = 'check_violation'; end if;
  end if;
  insert into submit.submission_events (team_id, submission_id, from_state, to_state, fact, posts) values (new.team_id, new.id, old.state, new.state, new.fact, new.posts);
  new.fact := null;
  return new;
end $$;
create trigger submissions_guard before insert or update on submit.submissions for each row execute function submit.submissions_guard();
create function submit.submissions_born() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
begin
  insert into submit.submission_events (team_id, submission_id, to_state, fact, posts) values (new.team_id, new.id, new.state, new.fact, new.posts);
  return null;
end $$;
create trigger submissions_born after insert on submit.submissions for each row execute function submit.submissions_born();
call core.timed_table('submit.submission_items', 'month', 24, 3);
call core.timed_table('submit.submission_errors', 'month', 24, 3);
