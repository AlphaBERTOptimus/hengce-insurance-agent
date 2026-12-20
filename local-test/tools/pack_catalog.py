"""把 kb/catalog.db 打包成 kb/catalog.db.gz 分片（每片 <20MB，单文件推不上 GitHub Blob API）。

补库/入库后运行：python3 tools/pack_catalog.py
生成 catalog.db.gz.part01、part02…，删除旧分片与旧单文件 catalog.db.gz。
服务端启动时 catalog.connect 会自动按序拼接分片并解压。
"""
from __future__ import annotations

import gzip
import shutil
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "kb" / "catalog.db"
GZ = ROOT / "kb" / "catalog.db.gz"
PART_SIZE = 15 * 1024 * 1024  # 15MB/片，留足余量（Blob API 上限约 20-40MB 区间实测 42MB 失败）


def main() -> None:
    if not DB.exists():
        raise SystemExit(f"找不到 {DB}，先启动一次服务或入库生成原库")
    # WAL 里未落盘的入库数据不在 .db 文件里，打包前必须 checkpoint，否则分片是旧库
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.commit()
    conn.close()
    with tempfile.NamedTemporaryFile(dir=DB.parent, suffix=".gz.tmp", delete=False) as raw:
        tmp = Path(raw.name)
        with open(DB, "rb") as src, gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                                                   fileobj=raw, mtime=0) as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
    for old in list(DB.parent.glob("catalog.db.gz.part*")) + [GZ]:
        old.unlink(missing_ok=True)
    total = tmp.stat().st_size
    parts = []
    with open(tmp, "rb") as src:
        i = 1
        while True:
            chunk = src.read(PART_SIZE)
            if not chunk:
                break
            part = DB.parent / f"catalog.db.gz.part{i:02d}"
            part.write_bytes(chunk)
            parts.append(part)
            i += 1
    tmp.unlink()
    print(f"{DB.name} {DB.stat().st_size / 1e6:.1f}MB -> gz {total / 1e6:.1f}MB，"
          f"{len(parts)} 片：" + "、".join(f"{p.name} {p.stat().st_size / 1e6:.1f}MB" for p in parts))


if __name__ == "__main__":
    main()
