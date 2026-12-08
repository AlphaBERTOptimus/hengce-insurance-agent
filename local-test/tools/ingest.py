"""按保险公司扩充：把本地 PDF 或已转好的 markdown / txt 登记到目录并切段入库。不联网、不下载。

单款：
  python3 tools/ingest.py --insurer "某某人寿保险有限公司" --name "某某终身重大疾病保险" --category 重疾 \\
      --manual 说明书.pdf --clause 条款.pdf [--fields 要点.md] [--filing-no ...] [--manual-url ...] [--clause-url ...]

一家保司一批（推荐）：
  python3 tools/ingest.py --batch 某某人寿.csv --docs-dir 某某人寿/
  CSV 列 = catalog_free30 的目录字段（product_id 可空，自动编号 HC-P-000001…）
           + manual_file, clause_file, fields_file（相对 --docs-dir 的文件名，可空）

新入库的产品默认 free_tier=0（只有专业版能查到）。--free-tier 只在调整免费版 30 款时使用。
--test-sample 用于测试样例产品（目录统计里不计入）。
"""
import argparse
import sys
from pathlib import Path

from _common import DEFAULT_CATALOG
from hengce_core import catalog as cat


def ingest_one(conn, row: dict, files: dict, free_tier: int, is_test: int) -> str:
    pid = cat.upsert_product(conn, row, free_tier=free_tier, is_test=is_test)
    for key, doctype, kind, url in (("manual", "产品说明书", "text", row.get("manual_url", "")),
                                    ("clause", "保险条款", "text", row.get("clause_url", "")),
                                    ("fields", "条款要点", "field", "")):
        f = files.get(key)
        if not f:
            continue
        f = Path(f)
        if not f.exists():
            print(f"  ! 文件不存在：{f}", file=sys.stderr)
            continue
        res = cat.ingest_document(conn, pid, doctype, f, kind=kind, source_url=url)
        flag = "（文字层太少，像扫描件，需 OCR 后重新入库）" if res["ocr_needed"] and not res["passages"] else ""
        print(f"  {pid} {doctype}：{res['passages']} 段{flag}")
    cat.refresh_status(conn, pid)
    st = conn.execute("SELECT kb_status, exclusion_status, ratio_status FROM products WHERE product_id=?", (pid,)).fetchone()
    print(f"  → {pid} 《{row['product_name']}》正文 {st[0]}；责任免除 {st[1]}；给付比例 {st[2]}")
    return pid


def main():
    from hengce_core.banned_terms import enforce_repo_scan

    enforce_repo_scan()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--catalog", default=DEFAULT_CATALOG)
    ap.add_argument("--batch"); ap.add_argument("--docs-dir", default=".")
    for c in cat.CATALOG_COLUMNS:
        if c not in ("product_name",):
            ap.add_argument("--" + c.replace("_", "-"), dest=c, default="")
    ap.add_argument("--name", dest="product_name", default="")
    ap.add_argument("--manual"); ap.add_argument("--clause"); ap.add_argument("--fields")
    ap.add_argument("--free-tier", action="store_true")
    ap.add_argument("--test-sample", action="store_true")
    a = ap.parse_args()
    conn = cat.connect(a.catalog)
    conn.execute("BEGIN")
    n = 0
    if a.batch:
        d = Path(a.docs_dir)
        for row in cat.read_csv(Path(a.batch)):
            files = {k: (d / row[k + "_file"]) if row.get(k + "_file") else None for k in ("manual", "clause", "fields")}
            ingest_one(conn, row, files, a.free_tier, int(a.test_sample)); n += 1
    else:
        if not (a.insurer and a.product_name):
            ap.error("需要 --insurer 和 --name，或使用 --batch")
        row = {c: getattr(a, c) for c in cat.CATALOG_COLUMNS}
        row["source"] = row["source"] or "本地文件入库"
        ingest_one(conn, row, {"manual": a.manual, "clause": a.clause, "fields": a.fields}, a.free_tier, int(a.test_sample)); n += 1
    cat.bump(conn)
    conn.execute("COMMIT")
    s = cat.stats(conn)
    print(f"完成 {n} 款。目录 {s['catalog_products']} 款 / 已入库 {s['kb_products']} 款 / 免费版范围 {s['free_tier_products']} 款"
          + (f"（另有测试样例 {s['test_products']} 款）" if s["test_products"] else ""))


if __name__ == "__main__":
    main()
