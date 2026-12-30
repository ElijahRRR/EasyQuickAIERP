"""别的模块只能引用这个文件。"""

from sim.wiring.modules.catalog.operations import apply_offers
from sim.wiring.modules.catalog.service import titles

__all__ = ["apply_offers", "titles"]
