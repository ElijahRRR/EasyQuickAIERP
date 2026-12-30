"""演示：单独一个库、虚构数据、假的沃尔玛。不会连到外面，也碰不到你的真数据。

./dev demo 会调这里。
"""

import argparse
import asyncio
import os
import shutil
import threading
from pathlib import Path

import psycopg
import uvicorn

DATA = Path("~/EasyQuickData/demo").expanduser()
FAKE_PORT = 8099
BOSS = ("boss@example.com", "超级用户")
STAFF = ("member@example.com", "示例同事")
PASSWORD = "demo-password"

os.environ["EQE_DATA_DIR"] = str(DATA)
os.environ["EQE_WALMART_BASE_URL"] = f"http://127.0.0.1:{FAKE_PORT}"
for name in ("EQE_DATABASE_URL", "EQE_OWNER_DATABASE_URL"):
    os.environ.pop(name, None)  # 就算你设过真库的地址，演示也不用它

RULE = {
    "bands": [
        {"channel": "FBA", "from": 30, "to": 70, "rate": 130},
        {"channel": "FBM", "from": 30, "to": 120, "rate": 120},
    ],
    "days": 5,
    "stockMax": 5,
    "listMax": 100,
}


#: 审核设置：汇率、价格区间都是编的
ORDER_RULES = {
    "suppliers": [
        {"name": "采购方甲", "channel": "FBA", "from": "0", "to": "60", "rate": "0.92"},
        {"name": "采购方乙", "channel": "FBA", "from": "0", "to": "200", "rate": "0.95"},
        {"name": "采购方丙", "channel": "FBM", "from": "20", "to": "120", "rate": "0.9"},
    ],
    "zips": ["99950"],
}


def fake_site() -> None:
    from tests.fakes import walmart

    fake = walmart.demo()

    async def site(scope: dict, receive: object, send: object) -> None:  # type: ignore[type-arg]
        await walmart.site(scope, receive, send, fake)

    config = uvicorn.Config(site, port=FAKE_PORT, lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True).start()


def seed() -> None:
    """一家已经启用的店、一家刚登记的店、一套规则。第三家留给你自己登记。"""
    from server import cli
    from server.core.auth import sign_in, who
    from server.modules.orders import settings
    from server.modules.orders.judge import OrderRules
    from server.modules.rules import operations as rules
    from server.modules.rules.rules import HaulRule
    from server.modules.shops import operations as shops
    from server.modules.shops.operations import BasicForm, LinkForm, PlanForm

    team, other = cli.add_team("示例团队"), cli.add_team("示例团队 2")
    cli.add_user(*BOSS, PASSWORD)
    cli.add_user(*STAFF, PASSWORD, team_id=team, role="member")
    boss = who(sign_in(BOSS[0], PASSWORD))
    rule = rules.create(boss, team, "常用搬砖", HaulRule.model_validate(RULE))
    settings.save(boss, team, OrderRules.model_validate(ORDER_RULES), 0)
    for n, team_id, name in ((3, team, "示例店 A"), (2, other, "示例店 B")):
        link = LinkForm(client_id=f"demo-client-{n}", client_secret="secret-example")
        shop = shops.create(
            boss, team_id, BasicForm(name=name, seller_name=f"Example Seller {n}"), link
        )
        nodes = shops.test_link(boss, shop).nodes
        shops.edit(
            boss,
            shop,
            BasicForm(name=name, seller_name=f"Example Seller {n}", ship_node=nodes[0].code),
            None,
        )
        if team_id == team:
            plan = PlanForm(modes=["haul_fba", "haul_fbm"], categories=["家居家具"], rule_id=rule)
            shops.set_plan(boss, shop, plan)
            shops.enable(boss, shop, "demo-enable")


def main() -> None:
    parser = argparse.ArgumentParser(prog="demo")
    parser.add_argument("--admin-url", default="postgresql:///postgres")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reset", action="store_true", help="把演示数据清掉重来")
    args = parser.parse_args()
    from server import cli

    if args.reset and DATA.exists():
        with psycopg.connect(args.admin_url, autocommit=True) as admin:
            cli.drop_database(admin, "eqe_demo")
        shutil.rmtree(DATA)
    fresh = not (DATA / ".env").exists()
    cli.setup(args.admin_url, "eqe_demo")
    cli.migrate()
    fake_site()
    if fresh:
        seed()
    from tests.fakes import collector

    threading.Thread(target=collector.forever, daemon=True).start()
    print(f"\n演示账号 {BOSS[0]} ，密码 {PASSWORD}")
    print("登记新店时填 Client ID：demo-client-1 ，Client Secret：secret-example\n")
    cli.serve(args.port)


if __name__ == "__main__":
    main()
