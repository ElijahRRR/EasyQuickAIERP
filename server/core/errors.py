"""给人看的错误。message 直接显示在页面上，所以要写成人能照着做的一句话。"""


class UserError(Exception):
    """人能处理的错误。"""

    status = 400

    def __init__(self, code: str, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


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
