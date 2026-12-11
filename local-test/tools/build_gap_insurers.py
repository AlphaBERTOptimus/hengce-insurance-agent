"""从知识库目录生成介绍页保险公司名单。只收录已入库、非测试产品的 insurer 字段，不改写名称。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "kb" / "catalog.db"
OUT = ROOT / "web" / "gap-insurers.json"


def insurers(db_path: Path = DB) -> list[str]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT insurer
            FROM products
            WHERE kb_status = '已入库' AND IFNULL(is_test, 0) = 0 AND insurer <> ''
            ORDER BY insurer
            """
        ).fetchall()
    finally:
        conn.close()
    return [row[0] for row in rows]


def main() -> None:
    names = insurers()
    payload = {
        "source": "local-test/kb/catalog.db",
        "filter": "kb_status = 已入库 AND is_test = 0",
        "field": "products.insurer",
        "insurers": names,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(names)} insurers to {OUT.name}")


if __name__ == "__main__":
    main()
