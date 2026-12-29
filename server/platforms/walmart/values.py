"""把沃尔玛返回的值变成能用的。读不出来一律是 None，不是 0，也不是空字符串。"""

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

#: 沃尔玛的时间字段会回垃圾值，解析出来是 1969、1970 年。早于这一天的当没有
OLDEST = datetime(2020, 1, 1, tzinfo=UTC)


def as_list(v: Any) -> list[Any]:
    """只有一个元素时，沃尔玛有时不包成列表。"""
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def as_dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def text(v: Any) -> str | None:
    s = str(v).strip() if v is not None else ""
    return s or None


def money(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def whole(v: Any) -> int | None:
    d = money(v)
    return int(d) if d is not None and d.is_finite() else None


def when(v: Any) -> datetime | None:
    """毫秒数或者 ISO 文字。早于 2020 年的当没有。"""
    if v is None or v == "":
        return None
    try:
        if isinstance(v, int | float) or str(v).lstrip("-").isdigit():
            at = datetime.fromtimestamp(float(v) / 1000, tz=UTC)
        else:
            at = datetime.fromisoformat(str(v))
            at = at if at.tzinfo else at.replace(tzinfo=UTC)
    except (ValueError, OSError, OverflowError):
        return None
    return at if at >= OLDEST else None
