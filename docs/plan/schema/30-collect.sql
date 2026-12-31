-- 模块 collect：采集。排队、发活、收结果、调快慢。它不懂什么是商品：活是一串文字编号，交上来的东西原样存进收件箱，由写入者去翻译。
-- 别的模块能用它的：
--   外键能指着 collect.batches (team_id, id)、collect.kinds (kind)、collect.purposes (purpose)、collect.reasons (code)
--   查列表时连 collect.pub_batches、collect.pub_batch_log；要看用途和原因，查 collect.pub_purposes、collect.pub_reasons
--   要采东西，从 catalog 的 public.py 进：它先看刚采过的能不能直接用，剩下的才交给这里装包
--   想让它多采一种、为另一个目的采、多分一种没采到的原因：各加一行登记，不改表
-- 采集接口的账号（eqe_g_collect）只能碰这个文件里的表，而且只有下面逐列写明的那几样。

create schema collect;
grant usage on schema collect to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply;

-- ===== 一、登记表 =====
-- 能采的东西，一种一行。采集进程按它找打开页面的办法，写入者按它找翻译的办法
create table collect.kinds (
  kind text primary key check (kind ~ '^[a-z_]+$'), label text not null,
  gives text[] not null                          -- 打开一次最多看得到哪几样。下面“必须有的”只能从这里挑，写错一个字当场拒绝，不会悄悄变成“从来不缺”
);
insert into collect.kinds values
  ('product', '商品页', '{title,brand,manufacturer,category,bullets,description,images,specs,weight,price,ship,stock_state,stock,days,channel,condition,seller,rating,reviews,rank,shot}'),
  ('keyword', '按关键词搜', '{codes}'), ('seller', '一个卖家的全部商品', '{codes}');

-- 为什么采，一种一行。采集只报两样事实：看到了什么、哪几样没看到。够不够用由这里判。数字都是建议值，改一行就行
create table collect.purposes (
  purpose text primary key check (purpose ~ '^[a-z_]+$'), label text not null,
  owner text not null,                           -- 哪个模块要的。采完了喊一声，它自己来取
  kind text not null references collect.kinds,
  lane smallint not null check (lane in (0,1,2)),           -- 0 审单，1 人点的，2 每天例行。审单单独一条道，永远先发
  needs text[] not null,                         -- 必须有的几样，缺一样就算“缺资料”。没货的商品谈不上缺价格，采集进程不会报缺
  max_age interval not null,                     -- 多新算新：这么久以内采过、必须有的都有，就直接用，不再采
  max_requests smallint not null check (max_requests between 1 and 200),        -- 一个最多发几个请求，换会话、重开都算在里面
  pack smallint not null check (pack between 1 and 100),                       -- 一包装几个
  log_all boolean not null,                      -- 采到了的也逐个记下来吗。每天例行的量太大，只记没采到的
  unique (purpose, kind)
);
create function collect.needs_known() returns trigger language plpgsql as $$
begin
  if not new.needs <@ (select k.gives from collect.kinds k where k.kind = new.kind) then
    raise exception '“必须有的”里有这一种采不到的：%', new.needs using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger needs_known before insert or update on collect.purposes for each row execute function collect.needs_known();
insert into collect.purposes (purpose, label, owner, kind, lane, needs, max_age, max_requests, pack, log_all) values
  ('order_check', '审单', 'orders', 'product', 0, '{title,stock_state,price,ship,channel,days,condition}', '24 hours', 6, 10, true),
  ('upload', '上传名单', 'library', 'product', 1, '{title,brand,images,stock_state,price,ship,channel}', '12 hours', 4, 50, true),
  ('recollect', '重采', 'library', 'product', 1, '{title,brand,images,stock_state,price,ship,channel}', '0', 4, 50, true),
  ('keyword', '按关键词找', 'library', 'keyword', 1, '{codes}', '0', 40, 1, true),
  ('seller', '按卖家找', 'library', 'seller', 1, '{codes}', '0', 120, 1, true),
  ('audit', '商品审核', 'review', 'product', 1, '{title,brand,category,bullets,images,seller}', '30 days', 4, 50, true),
  ('publish', '上架', 'publish', 'product', 1, '{title,brand,category,bullets,images,weight,stock_state,price,ship,channel,days,condition}', '12 hours', 4, 50, true),
  ('selection', '选品', 'publish', 'product', 2, '{brand,price,channel,stock_state,rating,reviews}', '7 days', 4, 50, true),
  ('daily', '每天改价改库存', 'upkeep', 'product', 2, '{stock_state,price,ship,channel,days,condition}', '12 hours', 4, 100, false),
  -- 换过去以前，旧采集器每天那份进来时用。只写商品和历史，不算哪一批的结果，也不重试，没有“必须有的”。怎么进来见 apply.sql 的 old_pack
  ('old_daily', '旧采集器每天那份', 'catalog', 'product', 2, '{}', '3 days', 1, 100, false);

