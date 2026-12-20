"""把 kb/catalog.db 打包成 kb/catalog.db.gz（仓库只存 gz，原库太大推不上 GitHub）。

补库/入库后运行：python3 tools/pack_catalog.py
服务端启动时 catalog.connect 会在 db 缺失或 gz 更新时自动解压。
"""
from __future__ import annotations

import gzip
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "kb" / "catalog.db"
GZ = ROOT / "kb" / "catalog.db.gz"


def main() -> None:
    if not DB.exists():
        raise SystemExit(f"找不到 {DB}，先启动一次服务或入库生成原库")
    with open(DB, "rb") as src, open(GZ, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=raw, mtime=0) as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
    print(f"{DB.name} {DB.stat().st_size / 1e6:.1f}MB -> {GZ.name} {GZ.stat().st_size / 1e6:.1f}MB")


if __name__ == "__main__":
    main()
