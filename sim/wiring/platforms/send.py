"""会改店铺的接口。只有 submit 能引用这个文件，import-linter 守着。

每家的 send.py 写两样：ACTIONS 是它会做的动作，send 是怎么交。
"""

from typing import Any

from sim.wiring.platforms import NO, Refused
from sim.wiring.platforms.find import find


def can(platform: str, action: str) -> bool:
    """会不会做这个动作。"""
    return any(action in f.ACTIONS for f in find(platform, "send"))


def send(
    platform: str, send_id: int, shop_id: int, action: str, about: str, body: dict[str, Any]
) -> str:
    """交一条，返回收条号。平台不收就抛 Refused。

    send_id 是账本里的编号，about 是对着什么，比如 listing:12，都是我们自己的，平台不认得。
    平台要的编号，放的人写在 body 里。
    """
    file = next((f for f in find(platform, "send") if action in f.ACTIONS), None)
    if file is None:
        raise Refused(NO)
    return str(file.send(send_id, shop_id, action, about, body))
