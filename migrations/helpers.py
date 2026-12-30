"""建表时反复用到的几句。"""

from alembic import op


def team_table(name: str, *, append_only: bool = False) -> None:
    """给团队的表加上隔离：开行级权限、强制、读和写两条规则、给程序账号授权。

    append_only：历史类的表，程序账号只能加和看，不能改、不能删。
    """
    op.execute(f"""
        alter table app.{name} enable row level security;
        alter table app.{name} force row level security;
        create policy {name}_read on app.{name} for select
            using (team_id = app.current_team() or app.reads_all_teams());
        create policy {name}_write on app.{name} for all
            using (team_id = app.current_team())
            with check (team_id = app.current_team());
        grant {"select, insert" if append_only else "select, insert, update, delete"}
            on app.{name} to eqe_app;
    """)


def shared_table(name: str) -> None:
    op.execute(f"grant select, insert, update, delete on shared.{name} to eqe_app")
