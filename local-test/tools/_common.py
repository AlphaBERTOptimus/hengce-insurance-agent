import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEFAULT_CATALOG = os.environ.get("ZHIQUAN_CATALOG") or os.environ.get("HENGCE_CATALOG") or str(ROOT / "kb" / "catalog.db")
