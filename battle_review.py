import sys as _sys
if __name__ == "__main__":
    # python3 battle_review.py [--since ...]：轉發到實體檔的命令列（唯讀檢討）。要在 import 實體檔之前做，
    # 否則 runpy 會因為模組已在 sys.modules 而警告。
    import runpy as _runpy
    _runpy.run_module("ms.battle.review", run_name="__main__")
    raise SystemExit(0)
from ms.battle import review as _mod
_sys.modules[__name__] = _mod