-- 没采到的原因，一种一行。多一种原因就加一行，重试的程序一个字不改。等多久、几次都是建议值，试跑时量了再改
create table collect.reasons (
  code text primary key check (code ~ '^[a-z_]+$'), label text not null,
  settled boolean not null,                      -- 再采也没用，一次就定
  wait_minutes integer not null check (wait_minutes >= 0),                     -- 几分钟后再来，等到整分钟。0 是马上
  max_tries smallint not null check (max_tries between 1 and 20),              -- 最多几次。lost 那一行是另一个意思：整包发几次都没有回音，就开始拆，见 collect.claim
  -- 要不要减速。pages 是被拦了：减每秒几页，过半就全停。half 是页面缺东西：减半试一次，没变好就回到原来的快慢，叫人来看，不全停。
  -- opens 减每秒几条新连接，flight 减同时几个。空是什么都不动。这几种分开数，页面改版不会让审单一起停
  slows text check (slows in ('pages','half','opens','flight')),
  check (not settled or (max_tries = 1 and slows is null))
);
insert into collect.reasons values
  ('blocked', '亚马逊在挡', false, 10, 9, 'pages'), ('captcha', '出了验证码', false, 10, 9, 'pages'), ('challenge', '要先过一道检查页', false, 10, 9, 'pages'),
  ('thin_page', '页面残缺', false, 5, 9, 'half'),
  ('proxy_refused', '代理不让新建连接', false, 1, 9, 'opens'), ('proxy_denied', '代理不认口令', false, 30, 9, 'opens'), ('no_session', '会话没建起来', false, 5, 9, 'opens'),
  ('timeout', '超时', false, 5, 9, 'flight'), ('network', '连不上', false, 5, 9, 'flight'),
  ('zip_failed', '切不了邮编', false, 5, 9, null), ('zip_mismatch', '页面上不是要的邮编', false, 5, 9, null), ('wrong_currency', '价格不是这个站点的币种', false, 5, 9, null),
  ('parse_error', '读不出来', false, 5, 9, null), ('too_old', '采到的时间太早，不算', false, 30, 3, null), ('lost', '领走以后没有回音', false, 0, 2, null), ('unknown', '说不清', false, 5, 9, null),
  ('variant', '打开的是别的规格', true, 0, 1, null), ('cuts', '一写就把数据库连接弄断', true, 0, 1, null);
grant select on collect.kinds, collect.purposes, collect.reasons to eqe_g_team, eqe_g_all, eqe_g_collect, eqe_g_apply;

-- ===== 二、批次和包 =====
-- 一批采集，归一个团队
create table collect.batches (
  id bigint generated always as identity primary key,
  team_id bigint not null references core.teams, shop_id bigint,
  month date not null default date_trunc('month', now() at time zone 'utc')::date,     -- 逐个的结果存在哪个月，跟着批次走，不跟着采到的时间走
  no text check (no <> ''),                      -- 给人看的批次号，带年份：C20270103-01。不带年份，第二年会重
  kind text not null references collect.kinds, purpose text not null,
  lane smallint not null check (lane in (0,1,2)),
  state text not null default 'filling' check (state in ('filling','running','stopped','cancelled','done')),
  n_total integer not null default 0,            -- 要采几个。下面五个加起来等于它，才算做完
  n_reused integer not null default 0,           -- 刚采过，直接用的
  n_ok integer not null default 0, n_partial integer not null default 0, n_gone integer not null default 0, n_failed integer not null default 0,
  site text not null check (site <> ''),    -- 去哪个站点采。采集不认识站点，只原样带着，认不认由 catalog.sites 说了算
  scope text check (scope <> ''),                -- 在哪儿看的，亚马逊就是邮编。空是这一批里不止一个，看每一包
  options jsonb not null default '{}' check (jsonb_typeof(options) = 'object'),          -- 只和某一种用途有关的开关：要截图 shot，补同款 variants，搜到以后再采详情 detail
  source_file text, list_rows integer,           -- 名单存在哪个文件，一共几行（认不出的也算）。空是不知道有几行，比如按关键词搜，或者几个编号当场排完的
  filled_rows integer not null default 0, bad_rows integer not null default 0,         -- 十万行的名单分块排，断了、停了再接着采，都从 filled_rows 往下排
  bad_sample text[] not null default '{}' check (cardinality(bad_sample) <= 100),        -- 认不出的前 100 个，页面要说得出是哪几个
  filled_at timestamptz,                         -- 名单几点排完的。空是还没排完，数凑齐了也不算做完
  bumped_at timestamptz,                         -- 几点点的“优先采”。同一个团队、同一档里，点过的排前面，点完以后才排进来的也算
  hidden_at timestamptz,                         -- 从列表里收起来，不删
  created_by text, created_at timestamptz not null default now(), finished_at timestamptz,
  unique (team_id, id), unique (team_id, id, month), unique (team_id, no),
  foreign key (purpose, kind) references collect.purposes (purpose, kind), foreign key (team_id, shop_id) references shops.shops (team_id, id),
  check (least(n_total, n_reused, n_ok, n_partial, n_gone, n_failed, list_rows, filled_rows, bad_rows) >= 0), check (filled_rows <= list_rows),
  constraint list_not_finished check (filled_at is null or list_rows is null or filled_rows = list_rows),          -- 名单还剩几行没排，不许说排完了，不然剩下的就悄悄丢了
  check (state <> 'done' or filled_at is not null and n_reused + n_ok + n_partial + n_gone + n_failed = n_total)   -- 名单没排完、数对不上，都不许说做完了
) with (fillfactor = 70);
create index batches_list on collect.batches (team_id, id desc);
call core.team_table('collect.batches', 'insert, update (state, n_total, n_reused, filled_at, list_rows, filled_rows, bad_rows, bad_sample, options, source_file, bumped_at, hidden_at, finished_at)', 'eqe_g_collect, eqe_g_apply');
grant select (id, team_id, state) on collect.batches to eqe_g_collect;
grant select, update (state, n_total, n_ok, n_partial, n_gone, n_failed, finished_at) on collect.batches to eqe_g_apply;
create trigger batch_ended before update of state on collect.batches for each row
  when (old.state in ('cancelled','done') and new.state <> old.state) execute function core.deny('这一批已经结束，不能再改状态');

