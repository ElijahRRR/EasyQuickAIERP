"""搭台子：建一个虚构的库和几个账号，把各个程序真的开起来，能杀、能停、能重开，最后收干净。"""

import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx
from cryptography.fernet import Fernet
from procrastinate.schema import SchemaManager
from psycopg import conninfo, sql
from psycopg.types.json import Jsonb

from sim.collect.control import BASE_LEAST, Door, Gate
from sim.pipeline.api import freeze
from sim.pipeline.base import ROOT, Conn, connect
from sim.wiring.core import db

GROUPS = ("team", "worker", "all", "collect", "apply", "audit", "watch")
#: 登录账号和它在的组。看全部要特意切过去，不会自动落到它头上
LOGINS = {
    "owner": ["pg_read_all_settings"],
    "web": ["eqe_g_team", "eqe_g_all with inherit false, set true"],
    "worker": ["eqe_g_team", "eqe_g_worker", "eqe_g_all with inherit false, set true"],
    "collector": ["eqe_g_collect"],
    "apply": ["eqe_g_apply"],
    "watch": ["eqe_g_watch"],
}
LINE = "demo"
SCHEMA = ROOT / "docs/plan/schema"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@dataclass
class Plan:
    teams: int = 3
    workers: int = 3
    apis: int = 2
    speed: float = 10
    capacity: float = 40  # 假亚马逊每秒受得了几个（模拟里的秒）
    latency: float = 2.8
    lease: float = 120
    most_pages: float = 200  # 人定的三个上限，模拟里的每秒
    most_opens: float = 4
    most_in_flight: int = 2000
    busy_inbox: int = 2000
    warm: float | None = None  # 总闸从每秒几个开始，像已经跑了一阵。空是刚装上，从头学


@dataclass
class Program:
    args: list[str]
    env: dict[str, str]
    running: subprocess.Popen[bytes] | None = None
    starts: int = 0
    stays: bool = True  # 该一直开着。翻网页的那种做完就走，不算


