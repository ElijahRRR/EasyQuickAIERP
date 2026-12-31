"""后台任务。"""

from sim.wiring.core import db


def clean() -> None:
    """写完的原件留 14 天。没写成的不删。"""
    with db.tx(db.shared()) as conn:
        conn.execute(
            "delete from collect.inbox where state = 'done' and at < now() - interval '14 days'"
        )
