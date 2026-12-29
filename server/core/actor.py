"""谁在做这件事。每个会改数据的动作第一个参数都是它。"""

from dataclasses import dataclass
from typing import Literal

Role = Literal["admin", "member"]


@dataclass(frozen=True)
class Actor:
    kind: Literal["user", "system"]
    user_id: int | None
    name: str
    superuser: bool = False
    #: 超级用户不属于任何团队
    team_id: int | None = None
    role: Role | None = None


SYSTEM = Actor(kind="system", user_id=None, name="系统")