-- 一包里同一个编号不许写两遍：结果只会来一份，个数就永远对不上，这一批做不完
create function collect.no_twins(p_keys text[]) returns boolean language sql immutable set search_path = pg_catalog
  return cardinality(p_keys) = (select count(distinct k) from unnest(p_keys) k);
grant execute on function collect.no_twins(text[]) to eqe_g_team, eqe_g_collect, eqe_g_apply;

-- 发活按包发，不按个发。一包 25 到 100 个，同一个站点、同一个邮编，编号挨着；审单的一包 1 到 10 个；搜索一包一个。
-- 一天一百万个也就一万行，等着再试的合起来装，多不了多少。做完改状态就行。做完的留 30 天给人查，后台每天清
create table collect.packages (
  id bigint generated always as identity primary key,
  team_id bigint not null, batch_id bigint not null,
  lane smallint not null check (lane in (0,1,2)), kind text not null, purpose text not null,       -- 和批次可以不一样：先搜，搜到的再另装几包采详情
  site text not null check (site <> ''), scope text not null check (scope <> ''),
  keys text[] not null check (cardinality(keys) <= 100 and collect.no_twins(keys)),    -- 还没有结果的编号：ASIN，或搜索的编号。写入者收到一个去掉一个，所以到点没回音再发，只发剩下的
  args jsonb not null default '{}',              -- 搜什么词、要不要截图。采集进程照着做，不用来问别的表
  need_after timestamptz not null,               -- 这个时间以后采到的才算数。更早的照样写进商品，只是这一批不算采到，记 too_old 再来
  state text not null default 'ready' check (state in ('ready','leased','silent','held','done','cancelled')),    -- silent：发了几次都没有回音，等写入者拆成两半。held：这一批停着
  ready_at timestamptz not null default now(),   -- 几点以后能领。领走以后是租约到几点
  lease integer not null default 0,              -- 第几次发出去。交结果时带回来，对不上就知道是晚到的。没有回音拆成两半的，新包接着数，不从头来。交还的不算，退回一次
  worker text, leased_at timestamptz,            -- 谁领走的，几点领的。报数时续租，从这一刻算起最多续到 1 小时
  tries smallint not null default 0,             -- 前面已经试过几次
  n_done integer not null default 0,             -- 这一包里已经有结果的几个
  created_at timestamptz not null default now(),
  foreign key (team_id, batch_id) references collect.batches (team_id, id), foreign key (purpose, kind) references collect.purposes (purpose, kind),
  check ((state = 'done') = (cardinality(keys) = 0)), check (state <> 'leased' or num_nulls(worker, leased_at) = 0)
) with (fillfactor = 70, autovacuum_vacuum_scale_factor = 0.05, autovacuum_vacuum_threshold = 500);
create index packages_ready on collect.packages (lane, team_id, ready_at, id) where state = 'ready';      -- 领活
create index packages_late on collect.packages (ready_at) where state = 'leased';                         -- 找到点没回音的
create index packages_silent on collect.packages (id) where state = 'silent';                             -- 等着拆的
create index packages_of on collect.packages (batch_id);
call core.team_table('collect.packages', 'insert', 'eqe_g_collect, eqe_g_apply');
grant select, update (state, ready_at, lease, leased_at, worker) on collect.packages to eqe_g_collect;
grant select, insert, update (state, keys, n_done) on collect.packages to eqe_g_apply;
grant delete on collect.packages to eqe_g_worker;

