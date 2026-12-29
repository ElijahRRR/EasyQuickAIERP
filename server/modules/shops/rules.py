"""店铺的规矩：能做哪些运营模式、哪些大类目、连接结果怎么说。纯计算。"""

from datetime import datetime, timedelta
from urllib.parse import quote

from server.core.errors import UserError

#: 能勾的运营模式。跟卖、自建先记下来，功能以后做
MODES = {"haul_fba": "搬砖 FBA", "haul_fbm": "搬砖 FBM", "follow": "跟卖", "own": "自建"}
CATEGORIES = (
    "服装鞋包",
    "电子、玩具、节日",
    "家居家具",
    "日用、美妆、母婴、宠物",
    "办公、运动、汽配、园艺",
    "其他",
)
MAX_CATEGORIES = 3
#: 测过的连接多久以内不用再测
FRESH = timedelta(minutes=10)


def check_operate(modes: list[str], categories: list[str]) -> None:
    if unknown := [m for m in modes if m not in MODES]:
        raise UserError("bad_mode", f"没有“{unknown[0]}”这种运营模式", field="modes")
    if unknown := [c for c in categories if c not in CATEGORIES]:
        raise UserError("bad_category", f"没有“{unknown[0]}”这个大类目", field="categories")
    if len(categories) > MAX_CATEGORIES:
        raise UserError("bad_category", f"最多选 {MAX_CATEGORIES} 类", field="categories")


def channels(modes: list[str]) -> list[str]:
    """这家店搬砖卖哪几种货。空的就是没做搬砖。"""
    return [name for mode, name in (("haul_fba", "FBA"), ("haul_fbm", "FBM")) if mode in modes]


def is_fresh(link_state: str, checked_at: datetime | None, now: datetime) -> bool:
    return link_state == "ok" and checked_at is not None and now - checked_at < FRESH


def proxy_url(kind: str, host: str, port: int, username: str | None, password: str | None) -> str:
    """账号密码里可能有 @ 和冒号，要转码，不然网址会被拆错。"""
    login = (
        f"{quote(username, safe='')}:{quote(password, safe='')}@" if username and password else ""
    )
    return f"{kind}://{login}{host}:{port}"
