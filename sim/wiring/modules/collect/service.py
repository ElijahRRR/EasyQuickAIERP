"""读收件箱。"""

from sim.wiring.core.db import Conn


def counts(conn: Conn) -> dict[str, int]:
    rows = conn.execute("select state, count(*) as n from collect.inbox group by state")
    return {r["state"]: r["n"] for r in rows}