-- 轮到谁：一个团队在一条道上一行。每次发给“已经发的除以份量”最小的那个团队，一个团队传十万个，不会让别的团队一直等。
-- 存在库里，所以采集接口开几个都行，重启也不忘
create table collect.turns (
  team_id bigint not null references core.teams, lane smallint not null check (lane in (0,1,2)),
  used bigint not null default 0, weight integer not null default 1 check (weight > 0),
  primary key (lane, team_id)
) with (fillfactor = 50);
call core.team_table('collect.turns', '', 'eqe_g_collect');
grant select, update (used) on collect.turns to eqe_g_collect;
-- 一个团队从没活变成有活，提到现在轮到的位置，免得它一次补回以前没用的份。新排进来的、停了又接着采的，都走这里。
-- 本来就有到点能发的活，就不碰那一行，领活的不用等。没有别人在等，提到用得最多的那个团队的位置：要是从 0 记起，以后来的都得等它追上。
-- “有活”只算现在发得出去的那几种：有进程会做，进程开着，走的线路也通。发不出去的，拿它当“一直在等”，后来的就会排到它那个很久以前的位置上，把别的团队都挡住。
-- 线路全都停着的时候，不看线路，只看进程：不然谁都不算在等，那一会儿新排活的反倒被放到最后面
create function collect.step_in(p_team bigint, p_lane smallint, p_before bigint default null) returns void language plpgsql security definer set search_path = pg_catalog as $$
declare at float8; can text[];
begin
  can := array(select distinct k from collect.workers w join collect.lines l on l.line = w.line left join collect.pace s on s.line = w.line, unnest(w.kinds) k
                where w.is_on and l.is_on and s.state is distinct from 'closed');                    -- 和下面 claim 同一个条件
  if can = '{}' then can := array(select distinct k from collect.workers w, unnest(w.kinds) k where w.is_on and w.line is not null); end if;
  if exists (select from collect.turns t where t.team_id = p_team and t.lane = p_lane)
     and exists (select from collect.packages p where p.team_id = p_team and p.lane = p_lane and p.state = 'ready' and p.ready_at <= now() and p.kind = any (can) and (p.id < p_before) is not false) then return; end if;
  select coalesce(min(t.used::float8 / t.weight) filter (where t.team_id <> p_team and core.is_on('collect', t.team_id)
           and exists (select from collect.packages p where p.lane = t.lane and p.team_id = t.team_id and p.state = 'ready' and p.ready_at <= now() and p.kind = any (can))), max(t.used::float8 / t.weight), 0)
    into at from collect.turns t where t.lane = p_lane;
  insert into collect.turns as t (team_id, lane, used) values (p_team, p_lane, ceil(at))
    on conflict (lane, team_id) do update set used = greatest(t.used, ceil(at * t.weight)::bigint);
end $$;
create function collect.turn_in() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
begin
  perform collect.step_in(n.team_id, n.lane, n.first) from (select team_id, lane, min(id) as first from rows_in where state = 'ready' group by team_id, lane order by lane, team_id) n;
  return null;
end $$;
create trigger turn_in after insert on collect.packages referencing new table as rows_in for each statement execute function collect.turn_in();

-- 停一批、接着采、撤掉、插到前面：只改批次那一行，包跟着变。已经发出去的让它采完
create function collect.batch_moves_packages() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
begin
  if new.state = 'stopped' then update collect.packages set state = 'held' where team_id = new.team_id and batch_id = new.id and state = 'ready';
  elsif new.state = 'cancelled' then update collect.packages set state = 'cancelled' where team_id = new.team_id and batch_id = new.id and state in ('ready','silent','held');
  elsif old.state = 'stopped' then
    perform collect.step_in(new.team_id, l.lane) from (select distinct lane from collect.packages where team_id = new.team_id and batch_id = new.id and state = 'held' order by lane) l;
    update collect.packages set state = 'ready' where team_id = new.team_id and batch_id = new.id and state = 'held'; end if;
  if new.bumped_at is distinct from old.bumped_at then       -- 还在等着再试的不动，不然等于没等
    update collect.packages set ready_at = timestamptz 'epoch' where team_id = new.team_id and batch_id = new.id and state in ('ready','held') and ready_at <= now(); end if;
  return null;
end $$;
create trigger batch_moves_packages after update of state, bumped_at on collect.batches for each row
  when ((old.state, old.bumped_at) is distinct from (new.state, new.bumped_at)) execute function collect.batch_moves_packages();

