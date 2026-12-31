"""广告这几个接口能连多少次。"""

from sim.wiring.platforms import Limit

LIMITS = {
    "GET /ads": Limit(share=10, full=40, seconds=60),
    "PUT /ads/bid": Limit(share=10, full=40, seconds=60),
}
