"""一条命令跑完整场：uv run python -m sim.pipeline.run --teams 4 --asins 3000 --workers 4 --kill

别的场面用 --scene，见 README.md。要一个 PostgreSQL 18 的管理员地址，放在 EQE_TEST_ADMIN_URL。
"""

import argparse
import os
from pathlib import Path

from sim.pipeline.check import show
from sim.pipeline.field import Field
from sim.pipeline.own_pg import OwnPostgres
from sim.pipeline.scenes import SCENES
from sim.pipeline.stage import Plan, Stage


def play(admin: str, plan: Plan, a: argparse.Namespace) -> bool:
    with Stage(admin, plan) as stage:
        stage.add_all()
        stage.start()
        stage.ready()
        return show(SCENES[a.scene](Field(stage), a))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--scene", choices=SCENES, default="full")
    p.add_argument("--teams", type=int, default=3)
    p.add_argument("--asins", type=int, default=3000, help="一共要几个")
    p.add_argument("--workers", type=int, default=3, help="几个采集进程")
    p.add_argument("--seconds", type=float, default=30, help="折腾多久，之后等它收尾")
    p.add_argument("--kill", action="store_true", help="随机杀程序")
    p.add_argument("--speed", type=float, default=10, help="几倍速：真的一秒当几秒过")
    p.add_argument("--capacity", type=float, default=40, help="假亚马逊每秒受得了几个")
    p.add_argument("--latency", type=float, default=2.8, help="一页要几秒")
    p.add_argument("--warm", type=float, help="总闸从每秒几个开始，不从头学")
    p.add_argument("--most", type=float, default=200, help="人给线路定的上限，每秒几个")
    p.add_argument("--opens", type=float, default=4, help="每秒最多新开几条连接")
    p.add_argument("--stop", type=float, default=60, help="pause：写入者停几秒，真的秒")
    p.add_argument("--before", type=float, default=5, help="tight：变严以前几分钟，模拟里的")
    p.add_argument("--during", type=float, default=6)
    p.add_argument("--after", type=float, default=10)
    p.add_argument("--people", type=int, default=30, help="browse：几个人翻网页")
    p.add_argument("--products", type=int, default=200_000)
    p.add_argument("--orders", type=int, default=50_000)
    p.add_argument("--pg-bin", type=Path, default=Path("/usr/lib/postgresql/18/bin"))
    p.add_argument("--pg-near", type=Path, default=Path("/var/lib/postgresql"))
    a = p.parse_args()
    plan = Plan(
        teams=a.teams,
        workers=a.workers,
        speed=a.speed,
        capacity=a.capacity,
        latency=a.latency,
        most_pages=a.most,
        most_opens=a.opens,
        warm=a.warm,
    )
    admin = os.environ.get("EQE_TEST_ADMIN_URL", "postgresql:///postgres")
    if a.scene == "restart":  # 不碰大家共用的那一个，自己另起一个临时的
        with OwnPostgres(a.pg_bin, a.pg_near) as a.server:
            good = play(a.server.url, plan, a)
    else:
        good = play(admin, plan, a)
    raise SystemExit(0 if good else 1)


if __name__ == "__main__":
    main()
