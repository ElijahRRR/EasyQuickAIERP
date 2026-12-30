"""模块开关。关掉一块，别的照常。可以整个关，也可以只对一个团队关。

只有三个地方看它：接口入口（web.py 的 gate）、派活（后台任务动手之前，写入者把一份交出去之前）、
页面插槽（web.py 的 blocks_on）。业务代码里不许看，所以别的模块照样能调它的 public.py，
读到的是关之前的数据。
"""

from sim.wiring.core import db, queue, registry
from sim.wiring.core.db import Conn

#: 关着时轮到、要存下来的，记进 core.failures 时写的就是这一句。打开时照它找
HELD = "关着，没做"


def off(conn: Conn, team_id: int | None = None) -> set[str]:
    """关着的有哪几块。写了团队，只对它关的也算。"""
    rows = conn.execute(
        "select m from unnest(%s::text[]) m where not core.is_on(m, %s::bigint)",
        (list(registry.current().cards), team_id),
    )
    return {r["m"] for r in rows}


def is_off(module: str, team_id: int | None = None) -> bool:
    with db.tx(db.shared()) as conn:
        return module in off(conn, team_id)


def teams_on(module: str | None) -> list[int]:
    """这一块对哪些团队开着。"""
    with db.tx(db.all_teams()) as conn:
        rows = conn.execute(
            "select id from core.teams where core.is_on(%s::text, id) order by id", (module,)
        )
        return [r["id"] for r in rows]


def turn_off(conn: Conn, module: str, why: str, who: str, team_id: int | None = None) -> None:
    if module not in registry.current().cards:
        raise ValueError(f"没有 {module} 这个模块")
    conn.execute(
        "insert into core.switches (module, team_id, why, by_whom) values (%s, %s, %s, %s)"
        " on conflict do nothing",
        (module, team_id, why, who),
    )


def turn_on(conn: Conn, module: str, who: str, team_id: int | None = None) -> None:
    """打开。同一个事务里做两件事：存下来的重新排，再排一次“从头算一遍”补没存的。

    打开“全部”，不动单独对某个团队关的那一行。
    """
    conn.execute(
        "delete from core.switches where module = %s and team_id is not distinct from %s::bigint",
        (module, team_id),
    )
    held = conn.execute(
        "update core.failures set fixed_at = now(), fixed_by = %s where module = %s and error = %s"
        " and fixed_at is null and core.is_on(module, team_id) returning task, args",
        (who, module, HELD),
    ).fetchall()
    card = registry.current().cards[module]
    jobs = [(h["task"], card.jobs[h["task"].split(".")[1]], h["args"]) for h in held]
    if card.rebuild:
        jobs.append((f"{module}.rebuild", card.jobs["rebuild"], {"team_id": team_id}))
    queue.put(conn, jobs)
