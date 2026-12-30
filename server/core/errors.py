"""给人看的错误。message 直接显示在页面上，所以要写成人能照着做的一句话。"""

from collections.abc import Sequence
from typing import Any


class UserError(Exception):
    """人能处理的错误。"""

    status = 400

    def __init__(self, code: str, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class BadForm(UserError):
    """填的内容形状不对。默认的报错会把填的原样返回，里面可能有店铺密钥，所以只说哪一项。"""

    status = 422

    def __init__(self, errors: Sequence[Any]) -> None:
        first = errors[0]
        where = [str(x) for x in first["loc"] if x not in ("body", "query", "path", "header")]
        message = str(first["msg"]).removeprefix("Value error, ")
        known = first["type"] == "value_error"  # 我们自己写的话，直接能给人看
        super().__init__(
            "bad_form",
            message if known else "有一项填得不对",
            field=".".join(where) or None,
        )


class NotSignedIn(UserError):
    status = 401

    def __init__(self, message: str = "请先登录") -> None:
        super().__init__("not_signed_in", message)


class NotAllowed(UserError):
    status = 403

    def __init__(self, message: str) -> None:
        super().__init__("not_allowed", message)


class NotFound(UserError):
    """不存在，或者不在你能看的范围里。两种情况返回一样的话，不透露别的团队有没有。"""

    status = 404

    def __init__(self, message: str = "没找到，可能已经被删掉") -> None:
        super().__init__("not_found", message)


class Conflict(UserError):
    status = 409