-- ===== 三、谁在采 =====
-- 一条出口线路一行（一家代理）。线路和采集进程是大家共用的，哪个团队的网页都不能写：网页上填的先加密，走 core.put_sealed，再排一个任务，由后台查过是超级用户才写
create table collect.lines (
  line text primary key check (line ~ '^[a-z0-9_-]+$'), label text not null,
  proxy_sealed bytea not null,                   -- 加密的代理地址和口令，和店铺密钥同一个办法
  max_pages_per_s numeric(6,2) not null check (max_pages_per_s > 0),           -- 人定的三个上限，总调度一个都不越过，写进 collect.pace 时数据库会拦
  max_opens_per_s numeric(6,2) not null check (max_opens_per_s > 0),
  max_in_flight integer not null check (max_in_flight > 0),
  is_on boolean not null default true,           -- “暂停采集”就是关掉它
  accepted_at timestamptz,                       -- 几点点的“看过了，照这样跑”。采集接口看见比上次的新，就调一次总闸的 accept()
  open_until timestamptz check (isfinite(open_until)),               -- 放开到几点，到点采集接口自己收回去。空是没放开，照“测试”那一档跑。不收回的写 2099 年，不写无穷大，程序读不出来
  -- 第一次放开时跑稳的快慢。放开那一刻，后台先清空；放开期间每分钟从 collect.pace 的同名那一列抄一次，只往大里抄，见 apply.sql 的 keep_steady。
  -- 不能等收回时再抄：活两小时就采完了，没活以后那一列一路往下掉，半小时后是空。收回时这里还是空，就是没量出来。后两次的起步和上限照它算，数在 18-deploy.md 第六节
  steady_per_s numeric(6,2) check (steady_per_s > 0),
  created_at timestamptz not null default now()
);
grant select (line, label, max_pages_per_s, max_opens_per_s, max_in_flight, is_on, accepted_at, open_until, steady_per_s, created_at) on collect.lines to eqe_g_team, eqe_g_all;
grant insert, update (label, proxy_sealed, max_pages_per_s, max_opens_per_s, max_in_flight, is_on, accepted_at, open_until, steady_per_s) on collect.lines to eqe_g_worker;
grant select on collect.lines to eqe_g_collect;

-- 一个采集进程一行。口令只存哈希，关掉一行，那个进程立刻领不到活
create table collect.workers (
  worker text primary key check (worker ~ '^[a-zA-Z0-9_.-]+$'),
  token_hash bytea not null unique, kinds text[] not null check (cardinality(kinds) > 0),          -- 能做哪几种
  line text references collect.lines,            -- 走哪条线路。空着的，什么都领不到
  is_on boolean not null default true,
  version text, parser_ver integer, last_seen_at timestamptz,        -- 它自己报的
  fast_by interval,                              -- 它的钟比我们快多少，慢的是负数。报数时由接口算，超过 1 分钟页面标红
  tally jsonb not null default '{}',             -- 最近一次报数：各种结果几个、花了多久
  created_by text, created_at timestamptz not null default now()
) with (fillfactor = 50);
grant select (worker, kinds, line, is_on, version, parser_ver, last_seen_at, fast_by, tally, created_by, created_at) on collect.workers to eqe_g_team, eqe_g_all;
grant insert (worker, token_hash, kinds, line, is_on, created_by), update (token_hash, kinds, line, is_on) on collect.workers to eqe_g_worker;
grant select, update (version, parser_ver, last_seen_at, fast_by, tally) on collect.workers to eqe_g_collect;

-- 领一包。p_lanes 是先看哪条道后看哪条道，审单的总是第一个；人点的和例行的谁在前由接口按七比三来排。领不到就是空。
-- 这份库没认过、采集关着，一包都不发；只对一个团队关的，跳过它。没有线路的、线路被人关了的、总闸全停着的，也不发：领走了一页都打不开，只会占着，别的线路又接不过去。放几个去看看（probe）的时候照发。
-- 这几样只管发活，交上来的照收。
-- 收件箱今天的小表不在，一包不发，到点的也不收回来：采了也交不上来，都存在采集机上。还照发的话，同一批会一遍遍重采，最后记成“没有回音”。
-- p_sweep 是要不要顺手把到点没有回音的收回来。接口刚起来、数据库刚连回来的头 30 秒，要传 false：那一阵谁都没法报数，租约到点不等于人没了，先让还活着的续上。别的时候都收
create function collect.claim(p_worker text, p_lanes smallint[], p_lease interval default '2 minutes', p_sweep boolean default true) returns setof collect.packages
  language plpgsql set search_path = pg_catalog as $$
