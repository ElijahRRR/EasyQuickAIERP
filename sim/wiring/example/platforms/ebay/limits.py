"""eBay 每个接口能连多少次。"""

from sim.wiring.platforms import Limit

LIMITS = {"POST /bulk_update_price_quantity": Limit(share=20, full=80, seconds=60)}
