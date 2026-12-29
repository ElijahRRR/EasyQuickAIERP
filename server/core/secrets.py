"""店铺密钥和代理密码的加密。原文只在调平台接口的那一刻出现，不进日志，不返回给网页。"""

from cryptography.fernet import Fernet, InvalidToken

from server.core.settings import get_settings


class SecretUnreadable(Exception):
    """主密钥换过或者丢了，存的内容解不开。"""


def _box() -> Fernet:
    return Fernet(get_settings().secret_key.get_secret_value())


def seal(text: str) -> bytes:
    return _box().encrypt(text.encode())


def unseal(data: bytes) -> str:
    try:
        return _box().decrypt(bytes(data)).decode()
    except InvalidToken as e:
        raise SecretUnreadable("主密钥对不上，解不开存下的凭证") from e


def tail(text: str) -> str:
    """只露头尾，用来认是哪一份。"""
    return text if len(text) <= 8 else f"{text[:4]}…{text[-4:]}"
