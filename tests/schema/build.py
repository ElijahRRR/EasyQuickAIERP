"""从空库照 docs/plan/schema/ 建起来要用的常量：有哪几个文件、哪几个组、哪几个登录账号。不连库。"""

import re
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[2] / "docs" / "plan" / "schema"
#: 从下到上。文件名就是次序
FILES = sorted(SCHEMA.glob("[0-9][0-9]-*.sql"))
MODULES = [f.stem[3:] for f in FILES]
GROUPS = ("team", "worker", "all", "collect", "apply", "audit", "watch")
#: 登录账号和它所在的组。inherit false 不能省，省了“看全部”会自动落到网页账号头上
LOGINS = {
    "owner": ["pg_read_all_settings"],  # core.site_kind 要看数据放在哪个文件夹
    "web": ["eqe_g_team", "eqe_g_all with inherit false, set true"],
    "worker": ["eqe_g_team", "eqe_g_worker", "eqe_g_all with inherit false, set true"],
    "collector": ["eqe_g_collect"],
    "apply": ["eqe_g_apply"],
    "watch": ["eqe_g_watch"],
}
_CORE = FILES[0].read_text(encoding="utf-8")
#: 写入者账号上的开关：（哪个开关，开还是关）。照 00-core.sql 登录账号示例那几句，不另写一份
APPLY_SETS = re.findall(r"alter role <库名>_apply set (\w+) = (\w+);", _CORE)


def who_connects(db: str, name: str) -> list[str]:
    """谁连得上这个库：先收掉谁都能连的，再只给自己的账号。也是照 00-core.sql 那两句。

    db 是哪个库，name 是账号名的前半截。平时两个一样；测试的副本换了库名，账号还是样板的。
    """
    lines = re.findall(r"^--   ((?:revoke|grant) connect on database [^;]+);", _CORE, re.M)
    return [x.replace("<库名>_", f"{name}_").replace("<库名>", db) for x in lines]
