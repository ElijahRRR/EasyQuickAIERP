"""地基：团队、账号、会话、操作记录、长任务、后台任务队列"""

from pathlib import Path

from alembic import op

from migrations.helpers import team_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

QUEUE_SQL = Path(__file__).parents[1] / "sql" / "procrastinate_3_12.sql"


def upgrade() -> None:
    op.execute("""
        create schema app;
        create schema shared;
        create schema jobs;
        grant usage on schema app, shared, jobs to eqe_app;

        -- 本事务的范围，由 server/core/db.py 写进来。没写就是空：一行都看不到
        create function app.current_team() returns bigint language sql stable
            return nullif(current_setting('app.team_id', true), '')::bigint;
        create function app.reads_all_teams() returns boolean language sql stable
            return coalesce(current_setting('app.all_teams', true), '') = 'on';
        create function app.signing_in() returns boolean language sql stable
            return coalesce(current_setting('app.auth', true), '') = 'on';

        create table app.teams (
            id          bigint generated always as identity primary key,
            name        text not null unique check (name <> ''),
            created_at  timestamptz not null default now()
        );
        alter table app.teams enable row level security;
        alter table app.teams force row level security;
        create policy teams_read on app.teams for select
            using (id = app.current_team() or app.reads_all_teams());
        grant select on app.teams to eqe_app;

        create table app.users (
            id             bigint generated always as identity primary key,
            email          text not null check (email = lower(email)),
            name           text not null check (name <> ''),
            password_hash  text not null,
            is_superuser   boolean not null default false,
            team_id        bigint references app.teams,
            role           text check (role in ('admin', 'member')),
            active         boolean not null default true,
            failed_logins  integer not null default 0,
            locked_until   timestamptz,
            last_login_at  timestamptz,
            created_at     timestamptz not null default now(),
            unique (email),
            -- 超级用户不属于任何团队，其他人必须属于一个
            check (is_superuser = (team_id is null) and is_superuser = (role is null))
        );
        alter table app.users enable row level security;
        alter table app.users force row level security;
        create policy users_read on app.users for select
            using (team_id = app.current_team() or app.reads_all_teams() or app.signing_in());
        create policy users_sign_in on app.users for update
            using (app.signing_in()) with check (app.signing_in());
        grant select on app.users to eqe_app;
        grant update (password_hash, failed_logins, locked_until, last_login_at)
            on app.users to eqe_app;

        create table app.sessions (
            token_hash  bytea primary key,
            user_id     bigint not null references app.users on delete cascade,
            created_at  timestamptz not null default now(),
            expires_at  timestamptz not null
        );
        create index on app.sessions (user_id);
        alter table app.sessions enable row level security;
        alter table app.sessions force row level security;
        create policy sessions_sign_in on app.sessions for all
            using (app.signing_in()) with check (app.signing_in());
        grant select, insert, update, delete on app.sessions to eqe_app;

        create table app.operations (
            id           bigint generated always as identity primary key,
            team_id      bigint not null references app.teams,
            actor_id     bigint references app.users,
            actor_name   text not null,
            action       text not null,
            target_type  text not null,
            target_id    bigint not null,
            summary      text not null,
            before       jsonb,
            after        jsonb,
            request_id   text,
            created_at   timestamptz not null default now()
        );
        create index on app.operations (team_id, target_type, target_id, id desc);

        -- 同一个请求来两次，返回第一次的结果，不再做一遍
        create table app.request_keys (
            team_id     bigint not null references app.teams,
            actor_id    bigint not null references app.users,
            action      text not null,
            request_id  text not null check (length(request_id) between 8 and 100),
            result      jsonb,
            created_at  timestamptz not null default now(),
            primary key (actor_id, action, request_id)
        );

        create table app.runs (
            id           bigint generated always as identity primary key,
            team_id      bigint not null references app.teams,
            shop_id      bigint,
            kind         text not null,
            state        text not null default 'queued'
                         check (state in ('queued', 'running', 'done', 'failed', 'stopped')),
            started_by   text not null,
            total        integer,
            done         integer not null default 0,
            stats        jsonb not null default '{}',
            reason_code  text,
            reason       text,
            created_at   timestamptz not null default now(),
            started_at   timestamptz,
            beat_at      timestamptz,
            finished_at  timestamptz
        );
        create index on app.runs (team_id, shop_id, kind, id desc);
        create index on app.runs (state) where state in ('queued', 'running');
    """)
    team_table("operations", append_only=True)
    team_table("request_keys")
    team_table("runs")

    # 队列的表由 Procrastinate 自己管，放在单独的 schema 里
    conn = op.get_bind().connection.cursor()
    conn.execute("set local search_path to jobs, public")
    conn.execute(QUEUE_SQL.read_text())
    conn.execute("set local search_path to default")
    op.execute("""
        grant select, insert, update, delete on all tables in schema jobs to eqe_app;
        grant usage, select on all sequences in schema jobs to eqe_app;
        grant execute on all functions in schema jobs to eqe_app;
    """)


def downgrade() -> None:
    op.execute("drop schema jobs cascade; drop schema shared cascade; drop schema app cascade")
