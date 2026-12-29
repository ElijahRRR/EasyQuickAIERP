"""沃尔玛接口的唯一出口。认证、代理、限速、重试都在这里，业务不在这里。

搬自 WalmartAPI-Contral 的 api/_client.py，行为保持一致。这个客户端**只有读的方法**：
会改店铺的请求等第 8 步，提交开关和“先存再交”做好以后才加。

代理只听店铺的：填了就只走代理，连不上就报错，不改成直连；没填就直连。
"""

import base64
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
from socksio.exceptions import SOCKSError

from server.core.settings import get_settings
from server.platforms.errors import (
    KeyRejected,
    OddReply,
    PlatformError,
    PlatformFault,
    ProxyDown,
    ProxyRejected,
    Unreachable,
)

logger = logging.getLogger(__name__)

#: SOCKS 的报错不在 httpx 的异常树上，要单独接。旧系统漏接过一次，两家店的代理断线让整条链停了
_NET_ERRORS = (httpx.TransportError, SOCKSError)
#: 代理明确拒绝的说法。认不准的一律当“暂时连不上”，因为那种会再试
_PROXY_REFUSED = ("username/password", "auth", "407")

#: 每家店每个接口的上限：(次数, 秒)。照搬旧系统核过的数，比官方上限低一成左右。
#: 没登记的接口直接报错。旧系统曾经放行没登记的，有个接口零限速跑了几个月。
#: 小时级、天级的（报表、提交）等用到时再登记，那些要把计数存进数据库。
RATE_LIMITS: dict[str, tuple[int, float]] = {
    "settings.partnerprofile": (40, 60.0),  # 官方 50/分钟
    "settings.shipnodes": (40, 60.0),  # 官方 50/分钟
    "orders.list": (3000, 60.0),  # 官方 5000/分钟
    "orders.get": (3000, 60.0),  # 官方 5000/分钟
    "items.list": (55, 60.0),  # 带条件，官方 60/分钟
    "items.list_nofilter": (250, 60.0),  # 不带条件，官方 300/分钟
    "inventory.list": (180, 60.0),  # 官方 200/分钟
}


@dataclass(frozen=True)
class Access:
    """连一家店要的东西。repr 里不露密钥。"""

    client_id: str
    client_secret: str = field(repr=False)
    #: 完整的代理网址，None 是直连
    proxy: str | None = field(default=None, repr=False)


@dataclass
class _Token:
    value: str
    expires_at: float
    secret: str


@dataclass(frozen=True)
class Reply:
    status: int
    data: Any


_tokens: dict[str, _Token] = {}
_token_lock = threading.Lock()
_pool: dict[str, httpx.Client] = {}
_pool_lock = threading.Lock()
_calls: dict[tuple[str, str], deque[float]] = {}
_calls_lock = threading.Lock()


def reset() -> None:
    """清掉令牌、连接和限速计数。测试用。"""
    with _pool_lock:
        for c in _pool.values():
            c.close()
        _pool.clear()
    _tokens.clear()
    _calls.clear()


def build_transport(proxy: str | None) -> httpx.BaseTransport:
    """单独成一个函数，测试在这里换成假的沃尔玛。"""
    return httpx.HTTPTransport(
        proxy=proxy,
        retries=2,
        http2=True,
        limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
    )


def _http(proxy: str | None) -> httpx.Client:
    key = proxy or ""
    with _pool_lock:
        client = _pool.get(key)
        if client is None or client.is_closed:
            client = httpx.Client(
                transport=build_transport(proxy), timeout=httpx.Timeout(30.0, connect=15.0)
            )
            _pool[key] = client
        return client


def _drop(proxy: str | None) -> None:
    """这条连接可能已经坏了，扔掉，下次重新建。"""
    with _pool_lock:
        client = _pool.pop(proxy or "", None)
    if client is not None:
        client.close()


def _net_error(proxy: str | None, e: Exception) -> PlatformError:
    text = f"{type(e).__name__}: {e}".lower()
    if proxy is None:
        return Unreachable()
    if any(mark in text for mark in _PROXY_REFUSED):
        return ProxyRejected()
    # 走代理时读超时，分不清是代理慢还是沃尔玛慢，也先让人看代理
    return ProxyDown()


def wait_turn(bucket: str, client_id: str) -> None:
    """这个接口这一分钟用满了就等。按店铺分开算，店和店不互相占。"""
    limit, window = RATE_LIMITS[bucket]
    while True:
        with _calls_lock:
            q = _calls.setdefault((client_id, bucket), deque())
            now = time.monotonic()
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) < limit:
                q.append(now)
                return
            pause = window - (now - q[0]) + 0.05
        time.sleep(pause)


