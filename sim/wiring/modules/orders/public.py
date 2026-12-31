"""别的模块只能引用这个文件。现在没有别的模块用，只有定时来问要拉哪几家店。"""

from sim.wiring.modules.orders.service import to_pull

__all__ = ["to_pull"]
