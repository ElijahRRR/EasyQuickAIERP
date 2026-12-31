"""别的模块只能引用这个文件。

放一条之前先问 can，不会做的就不给按钮。放了以后听 submit.settled，再拿编号问 results。
"""

from sim.wiring.modules.submit.operations import can, put
from sim.wiring.modules.submit.service import results

__all__ = ["can", "put", "results"]
