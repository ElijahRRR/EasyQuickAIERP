"""只看的接口，哪一块都能用：read.of(这家店的平台).pull_orders(店)。

没有一张总名单。名字对不对得上，由 checks.py 对账：问的要有平台会做，平台写了的要有人问。
"""

from collections.abc import Callable
from types import ModuleType
from typing import Any

from sim.wiring.platforms import NO, Cell
from sim.wiring.platforms.find import find


class _Platform:
    def __init__(self, files: list[ModuleType]) -> None:
        self._files = files

    def __getattr__(self, name: str) -> Callable[..., Any]:
        return next((getattr(f, name) for f in self._files if hasattr(f, name)), lambda *_: NO)


def of(platform: str) -> _Platform:
    return _Platform(find(platform, "read"))


def can(platform: str, name: str) -> bool:
    """有没有这件事。没有的，定时不去排它。"""
    return any(hasattr(f, name) for f in find(platform, "read"))


def form(platform: str) -> tuple[Cell, ...]:
    """登记这一家的店，要填哪几格。"""
    cells: tuple[Cell, ...] = find(platform, "form")[0].FORM
    return cells
