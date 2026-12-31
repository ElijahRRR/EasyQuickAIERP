"""按平台的代号找到它的文件。只给旁边的 read.py、send.py、limits.py 用。"""

import importlib
from functools import cache
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).parent


@cache
def find(platform: str, file: str) -> list[ModuleType]:
    """这一家的 read.py（或 send.py），和它下面每个小文件夹里的。"""
    if not (HERE / platform).is_dir():
        raise LookupError(f"platforms/ 下面没有 {platform}")
    found = [HERE / platform / f"{file}.py", *sorted((HERE / platform).glob(f"*/{file}.py"))]
    names = [".".join(p.relative_to(HERE).with_suffix("").parts) for p in found if p.exists()]
    return [importlib.import_module(f"{__package__}.{name}") for name in names]
