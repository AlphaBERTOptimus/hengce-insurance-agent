#!/usr/bin/env python3
"""产品下架监控 CLI：migrate / backfill / seed / report。

默认只在本地 kb/catalog.db 的副本上操作（原库只读、不写），
加 --apply 才真正写入目标库。report 默认在副本上先跑迁移+存量回填+
源登记再出分布，所以不写原库也能看到迁移后的状态分布。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core import product_status as ps  # noqa: E402

DEFAULT_DB = ROOT / "kb" / "catalog.db"


def _connect(db: Path, apply: bool):
    """apply 时直连目标库；否则复制一份到临时文件操作，原库不动。"""
    if not db.exists():
        raise SystemExit(f"库不存在：{db}（catalog.db 由分片解压生成，先启动一次服务或检查路径）")
    if apply:
        return sqlite3.connect(db), None
    tmp = tempfile.NamedTemporaryFile(prefix="catalog-status-", suffix=".db", delete=False)
    tmp.close()
    shutil.copyfile(db, tmp.name)
    return sqlite3.connect(tmp.name), Path(tmp.name)


def _print_report(conn) -> dict:
    dist = ps.status_distribution(conn)
    baseline = ps.baseline_queue(conn)
    coverage = ps.source_coverage(conn)
    report = {
        "distribution": dist,
        "baseline_queue": baseline,
        "baseline_total": sum(x["count"] for x in baseline),
        "source_coverage": coverage,
        "latest_checked_at": ps.latest_checked_at(conn),
        "footer": ps.footer_label(conn),
    }
    print("状态分布：")
    for state in ps.STATES:
        print(f"  {state}: {dist[state]}")
    print(f"  total: {dist['total']}")
    print(f"unknown 基线队列（sales_status 为空）共 {report['baseline_total']} 款：")
    for item in baseline:
        tag = f"优先{item['priority']}" if item["priority"] else "  -  "
        print(f"  [{tag}] {item['insurer']}: {item['count']}")
    print("源登记覆盖："
          f"共 {coverage['total']} 家，方式 {coverage['by_method']}，"
          f"已登记 URL {coverage['with_url']} 家，manual 待登记 {coverage['manual_pending']} 家")
    print(f"报告页脚：{report['footer']}（latest_checked_at={report['latest_checked_at']}）")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="产品下架监控（默认副本操作，--apply 才写原库）")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="catalog.db 路径")
    parser.add_argument("--apply", action="store_true", help="真正写入目标库（默认只操作副本）")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("command", choices=["migrate", "backfill", "seed", "report"])
    args = parser.parse_args(argv)

    db = Path(args.db)
    conn, tmp_path = _connect(db, args.apply)
    try:
        mode = "写入原库" if args.apply else "副本试运行（原库未改动）"
        if args.command == "migrate":
            result = {"mode": mode, **ps.ensure_status_schema(conn)}
        elif args.command == "backfill":
            result = {"mode": mode, **ps.backfill(conn)}
        elif args.command == "seed":
            result = {"mode": mode, **ps.seed_sources(conn)}
        else:  # report：副本上补齐迁移/回填/登记后出分布；--apply 时同样落库
            ps.backfill(conn)
            ps.seed_sources(conn)
            if args.json:
                result = {"mode": mode,
                          "distribution": ps.status_distribution(conn),
                          "baseline_queue": ps.baseline_queue(conn),
                          "source_coverage": ps.source_coverage(conn),
                          "latest_checked_at": ps.latest_checked_at(conn),
                          "footer": ps.footer_label(conn)}
            else:
                print(f"[{mode}] {db}")
                _print_report(conn)
                return 0
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"[{mode}] {args.command}: {json.dumps(result, ensure_ascii=False)}")
        return 0
    finally:
        conn.close()
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