declare can text[]; at_lane smallint; who bigint; pos float8; got bigint; size integer; tops integer; wary boolean; packs bigint; items bigint;
begin
  if not core.site_ok() then return; end if;
  if not exists (select from pg_inherits i where i.inhparent = to_regclass('collect.inbox') and i.inhrelid = to_regclass('collect.inbox_' || to_char(now() at time zone 'utc', 'YYYYMMDD'))) then return; end if;
  select case when l.is_on and s.state is distinct from 'closed' then w.kinds else '{}' end into can
    from collect.workers w left join collect.lines l on l.line = w.line left join collect.pace s on s.line = w.line where w.worker = p_worker and w.is_on;
  if not found then return; end if;
  tops := coalesce((select r.max_tries from collect.reasons r where r.code = 'lost'), 2);
  -- 到点没交齐的收回来，剩下几个发几个。那一批要是已经撤了，跟着撤。
  -- 停着的那一批，头一次没有回音的先不收，就让它过着点：这时正好有人点“接着采”，两边互相看不见，收成“停着”就再也没有人放它出来，这一批永远做不完。接着采以后，下一次领活自然收走。
  -- 交上来了、写入者还没写的不收：编号要等写入者去拿掉，这时候再发，同一个会采好几遍，积压越多重采越多。
  -- 头一次没有回音，多半只是那个进程停了，整包再发一次。又没有回音，就算可疑：里面可能有一个一打开就把采集进程弄死，由写入者拆成两半再发，见 apply.sql 的 lost。
  -- 本来就只有一个的没法拆，单独再发一次，还没有回音才轮到写入者记成没采到。交还的（到点那一刻就是领走那一刻，见 hand_back）不算没有回音
  if p_sweep then
    update collect.packages p set state = x.next
      from (select q.id, n.next from collect.packages q join collect.batches b on b.team_id = q.team_id and b.id = q.batch_id
              cross join lateral (select case when b.state = 'cancelled' then 'cancelled' when q.ready_at > q.leased_at and q.lease >= tops and (q.lease > tops or cardinality(q.keys) > 1) then 'silent'
                                              when b.state <> 'stopped' then 'ready' end as next) n
             where q.state = 'leased' and q.ready_at <= now() and n.next is not null
               and not exists (select from collect.inbox i where i.package_id = q.id and i.state = 'new') order by q.id for update of q skip locked) x
     where p.id = x.id;
  end if;
  if can = '{}' then return; end if;
  foreach at_lane in array p_lanes loop
    -- 一个进程手上不超过 200 个、20 包。审单的和别的分开数，例行的占满了也领得到审单的。交上来等着写的不算在手上，写入者停了采集照跑；到了点的也不算，已经不是它的了
    select count(*) filter (where (h.lane = 0) = (at_lane = 0)), coalesce(sum(h.n) filter (where (h.lane = 0) = (at_lane = 0)), 0), coalesce(bool_or(h.lease > tops), false) into packs, items, wary
      from (select p.lane, p.lease, cardinality(p.keys) - coalesce((select sum(i.n) from collect.inbox i where i.package_id = p.id and i.state = 'new'), 0) as n
              from collect.packages p where p.state = 'leased' and p.worker = p_worker and (p.ready_at > now() or not p_sweep)) h where h.n > 0;
    continue when packs >= 20;
    for who, pos in select t.team_id, t.used::float8 / t.weight from collect.turns t where t.lane = at_lane and core.is_on('collect', t.team_id) order by 2, 1 loop
      -- 可疑的，一个进程手上只拿一包。拿两包，弄死进程的只是其中一个，另一包会跟着一路拆到底，最后好的也被记成没采到
      select p.id, cardinality(p.keys) into got, size from collect.packages p where p.lane = at_lane and p.team_id = who and p.state = 'ready' and p.ready_at <= now() and p.kind = any (can) and not (wary and p.lease >= tops)
        order by p.ready_at, p.id limit 1 for update skip locked;
      if found then
        exit when items + size > 200;
        update collect.turns t set used = t.used + size where t.lane = at_lane and t.team_id = who;
        -- 单独关着的团队跟着往前挪，不然打开那一刻，它会把关着时落下的份一口气补回来
        update collect.turns t set used = ceil(pos * t.weight) where t.lane = at_lane
           and t.team_id in (select x.team_id from collect.turns x where x.lane = at_lane and x.used < ceil(pos * x.weight) and not core.is_on('collect', x.team_id) for update skip locked);
        return query update collect.packages p set state = 'leased', lease = p.lease + 1, worker = p_worker, leased_at = now(), ready_at = now() + p_lease where p.id = got returning p.*;
        return;
      end if;
    end loop;
  end loop;
end $$;
grant execute on function collect.claim(text, smallint[], interval, boolean) to eqe_g_collect;

-- 续租。采集进程每次报数都带上手里是哪几包、各是第几次发的，还在做就往后推，慢了也不会被发给别人。剩一半时间才推，不是每次都写。
-- 刚过点、还没被收走的也续得上。同一次领走最多续到 1 小时：进程还在报数、那一包却卡死了的，到时候放得回来
create function collect.renew(p_worker text, p_packages bigint[], p_leases integer[], p_lease interval default '2 minutes') returns void
  language sql set search_path = pg_catalog as $$
  update collect.packages p set ready_at = least(now() + p_lease, p.leased_at + interval '1 hour')
    from unnest(p_packages, p_leases) h(id, lease)
   where p.id = h.id and p.lease = h.lease and p.worker = p_worker and p.state = 'leased' and p.ready_at < least(now() + p_lease / 2, p.leased_at + interval '1 hour')
$$;
grant execute on function collect.renew(text, bigint[], integer[], interval) to eqe_g_collect;