@dataclass
class Stage:
    admin_url: str
    plan: Plan
    name: str = ""
    programs: dict[str, Program] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.name = self.name or f"pipe_{os.getpid()}_{secrets.token_hex(2)}"
        self.folder = Path(tempfile.mkdtemp(prefix=f"{self.name}-"))
        (self.folder / "lists").mkdir()
        self.password = secrets.token_hex(8)
        self.key = Fernet.generate_key().decode()
        self.tokens: dict[str, str] = {}
        self.amazon_port = free_port()
        self.api_ports = [free_port() for _ in range(self.plan.apis)]

    def __enter__(self) -> "Stage":
        try:
            self._build()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ---- 库 ----

    def url(self, login: str) -> str:
        who = {} if login == "admin" else self._login(login)
        return conninfo.make_conninfo(self.admin_url, dbname=self.name, **who)

    def _login(self, login: str) -> dict[str, str]:
        return {"user": f"{self.name}_{login}", "password": self.password}

    def _build(self) -> None:
        with connect(self.admin_url, autocommit=True, options="") as admin:
            for group in (f"eqe_g_{g}" for g in GROUPS):
                known = admin.execute("select 1 from pg_roles where rolname = %s", (group,))
                if not known.fetchone():
                    admin.execute(sql.SQL("create role {} nologin").format(sql.Identifier(group)))
            for login, groups in LOGINS.items():
                role = sql.Identifier(f"{self.name}_{login}")
                admin.execute(
                    sql.SQL("create role {} login nosuperuser password {}").format(
                        role, sql.Literal(self.password)
                    )
                )
                for g in groups:
                    group, _, how = g.partition(" ")
                    grant = sql.SQL("grant {} to {}").format(sql.Identifier(group), role)
                    admin.execute(grant + sql.SQL(f" {how}"))
            # 每个账号上的开关，照 00-core.sql 登录账号示例里那几句，不另抄一份
            for login, what, value in re.findall(
                r"alter role <库名>_(\w+) set (\w+) = '?(\w+)'?;",
                (SCHEMA / "00-core.sql").read_text(),
            ):
                admin.execute(
                    sql.SQL("alter role {} set {} = {}").format(
                        sql.Identifier(f"{self.name}_{login}"),
                        sql.Identifier(what),
                        sql.Literal(value),
                    )
                )
            admin.execute(
                sql.SQL("create database {} owner {}").format(
                    sql.Identifier(self.name), sql.Identifier(f"{self.name}_owner")
                )
            )
            # 谁连得上：先收掉谁都能连的，再只给自己的账号。也照 00-core.sql 那两句
            for line in re.findall(
                r"^--   ((?:revoke|grant) connect on database [^;]+);",
                (SCHEMA / "00-core.sql").read_text(),
                re.M,
            ):
                admin.execute(line.replace("<库名>", self.name).encode())
        with connect(self.url("owner"), autocommit=True, options="-csearch_path=") as owner:
            for file in sorted(SCHEMA.glob("[0-9][0-9]-*.sql")):
                owner.execute(file.read_text().encode())
            owner.execute("create schema jobs")
            owner.execute("set search_path = jobs")
            owner.execute(SchemaManager.get_schema().encode())
            owner.execute("set search_path = ''")
            owner.execute((SCHEMA / "jobs-grants.sql").read_bytes())
            owner.execute((Path(__file__).parent / "extra.sql").read_bytes())
            # 没认过的库不许往外发活
            owner.execute("select core.confirm_site('dev', '模拟', '用完就删的库')")
            self._people(owner)

    def _people(self, owner: Conn) -> None:
        p = self.plan
        for n in range(1, p.teams + 1):
            owner.execute("insert into core.teams (name) values (%s)", (f"虚构团队 {n}",))
            owner.execute(
                "insert into shops.shops (team_id, platform, name, external_id, status)"
                " values (%s, 'walmart', %s, %s, 'active')",
                (n, f"虚构店 {n}", f"W{n}"),
            )
        self.add_line(owner, LINE)
        # 模拟跑得快几倍，“几分钟后再来”也要短几倍。表里只能写整分钟，不到一分钟的就是马上
        owner.execute(
            "update collect.reasons set wait_minutes = floor(wait_minutes / %s::numeric)",
            (p.speed,),
        )

    def add_line(self, conn: Conn, line: str) -> None:
        """登记一条线路。用建表账号。几条线路走的是同一个假亚马逊，它把几条的快慢加起来看。"""
        p, proxy = self.plan, Fernet(self.key).encrypt(f"127.0.0.1:{self.amazon_port}".encode())
        conn.execute(
            "insert into collect.lines (line, label, proxy_sealed, max_pages_per_s,"
            " max_opens_per_s, max_in_flight) values (%s, '虚构线路', %s, %s, %s, %s)",
            (line, proxy, p.most_pages * p.speed, p.most_opens * p.speed, p.most_in_flight),
        )
        if p.warm:
            at = time.time() * p.speed
            gate = Gate(rate=p.warm, base=BASE_LEAST, since=at, last_ok=p.warm)
            memory = {"gate": freeze(gate), "door": freeze(Door(rate=p.most_opens, _at=at))}
            conn.execute(
                "insert into collect.pace (line, pages_per_s, opens_per_s, in_flight, why, memory)"
                " values (%s, 0, 0, 0, '接着上次', %s)",
                (line, Jsonb(memory)),
            )

    def admin(self) -> Conn:
        """核对用。真的程序都不用这个账号。"""
        return connect(self.url("admin"), autocommit=True)

    # ---- 程序 ----

    def furnish(self, products: int, orders: int) -> None:
        """摆上旧家具：早就在库里的商品和订单，让列表有东西可翻。不走触发器，只为快。"""
        teams = self.plan.teams
        with self.admin() as admin:
            admin.execute("set session_replication_role = replica")
            admin.execute(
                "insert into catalog.products (site, code, title, brand, brand_key, image)"
                " select 'US', 'B1' || lpad(g::text, 8, '0'),"
                " (array['Northlake','Fernhill','Quillon','Oakrun'])[1 + g %% 4] || ' ' ||"
                " (array['Folding','Soft','Small'])[1 + g / 7 %% 3] || ' ' ||"
                " (array['lamp','kettle','blanket','mug','desk mat'])[1 + g / 3 %% 5] || ' ' || g,"
                " 'x', 'x', 'https://img.example.com/x.jpg' from generate_series(1, %s) g",
                (products,),
            )
            admin.execute(
                "insert into library.team_products (team_id, product_id, cost_cents, up_cents,"
                " stock, days, sold_30, added_at)"
                " select 1 + id %% %s, id, 500 + id %% 9000, id %% 300 - 200, id %% 40, id %% 9,"
                " (id * 7919) %% 500, now() - id * interval '7 seconds' from catalog.products",
                (teams,),
            )
            admin.execute(
                "insert into library.product_search (product_id, team_ids, words)"
                " select id, array[(1 + id %% %s)::integer], library.words_of(brand, title)"
                " from catalog.products",
                (teams,),
            )
            admin.execute(
                "insert into orders.orders (team_id, shop_id, po, ordered_at, status, total_cents)"
                " select 1 + g %% %s, 1 + g %% %s, 'PO' || g, now() - g * interval '3 minutes',"
                " 'shipped', 1999 from generate_series(1, %s) g",
                (teams, teams, orders),
            )
            admin.execute(
                "insert into orders.order_lines (team_id, order_id, line_no, sku, title, qty)"
                " select team_id, id, '1', 'SKU' || id, 'demo', 1 from orders.orders"
            )
            admin.execute("reset session_replication_role")
            admin.execute("vacuum analyze")

    def add(self, name: str, module: str, *args: object, **env: str) -> None:
        self.programs[name] = Program([module, *map(str, args)], env)

    def add_all(self) -> None:
        p, speed = self.plan, ("--speed", self.plan.speed)
        self.add(
            "amazon",
            *("amazon", "--port", self.amazon_port, "--capacity", p.capacity),
            *("--latency", p.latency, *speed),
        )
        for n, port in enumerate(self.api_ports, 1):
            self.add(
                f"api{n}",
                *("api", "--port", port, "--lease", p.lease, *speed, "--busy-inbox", p.busy_inbox),
                EQE_DATABASE_URL=self.url("collector"),
                EQE_LINE_KEY=self.key,
            )
        self.add(
            "applier",
            *("applier", "--spent", self.folder / "applier.json", *speed),
            EQE_DATABASE_URL=self.url("apply"),
        )
        self.add("listeners", "listeners", EQE_DATABASE_URL=self.url("worker"))
        for n in range(1, p.workers + 1):
            # 第二个的钟故意快一小时：几点采到的要按接口的钟算，不然它的旧价会一直压着别人的新价
            self.add_worker(f"w{n}", "--skew", 3600 if n == 2 else 0)

    def add_worker(
        self, name: str, *args: object, kinds: tuple[str, ...] = ("product",), line: str = LINE
    ) -> None:
        """登记一个采集进程：库里只存口令的哈希。用的是后台的账号，网页写不了这张表。"""
        self.tokens[name] = secrets.token_urlsafe(16)
        with connect(self.url("worker")) as conn:
            conn.execute(
                "insert into collect.workers (worker, token_hash, kinds, line, created_by)"
                " values (%s, %s, %s, %s, '模拟')",
                (name, sha256(self.tokens[name].encode()).digest(), list(kinds), line),
            )
        api = ",".join(f"http://127.0.0.1:{p}" for p in self.api_ports)
        self.add(
            name,
            *("worker", "--api", api, "--folder", self.folder / name),
            *("--speed", self.plan.speed, *args),
            EQE_COLLECT_TOKEN=self.tokens[name],
        )

    def start(self, *names: str) -> None:
        """每个程序只拿得到自己该有的那几样。采集进程的环境里没有数据库地址。"""
        clean = {k: v for k, v in os.environ.items() if not k.startswith("EQE_")}
        for name in names or tuple(self.programs):
            p = self.programs[name]
            if p.running and p.running.poll() is None:
                continue
            with (self.folder / f"{name}.log").open("ab") as log:
                p.running = subprocess.Popen(  # noqa: S603  命令是写死的
                    [sys.executable, "-m", f"sim.pipeline.{p.args[0]}", *p.args[1:]],
                    cwd=ROOT,
                    env={**clean, **p.env},
                    stdout=log,
                    stderr=log,
                )
            p.starts += 1

    def kill(self, *names: str) -> None:
        """kill -9，只杀自己开的那个进程号。"""
        for name in names:
            running = self.programs[name].running
            if running and running.poll() is None:
                running.send_signal(signal.SIGKILL)
                running.wait()

    def dead(self) -> list[str]:
        """自己退了的。不该有。数据库一断，后台会客客气气地退，退出码是 0，也算。"""
        out = []
        for name, p in self.programs.items():
            code = p.running.poll() if p.running else None
            if code not in (None, -9) and (p.stays or code):
                out.append(name)
        return out

    def log(self, name: str, lines: int = 20) -> str:
        file = self.folder / f"{name}.log"
        return "\n".join(file.read_text().splitlines()[-lines:]) if file.exists() else ""

    def amazon(self, path: str) -> Any:
        r = httpx.get(f"http://127.0.0.1:{self.amazon_port}{path}", timeout=30, trust_env=False)
        return r.json() if r.content else None

    def ready(self, seconds: float = 15) -> None:
        """等到都接得了活。"""
        until = time.monotonic() + seconds
        for port in (self.amazon_port, *self.api_ports):
            while True:
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    if time.monotonic() > until:
                        raise RuntimeError(self.log("api1") + self.log("amazon")) from None
                    time.sleep(0.05)

    def spent(self) -> dict[str, list[float]]:
        """写入者每一段几次、一共几秒。"""
        file = self.folder / "applier.json"
        with suppress(json.JSONDecodeError):
            out: dict[str, list[float]] = json.loads(file.read_text()) if file.exists() else {}
            return out
        return {}

    def close(self) -> None:
        self.kill(*self.programs)
        db.close_pools()
        with connect(self.admin_url, autocommit=True, options="") as admin:
            name = sql.Identifier(self.name)
            admin.execute(sql.SQL("drop database if exists {} with (force)").format(name))
            for login in LOGINS:
                role = sql.Identifier(f"{self.name}_{login}")
                admin.execute(sql.SQL("drop role if exists {}").format(role))
        if os.environ.get("PIPE_KEEP"):
            print("日志留在", self.folder)
        else:
            shutil.rmtree(self.folder, ignore_errors=True)
