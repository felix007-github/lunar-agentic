"""固定记忆场景评测入口；默认离线，真实模式需显式指定。"""

import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lunar_api.loop.evaluation.runner import main

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