-- 放手。采集进程重启以后，先把本地存着没交的交上来，再调它，然后才领活：上一回领走的，手上已经没有了，不用等 2 分钟到点，下一次有人领活就收回来。
-- 只放自己的，返回放了几包。这也算一次没有回音：重启可能就是被里面哪一个弄死的。进程好好的、只是不让采了，用下面的 hand_back
create function collect.let_go(p_worker text) returns integer language sql set search_path = pg_catalog as $$
  with mine as (update collect.packages p set ready_at = now() where p.state = 'leased' and p.worker = p_worker and p.ready_at > now() returning 1)
  select count(*)::integer from mine
$$;
grant execute on function collect.let_go(text) to eqe_g_collect;

-- 交还。线路或者进程被人关掉了，手上还没开始采的还回来，别的进程马上能领。采到一半的先采完，和采完的一起交上来，再调它。
-- 和放手不一样：进程好好的，不算没有回音，次数退回一次，不然关几次线路，一页都没打开过的就被记成没采到。
-- 要写明是哪几包、各是第几次发的，对不上的不动。返回还了几包。到点那一刻写成领走那一刻，收的时候就认得出是还回来的
create function collect.hand_back(p_worker text, p_packages bigint[], p_leases integer[]) returns integer language sql set search_path = pg_catalog as $$
  with mine as (update collect.packages p set lease = p.lease - 1, ready_at = p.leased_at from unnest(p_packages, p_leases) h(id, lease)
                 where p.id = h.id and p.lease = h.lease and p.worker = p_worker and p.state = 'leased' returning 1)
  select count(*)::integer from mine
$$;
grant execute on function collect.hand_back(text, bigint[], integer[]) to eqe_g_collect;

-- ===== 四、调快慢：一条线路一个总闸，存在这里 =====
create table collect.pace (
  line text primary key references collect.lines,
  state text not null default 'up' check (state in ('up','steady','closed','probe')),    -- 往上找、慢慢加、全停、放几个去看看
  round integer not null default 1,              -- 第几轮。发活时带上，报数时带回来，上一轮剩下的不拿来做决定
  pages_per_s numeric(6,2) not null check (pages_per_s >= 0), opens_per_s numeric(6,2) not null check (opens_per_s >= 0), in_flight integer not null check (in_flight >= 0),
  why text not null,                             -- 为什么是这个快慢，给人看的一句
  alarm text not null default '',                -- 要人来看的一句话，比如“12% 被拦，和快慢无关”。空字符串就是不用叫人。待办“机器要你管”读它，只给超级用户
  decided_at timestamptz not null default now(), closed_until timestamptz,
  -- 最近连着 30 分钟没有全停过，这 30 分钟平均每秒真采到几页；中间减过速没关系，没活的那几分钟照样算进去。采集接口每次报数时写。空是还没量出来：不够 30 分钟、中间全停过、有哪一分钟没人报数、一页都没采到，都是空，不写 0
  steady_per_s numeric(6,2) check (steady_per_s > 0),
  memory jsonb not null default '{}',            -- 判断的函数自己要记的：平时多坏、上次出事时多快。别处不读
  check (state <> 'closed' or closed_until is not null)
) with (fillfactor = 50);
grant select on collect.pace to eqe_g_team, eqe_g_all;
grant select, insert, update on collect.pace to eqe_g_collect;
-- 人定的三个上限，任何一个都不许越过，程序自己的下限也压不过它
create function collect.within_limits() returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  if exists (select from collect.lines l where l.line = new.line and (new.pages_per_s > l.max_pages_per_s or new.opens_per_s > l.max_opens_per_s or new.in_flight > l.max_in_flight)) then
    raise exception '线路 % 越过了人定的上限', new.line using errcode = 'check_violation'; end if;
  return new;
end $$;
create trigger within_limits before insert or update on collect.pace for each row execute function collect.within_limits();
-- 快慢变一次加一行，页面上的“几点为什么慢下来”就读它
create table collect.pace_log (
  line text not null references collect.lines, at timestamptz not null default clock_timestamp(),
  state text not null, round integer not null, pages_per_s numeric(6,2) not null, opens_per_s numeric(6,2) not null, in_flight integer not null,
  why text not null, tally jsonb,                -- 凭哪些数定的
  primary key (line, at)
) partition by range (at);
grant select on collect.pace_log to eqe_g_team, eqe_g_all;
grant insert on collect.pace_log to eqe_g_collect;
call core.timed_table('collect.pace_log', 'month', 3, 3);

