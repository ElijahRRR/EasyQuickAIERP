"""改表。用表的主人的账号跑，程序账号没有权限改表。"""

from alembic import context
from sqlalchemy import create_engine, pool

from server.core.settings import get_settings


def run() -> None:
    url = get_settings().owner_database_url.get_secret_value()
    engine = create_engine(
        url.replace("postgresql://", "postgresql+psycopg://", 1), poolclass=pool.NullPool
    )
    with engine.connect() as conn:
        context.configure(
            connection=conn, transaction_per_migration=True, version_table="migrations"
        )
        with context.begin_transaction():
            context.run_migrations()


run()
