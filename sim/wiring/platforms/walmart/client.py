"""假的沃尔玛接口，不连网。真的那份，这一家要连外面只经过它。

别人只用得到 get 和 change，checks.py 守着。get 只看。change 会改店铺，要带账本里的编号，
只有 send.py 能用。真的那份还要换令牌，那样的例外一个一个写进 EXCEPT，后面写为什么：
EXCEPT = {"new_token": "换令牌"}
"""

from typing import Any

from sim.wiring.platforms.limits import limit


def get(call: str) -> list[Any]:
    limit("walmart", call)  # 真的那份拿这几个数去领名额，领不到就等
    return []


def change(send_id: int, call: str, about: str, body: dict[str, Any]) -> str:
    """返回收条号。"""
    limit("walmart", call)
    return f"walmart {call} {about} {sorted(body.items())}"
