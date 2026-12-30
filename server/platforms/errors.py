"""平台接口的失败，分成五种。分得细是因为该做的事不一样：
凭证和代理要人去改，网络和平台的毛病等一等再试就行。
"""


class PlatformError(Exception):
    """code 存进数据库、决定页面让人去哪里改；message 是给人看的一句话。"""

    code = "platform"
    message = "平台那边出了问题，稍后再试"
    #: 过一会儿再试一次有没有可能好
    worth_retry = True

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.message)


class KeyRejected(PlatformError):
    code = "key"
    message = "沃尔玛不认这套凭证，检查 Client ID 和 Client Secret"
    worth_retry = False


class ProxyRejected(PlatformError):
    """代理明确不让用：要账号密码，或者账号密码不对。"""

    code = "proxy"
    message = "代理不接受这个账号密码，检查代理的账号和密码"
    worth_retry = False


class ProxyDown(PlatformError):
    """填了代理，但是连不过去。不会改成直连再试：那样会拿真凭证从别的地址出去。"""

    code = "proxy_down"
    message = "连不上这个代理，检查地址和端口，也可能是代理商那边断了"


class Unreachable(PlatformError):
    code = "network"
    message = "连不上沃尔玛，检查这台电脑的网络"


class PlatformFault(PlatformError):
    """平台回了 5xx，或者一直说太频繁。"""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"HTTP {status}")


class OddReply(PlatformError):
    """平台回了 200，但内容读不懂。当失败处理，不当成“没有”。"""

    code = "odd_reply"
    message = "沃尔玛返回的内容读不懂，可能是接口改了"
    worth_retry = False
