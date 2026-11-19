#!/usr/bin/env python3
"""评测入口。在仓库根目录执行: python eval/run_eval.py"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from insurance_assistant.eval_cli import main

if __name__ == "__main__":
    raise SystemExit(main())
