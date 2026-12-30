"""待审订单：亚马逊那边的价格、要采的东西、机审结论、人的决定、审核设置"""

from alembic import op

from migrations.helpers import shared_table, team_table

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- 亚马逊商品，一个 ASIN 一行。只放变得慢的。其余的列等第 3 步、第 6 步用到时再加
        create table shared.products (
            asin           text primary key check (asin <> ''),
            title          text,
            brand          text,
            image          text,
            first_seen_at  timestamptz not null default now(),
            updated_at     timestamptz not null default now()
        );

        -- 每个“ASIN 加邮编”现在的样子。空是没采到，0 是真的 0（比如免运费）
        create table shared.product_offers (
            asin          text not null references shared.products,
            zip           text not null check (zip ~ '^[0-9]{5}$'),
            price         numeric(12, 2),
            shipping      numeric(12, 2),
            stock         integer,
            days          integer,
            channel       text check (channel in ('FBA', 'FBM')),
            seller        text,
            availability  text check (availability in
                          ('in_stock', 'out_of_stock', 'unavailable', 'no_buybox')),
            seen_at       timestamptz not null,
            primary key (asin, zip)
        );

        -- 要采的一个个 ASIN。采集进程从这里领，采完写回来。现在只有审单用
        create table app.collect_items (
            id           bigint generated always as identity primary key,
            team_id      bigint not null references app.teams,
            asin         text not null check (asin <> ''),
            zip          text not null check (zip ~ '^[0-9]{5}$'),
            purpose      text not null check (purpose in ('review')),
            priority     integer not null default 0,
            state        text not null default 'waiting' check (state in
                         ('waiting', 'running', 'got', 'partial', 'gone', 'variant', 'failed')),
            reason_code  text,
            tries        integer not null default 0,
            not_before   timestamptz not null default now(),
            worker       text,
            lease_until  timestamptz,
            created_at   timestamptz not null default now(),
            finished_at  timestamptz,
            unique (team_id, id)
        );
        -- 同一个商品、同一个邮编的几单，一起等一次采集
        create unique index collect_items_open on app.collect_items (team_id, purpose, asin, zip)
            where state in ('waiting', 'running');
        create index on app.collect_items (team_id, asin, zip, id desc);
        create index on app.collect_items (priority desc, id) where state in ('waiting', 'running');

        -- 审核设置。改一次加一版，旧的留着，每条结论记得是哪一版审的
        create table app.order_rules (
            team_id     bigint not null references app.teams,
            version     integer not null,
            body        jsonb not null,
            created_by  text not null,
            created_at  timestamptz not null default now(),
            primary key (team_id, version)
        );

        -- 机审一次一行
        create table app.order_audits (
            id             bigint generated always as identity primary key,
            team_id        bigint not null,
            line_id        bigint not null,
            verdict        text not null check (verdict in ('pass', 'reject', 'unsure')),
            code           text not null,
            reason         text not null,
            basis          jsonb not null,
            rules_version  integer not null,
            offer_seen_at  timestamptz,
            created_at     timestamptz not null default now(),
            unique (team_id, id),
            foreign key (team_id, line_id) references app.order_lines (team_id, id)
        );
        create index on app.order_audits (line_id, id desc);

        -- 人的决定，一次一行。改回等你决定也是一行
        create table app.order_decisions (
            id          bigint generated always as identity primary key,
            team_id     bigint not null,
            line_id     bigint not null,
            kind        text not null check (kind in ('pass', 'reject', 'undo')),
            actor_id    bigint references app.users,
            actor_name  text not null,
            note        text,
            -- 定的时候机审是怎么说的。之后机审变了，拿这一条来比
            audit_id    bigint,
            created_at  timestamptz not null default now(),
            unique (team_id, id),
            foreign key (team_id, line_id) references app.order_lines (team_id, id),
            foreign key (team_id, audit_id) references app.order_audits (team_id, id)
        );
        create index on app.order_decisions (line_id, id desc);

        alter table app.order_lines
            -- 机审说什么。空是没审：发了货的、太早的不审
            add column machine_verdict text
                check (machine_verdict in ('waiting', 'pass', 'reject', 'unsure')),
            add column audit_id bigint,
            -- 人定了什么。机审重跑只动上面两列，不动这两列
            add column decision text check (decision in ('pass', 'reject')),
            add column decision_id bigint,
            -- 早于这个时间采的价格不算数：这一单进来的时间，或者你点“重新采”的时间
            add column price_after timestamptz not null default now(),
            add foreign key (team_id, audit_id) references app.order_audits (team_id, id),
            add foreign key (team_id, decision_id) references app.order_decisions (team_id, id),
            add check ((decision is null) = (decision_id is null));
        create index order_lines_review on app.order_lines (team_id, machine_verdict)
            where machine_verdict is not null;
        create index order_lines_open on app.order_lines (team_id)
            where status is null or status in ('Created', 'Acknowledged');
        create index on app.order_lines (team_id, source_asin);
    """)
    shared_table("products")
    shared_table("product_offers")
    team_table("collect_items")
    team_table("order_rules", append_only=True)
    team_table("order_audits", append_only=True)
    team_table("order_decisions", append_only=True)


def downgrade() -> None:
    op.execute("""
        alter table app.order_lines
            drop column machine_verdict, drop column audit_id, drop column decision,
            drop column decision_id, drop column price_after;
        drop table app.order_decisions, app.order_audits, app.order_rules, app.collect_items;
        drop table shared.product_offers, shared.products;
    """)