def _retry_after(headers: httpx.Headers) -> float:
    """平台说几秒后再来就等几秒，最多 5 分钟；没说就等 1 分钟。"""
    try:
        return min(float(headers["retry-after"]), 300.0)
    except (KeyError, ValueError):
        pass
    text = headers.get("x-next-replenishment-time", "")
    try:
        at = float(text)
        at = at / 1000 if at > 1e12 else at
    except ValueError:
        try:
            at = datetime.fromisoformat(text).timestamp()
        except ValueError:
            return 60.0
    wait = at - time.time()
    return wait if 0 < wait < 300 else 60.0


class Walmart:
    """一家店的连接。retries 是 429、5xx、网络断开时自动再试几次；人在页面上等的时候调小。"""

    def __init__(self, access: Access, *, retries: int = 3) -> None:
        self.access = access
        self.retries = retries
        self.base = get_settings().walmart_base_url.rstrip("/")

    def token(self) -> str:
        a = self.access
        with _token_lock:
            kept = _tokens.get(a.client_id)
            # 密钥也要对得上：只换了密钥的时候，不能拿旧令牌说“连接正常”
            if kept and kept.secret == a.client_secret and time.time() < kept.expires_at:
                return kept.value
        basic = base64.b64encode(f"{a.client_id}:{a.client_secret}".encode()).decode()
        try:
            r = _http(a.proxy).post(
                f"{self.base}/v3/token",
                headers={
                    "Authorization": f"Basic {basic}",
                    "WM_SVC.NAME": "Walmart Marketplace",
                    "WM_QOS.CORRELATION_ID": str(uuid.uuid4()),
                    "WM_CONSUMER.ID": a.client_id,
                    "Accept": "application/json",
                },
                data={"grant_type": "client_credentials"},
            )
        except _NET_ERRORS as e:
            _drop(a.proxy)
            raise _net_error(a.proxy, e) from e
        # 凭证不对时沃尔玛回的是 400，不是 401。旧系统只认 401，一家店坏了整轮都算失败
        if r.status_code in (400, 401, 403):
            raise KeyRejected
        if r.status_code != 200:
            raise PlatformFault(r.status_code)
        try:
            body = r.json()
            value, lasts = str(body["access_token"]), int(body.get("expires_in", 900))
        except (ValueError, KeyError, TypeError) as e:
            raise OddReply("换令牌的返回里没有 access_token") from e
        with _token_lock:
            _tokens[a.client_id] = _Token(value, time.time() + lasts - 60, a.client_secret)
        return value

    def get(self, path: str, *, bucket: str, params: dict[str, Any] | None = None) -> Reply:
        """只会返回 200、204、400、404，其余都变成 PlatformError。

        400 和 404 各接口意思不一样（翻页位置过期、一单都没有），交给调用的地方判断。
        """
        a = self.access
        tries, renewed = 0, False
        while True:
            token = self.token()
            wait_turn(bucket, a.client_id)
            pause: float
            problem: PlatformError
            try:
                r = _http(a.proxy).get(
                    self.base + path,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "WM_SVC.NAME": "Walmart Marketplace",
                        "WM_QOS.CORRELATION_ID": str(uuid.uuid4()),
                        "WM_CONSUMER.ID": a.client_id,
                        "WM_SEC.ACCESS_TOKEN": token,
                        "Accept": "application/json",
                    },
                )
            except _NET_ERRORS as e:
                _drop(a.proxy)
                problem, pause = _net_error(a.proxy, e), min(2.0 ** (tries + 1), 10)
                if not problem.worth_retry:
                    raise problem from e
            else:
                if r.status_code == 401 and not renewed:
                    # 令牌可能被平台提前作废，换一个再试一次，只试一次
                    renewed = True
                    with _token_lock:
                        _tokens.pop(a.client_id, None)
                    continue
                if r.status_code in (401, 403):
                    raise KeyRejected
                if r.status_code in (200, 204, 400, 404):
                    return self._reply(path, r)
                problem = PlatformFault(r.status_code)
                if r.status_code == 429:
                    pause = _retry_after(r.headers)
                elif r.status_code >= 500:
                    pause = min(2.0**tries, 10)
                else:
                    raise problem
            if tries >= self.retries:
                raise problem
            tries += 1
            logger.info("%s 没成（%s），%.0f 秒后再试第 %d 次", path, problem.code, pause, tries)
            time.sleep(pause)

    @staticmethod
    def _reply(path: str, r: httpx.Response) -> Reply:
        if r.status_code == 400:
            logger.info("%s 返回 400：%s", path, r.text[:300])
            return Reply(400, None)
        if r.status_code != 200 or not r.content:
            return Reply(r.status_code, None)
        try:
            return Reply(200, r.json())
        except ValueError as e:
            raise OddReply(f"{path} 返回的不是 JSON") from e
