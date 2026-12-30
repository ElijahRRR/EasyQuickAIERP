-- 任务队列谁能用。不是一块，所以没有编号，建库时不跟着别的文件一起跑：队列的表由 Procrastinate 自己建，要等它建好，再用建表账号执行这一份。
-- 次序：十个带编号的文件；create schema jobs；search_path 设成 jobs，执行 Procrastinate 自带的建表语句；最后是这一份。
-- 执行几遍都一样。升级 Procrastinate 以后，它可能多出新的表和函数，要再执行一次。漏了这一份，每个会排任务的按钮都会报错，报的多半是“没有 procrastinate_job_to_defer 这个类型”，看不出是没有权限。
--
-- 网页（eqe_g_team）和写入者（eqe_g_apply）：能排任务，别的都不行。读不到别人排了什么，改不了，删不掉。排进去以后只拿得回编号
-- 后台（eqe_g_worker）和第 6 步起的审核后台（eqe_g_audit）：全部。领任务、记做没做成、清掉做完的，都是它们
-- 看门（eqe_g_watch）：只看，数得出积了多少、最早的一个等了多久
-- 采集接口（eqe_g_collect）、看全部（eqe_g_all）、备份：一样都没有，连这个 schema 都进不去
--
-- 任务里只带编号，不带内容：看门看得到参数，没做成的还会记进 core.failures。密钥走 core.put_sealed
grant usage on schema jobs to eqe_g_team, eqe_g_apply, eqe_g_worker, eqe_g_audit, eqe_g_watch;

-- 排任务：加一行，拿回编号。事件那一行由它自己的触发器顺手加上，用的是排任务的人的账号，所以也要给
grant insert on jobs.procrastinate_jobs, jobs.procrastinate_events to eqe_g_team, eqe_g_apply;
grant select (id) on jobs.procrastinate_jobs to eqe_g_team, eqe_g_apply;
grant usage on all sequences in schema jobs to eqe_g_team, eqe_g_apply, eqe_g_worker, eqe_g_audit;
-- 函数都是照调用的人的权限跑，给了也越不过上面这几行。新函数缺省谁都不能调（00-core.sql 收走了），所以要写明
grant execute on all functions in schema jobs to eqe_g_team, eqe_g_apply, eqe_g_worker, eqe_g_audit;

grant select, insert, update, delete on all tables in schema jobs to eqe_g_worker, eqe_g_audit;
grant select on all tables in schema jobs to eqe_g_watch;
