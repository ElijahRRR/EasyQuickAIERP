"""外面的平台。一家一个文件夹，只把接口调对，不碰数据库。

只放在 shops.platforms 登记过的。飞书、AI 不是平台，放 outside/。

walmart/read.py    只看
walmart/send.py    会改店铺
walmart/form.py    登记一家店要填哪几格，登记页照它画
walmart/limits.py  每个接口能连多少次。没写的连不了
walmart/client.py  这一家真的连外面，只有这个文件
walmart/ads/       以后每多一样本事，加一个小文件夹，里面也是 read.py、send.py、limits.py，
                   不改原来的文件

哪件事不会，就不写那个函数，问到了回 NO。所以别的块里没有“如果是某某平台”。
别的块只从 platforms.read、platforms.send 进，不许点名哪一家的文件。
"""

from dataclasses import dataclass

#: 正常的回答，不是出错：不重试，不算没做成
NO = "这个平台不支持"


class Refused(Exception):
    """交上去，平台明说不收，或者根本不会做。不是出错：不重试，原因记进账本。"""


@dataclass(frozen=True)
class Limit:
    """一个接口几秒里最多连几次。两个数，这家店用哪个，看它的次数要不要给旧系统让路。"""

    share: int
    full: int
    seconds: int


@dataclass(frozen=True)
class Cell:
    """登记一家店要填的一格。"""

    name: str
    label: str
    #: 密钥：填了以后不再显示
    secret: bool = False