-- ===== 五、收结果 =====
-- 交上来先原样存进来，马上回“收到”。写入者停了，采集照收；写坏了，原件还在；翻译改对了，可以重放。
-- 交结果永远不拒绝，所以这里没有外键：认不得的包，由写入者去判。
-- day 是领活时接口给的日子，采集进程随份带上，重交时不变。这样同一份交几次都落在同一天，撞上主键就不加
create table collect.inbox (
  day date not null, submit_id uuid not null,    -- 编号由采集进程生成，重交用同一个
  package_id bigint not null, lease integer not null, worker text not null,
  lane smallint not null, kind text not null,
  format text not null check (format <> ''), n integer not null check (n > 0),           -- 怎么压的；里面几个
  parser_ver integer not null check (parser_ver > 0),
  body bytea not null,                           -- 压好的一份，数据库不再压
  got_at timestamptz not null default now(),
  fast_by interval,                              -- 交的那一刻，那台机器的钟比我们快多少，由接口算。写入者照它把时间换过来，见 apply.sql 的 clock。空的是旧采集器每天那份，没有钟差可量
  state text not null default 'new' check (state in ('new','done','bad')),
  tries smallint not null default 0, error text, done_at timestamptz,
  primary key (day, submit_id), check (state <> 'bad' or error is not null)
) partition by range (day);
alter table collect.inbox alter column body set storage external;
create index inbox_new on collect.inbox (lane, got_at) where state = 'new';
create index inbox_of on collect.inbox (package_id) where state = 'new';           -- 这一包交上来了没有
grant insert (day, submit_id, package_id, lease, worker, lane, kind, format, n, parser_ver, fast_by, body), select (day, submit_id, package_id, lane, state, got_at, n) on collect.inbox to eqe_g_collect;       -- 能看还积着多少，读不回内容
grant select, update (state, tries, error, done_at) on collect.inbox to eqe_g_apply;
grant select on collect.inbox to eqe_g_all;      -- 原件里有别的团队在采什么，团队自己看不到
call core.timed_table('collect.inbox', 'day', 14, 7);

-- 一批里每个编号最后怎么样：点批次号看的就是它，也写明没采到的原因。只写最后一次，等着再试的不写。
-- 主键里带批次的月份，所以同一个编号写不进两遍
create table collect.batch_log (
  month date not null, batch_id bigint not null, scope text not null, key text not null, team_id bigint not null,
  outcome text not null check (outcome in ('reused','ok','partial','gone','failed')),
  reason text references collect.reasons,        -- 细的写在这里：打开的是别的规格、邮编不对，都算 failed
  missing text[],                                -- 缺哪几样
  tries smallint not null default 0, seen_at timestamptz,            -- 用的是几点采的
  done_at timestamptz not null default now(),
  primary key (month, batch_id, scope, key), foreign key (team_id, batch_id, month) references collect.batches (team_id, id, month),
  check (outcome <> 'failed' or reason is not null), check (outcome <> 'partial' or coalesce(cardinality(missing), 0) > 0)      -- 没采到要有原因，缺资料要说缺什么
) partition by range (month);
create index batch_log_of on collect.batch_log (batch_id, outcome, key);
call core.team_table('collect.batch_log', '', 'eqe_g_apply');
grant select, insert on collect.batch_log to eqe_g_apply;
grant insert on collect.batch_log to eqe_g_worker;                   -- 排队时“刚采过、直接用”的由后台记，和装包、进度在同一个事务里
call core.timed_table('collect.batch_log', 'month', 12, 3);

-- 留下来的原始页面和截图。文件在数据文件夹里，这里只记名字。有文件才有行，没有行就是没有图，为什么没有看 batch_log
create table collect.files (
  id bigint generated always as identity primary key, team_id bigint not null, batch_id bigint not null,
  key text not null, scope text not null, what text not null check (what in ('page','shot')),
  file text not null unique check (file <> ''), bytes integer not null check (bytes > 0),
  seen_at timestamptz not null,                  -- 是哪一次打开的页面，和那一次的结果对得上
  made_at timestamptz not null default now(), keep_until timestamptz not null,           -- 到期先删文件，再删行
  foreign key (team_id, batch_id) references collect.batches (team_id, id)
);
create index files_of on collect.files (batch_id, key);
create index files_old on collect.files (keep_until);
call core.team_table('collect.files', '', 'eqe_g_collect');
grant insert on collect.files to eqe_g_collect;
grant delete on collect.files to eqe_g_worker;

-- ===== 六、给别的模块看的 =====
create view collect.pub_batches with (security_invoker = true) as
  select id, team_id, shop_id, no, kind, purpose, lane, state, site, scope, n_total, n_reused, n_ok, n_partial, n_gone, n_failed, created_at, finished_at from collect.batches;
create view collect.pub_batch_log with (security_invoker = true) as
  select team_id, batch_id, key, scope, outcome, reason, missing, seen_at from collect.batch_log;
create view collect.pub_purposes with (security_invoker = true) as
  select u.purpose, u.label, u.kind, u.lane, u.needs, k.gives, u.max_age from collect.purposes u join collect.kinds k on k.kind = u.kind;
create view collect.pub_reasons with (security_invoker = true) as select code, label from collect.reasons;
grant select on collect.pub_batches, collect.pub_batch_log to eqe_g_team, eqe_g_all;
grant select on collect.pub_purposes, collect.pub_reasons to eqe_g_team, eqe_g_all, eqe_g_apply;
