#!/usr/bin/env python3
"""校验 kb/structured 里第一批条目：引文必须是条款原文的连续切片，数值必须能在引文里逐字找到。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core.clause_struct import STATUS_IN, file_magic_ok, sha256_file, validate_items  # noqa: E402

BANNED = ("\u9ec4\u6e58\u5f71",) + tuple(
    part.strip() for part in (os.environ.get("ZHIQUAN_BANNED_TERMS") or os.environ.get("HENGCE_BANNED_TERMS") or "").split(",") if part.strip()
)


def main() -> int:
    folder = ROOT / "kb" / "structured"
    errors = []
    files = sorted(folder.glob("HC-F30-*.json"))
    if not files:
        print("没有结构化文件")
        return 1
    for path in files:
        doc = json.loads(path.read_text(encoding="utf-8"))
        text_path = ROOT / doc["source_text"]["text_file"]
        text = text_path.read_text(encoding="utf-8")
        if sha256_file(text_path) != doc["source_text"]["text_sha256"]:
            errors.append(f"{doc['product_id']} 条款正文哈希不一致")
        errors.extend(f"{doc['product_id']} {e}" for e in validate_items(text, doc["items"]))
        for f in doc["files"]:
            if f["status"] != STATUS_IN:
                if f["url"]:
                    errors.append(f"{doc['product_id']} {f['kind']} 标了缺失却写了链接")
                continue
            raw = ROOT / f["filename"]
            if not raw.exists() or sha256_file(raw) != f["sha256"] or not file_magic_ok(raw):
                errors.append(f"{doc['product_id']} {f['kind']} 原始文件对不上")
            if not f["url"].startswith("https://"):
                errors.append(f"{doc['product_id']} {f['kind']} 没有官网链接")
        blob = json.dumps({k: v for k, v in doc.items() if k != "items"}, ensure_ascii=False)
        for bad in BANNED:
            if bad in blob:
                errors.append(f"{doc['product_id']} 非引文字段出现 {bad}")
    if errors:
        print("\n".join(errors))
        return 1
    print(f"通过 {len(files)} 款")
    return 0


if __name__ == "__main__":
    sys.exit(main())
