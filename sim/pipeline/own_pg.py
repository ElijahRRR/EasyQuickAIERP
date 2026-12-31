"""自己另起一个临时的 PostgreSQL，拿来试“数据库突然重启”。用完停掉删掉。

PostgreSQL 不许用 root 起。现在是 root 的话，借 postgres 这个系统账号来起。
"""

import getpass
import os
import secrets
import shlex
import shutil
import subprocess
from pathlib import Path

from sim.pipeline.stage import free_port


class OwnPostgres:
    def __init__(self, bin_folder: Path, near: Path) -> None:
        self.bin = bin_folder
        self.home = near / f"pipe_restart_{os.getpid()}_{secrets.token_hex(2)}"
        self.port = free_port()

    def _run(self, *args: object, check: bool = True) -> None:
        # 本机装的库可能不在缺省路径里，照装好的那个文件夹找
        line = f"LC_ALL=C.UTF-8 {shlex.join(map(str, args))}"
        command = ["bash", "-c", line]
        if getpass.getuser() == "root":
            command = ["su", "postgres", "-c", line]
        # 命令是写死的
        subprocess.run(command, check=check, stdout=subprocess.DEVNULL, cwd="/")  # noqa: S603

    def __enter__(self) -> "OwnPostgres":
        self._run(self.bin / "initdb", "-D", self.home, "-U", "postgres", "-A", "trust")
        options = f"-p {self.port} -c listen_addresses=127.0.0.1 -k {self.home}"
        options += " -c shared_buffers=256MB -c max_connections=100 -c jit=off"
        self.options = options
        self._ctl("start")
        return self

    def _ctl(self, what: str, *more: str) -> None:
        log = self.home / "server.log"
        self._run(
            *(self.bin / "pg_ctl", "-D", self.home, "-l", log, "-w", "-o", self.options),
            *(what, *more),
        )

    @property
    def url(self) -> str:
        return f"postgresql://postgres@127.0.0.1:{self.port}/postgres"

    def crash(self) -> None:
        """立刻停，不收尾，再起来。和断电差不多，靠日志把提交过的找回来。"""
        self._ctl("restart", "-m", "immediate")

    def __exit__(self, *_: object) -> None:
        self._run(self.bin / "pg_ctl", "-D", self.home, "stop", "-m", "immediate", check=False)
        shutil.rmtree(self.home, ignore_errors=True)
