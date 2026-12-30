"""一个接口能连多少次。只给各家的 client.py 用。

数写在用它的那个小文件夹的 limits.py 里，这里合起来，所以多一样本事不用改 client.py。
"""

from sim.wiring.platforms import Limit
from sim.wiring.platforms.find import find


def limit(platform: str, call: str) -> Limit:
    """没登记的、登记了两份的，都不许连。"""
    found: list[Limit] = [f.LIMITS[call] for f in find(platform, "limits") if call in f.LIMITS]
    if len(found) != 1:
        say = (
            "限速写了两份，只留一份" if found else "没有登记限速，写进用它的那个文件夹的 limits.py"
        )
        raise LookupError(f"{platform} 的 {call} {say}")
    return found[0]
