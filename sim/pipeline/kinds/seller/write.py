"""按卖家搜怎么写进库。和按关键词搜是同一回事，只是问的是哪个卖家，所以用同一份。

也只有写进库这一半，没有 page.py。
"""

from sim.pipeline.kinds.keyword.write import VERSION, fresh, not_got, write

__all__ = ["VERSION", "fresh", "not_got", "write"]
