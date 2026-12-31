"""沃尔玛每个接口能连多少次。小样里的数是编的，真的那份旁边注明官方数字。"""

from sim.wiring.platforms import Limit

LIMITS = {
    "GET /orders": Limit(share=600, full=3000, seconds=60),
    "PUT /price": Limit(share=20, full=80, seconds=60),
    "DELETE /items": Limit(share=20, full=80, seconds=60),
}
