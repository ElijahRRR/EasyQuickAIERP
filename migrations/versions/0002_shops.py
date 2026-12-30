"""店铺：代理、店铺、凭证、仓库、搬砖规则、订单、在线商品"""

from alembic import op

from migrations.helpers import team_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = (
    "listings",
    "order_marks",
    "order_lines",
    "orders",
    "shop_rules",
    "ship_nodes",
    "shop_keys",
    "shops",
    "haul_rules",
    "proxies",
)


def upgrade() -> None:
    op.execute("""
        create table app.proxies (
            id               bigint generated always as identity primary key,
            team_id          bigint not null references app.teams,
            kind             text not null check (kind in ('http', 'socks5')),
            host             text not null check (host <> ''),
            port             integer not null check (port between 1 and 65535),
            username         text check (username <> ''),
            password_sealed  bytea,
            created_at       timestamptz not null default now(),
            unique (team_id, id),
            unique nulls not distinct (team_id, kind, host, port, username),
            -- 账号和密码要么都有，要么都没有。只填一半的代理存不进来
            check ((username is null) = (password_sealed is null))
        );

        create table app.haul_rules (
            id          bigint generated always as identity primary key,
            team_id     bigint not null references app.teams,
            name        text not null check (name <> ''),
            body        jsonb not null,
            version     integer not null default 1,
            created_at  timestamptz not null default now(),
            updated_at  timestamptz not null default now(),
            unique (team_id, id),
            unique (team_id, name)
        );

        create table app.shops (
            id               bigint generated always as identity primary key,
            team_id          bigint not null references app.teams,
            platform         text not null default 'walmart' check (platform in ('walmart')),
            name             text not null check (name <> ''),
            seller_name      text not null check (seller_name <> ''),
            -- 我们定的
            status           text not null default 'draft'
                             check (status in ('draft', 'active', 'paused', 'closed')),
            -- 查出来的
            link_state       text not null default 'untested' check (link_state in
                             ('untested', 'ok', 'key', 'proxy', 'proxy_down', 'network')),
            link_note        text,
            link_checked_at  timestamptz,
            partner_id       text,
            ship_node        text,
            proxy_id         bigint,
            modes            text[] not null default '{}'
                             check (modes <@ array['haul_fba', 'haul_fbm', 'follow', 'own']),
            categories       text[] not null default '{}' check (cardinality(categories) <= 3),
            enabled_at       timestamptz,
            created_at       timestamptz not null default now(),
            updated_at       timestamptz not null default now(),
            unique (team_id, id),
            foreign key (team_id, proxy_id) references app.proxies (team_id, id),
            -- 没测通、没选仓库的店，启用不了
            check (
                status in ('draft', 'closed')
                or (partner_id is not null and ship_node is not null)
            )
        );
        create unique index shops_name on app.shops (team_id, name) where status <> 'closed';
        -- 同一家沃尔玛店只能登记一次，跨团队也一样
        create unique index shops_partner on app.shops (platform, partner_id)
            where status in ('active', 'paused');

        create table app.shop_keys (
            shop_id        bigint primary key,
            team_id        bigint not null,
            client_id      text not null check (client_id <> ''),
            secret_sealed  bytea not null,
            updated_at     timestamptz not null default now(),
            foreign key (team_id, shop_id) references app.shops (team_id, id)
        );

        create table app.ship_nodes (
            shop_id  bigint not null,
            code     text not null,
            team_id  bigint not null,
            name     text not null,
            kind     text not null,
            active   boolean not null,
            seen_at  timestamptz not null default now(),
            primary key (shop_id, code),
            foreign key (team_id, shop_id) references app.shops (team_id, id)
        );

        -- 一家店用哪套搬砖规则，单独改了哪几项。没用现成的，就全写在 own 里
        create table app.shop_rules (
            shop_id     bigint primary key,
            team_id     bigint not null,
            rule_id     bigint,
            own         jsonb not null default '{}',
            updated_at  timestamptz not null default now(),
            foreign key (team_id, shop_id) references app.shops (team_id, id),
            foreign key (team_id, rule_id) references app.haul_rules (team_id, id)
        );

        create table app.orders (
            id                 bigint generated always as identity primary key,
            team_id            bigint not null,
            shop_id            bigint not null,
            po                 text not null check (po <> ''),
            customer_order_no  text,
            ordered_at         timestamptz,
            -- 下单时间有没有用详情接口核对过。核对过就不再改
            date_checked       boolean not null default false,
            ship_by            timestamptz,
            deliver_by         timestamptz,
            ship_name          text,
            phone              text,
            address1           text,
            address2           text,
            city               text,
            state              text,
            zip                text,
            country            text,
            first_seen_at      timestamptz not null default now(),
            updated_at         timestamptz not null default now(),
            unique (shop_id, po),
            unique (team_id, id),
            foreign key (team_id, shop_id) references app.shops (team_id, id)
        );
        create index on app.orders (team_id, ordered_at desc);
        create index on app.orders (customer_order_no);

        create table app.order_lines (
            id             bigint generated always as identity primary key,
            team_id        bigint not null,
            order_id       bigint not null,
            shop_id        bigint not null,
            line_no        text not null,
            sku            text not null,
            -- 下单时这个 SKU 的货源。记下来就不再改，SKU 以后换了货源也不影响旧订单
            source_asin    text,
            title          text,
            qty            integer,
            status         text,
            status_at      timestamptz,
            amount         numeric(12, 2),
            shipping       numeric(12, 2),
            refund         numeric(12, 2),
            refund_note    text,
            currency       text not null default 'USD',
            cancel_reason  text,
            carrier        text,
            tracking_no    text,
            tracking_url   text,
            shipped_at     timestamptz,
            raw            jsonb,
            first_seen_at  timestamptz not null default now(),
            updated_at     timestamptz not null default now(),
            unique (order_id, line_no),
            unique (team_id, id),
            foreign key (team_id, order_id) references app.orders (team_id, id),
            foreign key (team_id, shop_id) references app.shops (team_id, id)
        );
        create index on app.order_lines (shop_id, sku);

        -- 每家店的订单更新到什么时候了。每 10 分钟更新一次，不值得每次在 runs 里加一行
        create table app.order_marks (
            shop_id    bigint primary key,
            team_id    bigint not null,
            synced_to  timestamptz,
            tried_at   timestamptz not null default now(),
            problem    text,
            foreign key (team_id, shop_id) references app.shops (team_id, id)
        );

        -- 一家店的一个商品，一行走到底：待上架、在卖、有问题、已停用
        create table app.listings (
            id             bigint generated always as identity primary key,
            team_id        bigint not null,
            shop_id        bigint not null,
            sku            text not null check (sku <> ''),
            -- 货源是我们定的。不知道就写 unknown，不按 SKU 的样子去猜
            source_kind    text not null default 'unknown'
                           check (source_kind in ('amazon', 'follow', 'own', 'unknown')),
            source_asin    text,
            -- 下面是沃尔玛说的
            wpid           text,
            upc            text,
            gtin           text,
            title          text,
            shelf          text,
            product_type   text,
            price          numeric(12, 2),
            currency       text,
            -- 空是没读到，0 是真的没货
            stock          integer,
            node_stock     jsonb,
            stock_seen_at  timestamptz,
            published      text,
            lifecycle      text,
            reasons        text[] not null default '{}',
            first_seen_at  timestamptz not null default now(),
            last_seen_at   timestamptz,
            missing_since  timestamptz,
            updated_at     timestamptz not null default now(),
            unique (shop_id, sku),
            unique (team_id, id),
            foreign key (team_id, shop_id) references app.shops (team_id, id),
            check ((source_kind = 'amazon') = (source_asin is not null))
        );
        create index on app.listings (team_id, shop_id, published) where missing_since is null;
        create index on app.listings (team_id, source_asin);

        alter table app.runs add foreign key (team_id, shop_id) references app.shops (team_id, id);
    """)
    for name in TABLES:
        team_table(name)


def downgrade() -> None:
    op.execute("alter table app.runs drop constraint runs_team_id_shop_id_fkey")
    for name in TABLES:
        op.execute(f"drop table app.{name}")
