"""把现有 30 款（免费版范围）导入目录库，并把说明书 / 条款正文和责任免除 / 给付比例要点切段入库。

用法：python3 tools/import_free30.py [--catalog kb/catalog.db]
数据来源（都在本机，不上网）：
  kb/catalog_free30.csv     目录（复制自 /workspace/hengce-free30）
  kb/md/<id>-manual.md      产品说明书切段（复制自 /workspace/hengce-test-site/kb/md）
  kb/md/<id>-clause.md      保险条款切段
  kb/fields/<id>-fields.md  责任免除 / 给付比例要点（复制自 /workspace/hengce-free30/fields/kb_fields）
"""
import argparse

from _common import DEFAULT_CATALOG, ROOT
from hengce_core import catalog as cat

ap = argparse.ArgumentParser()
ap.add_argument("--catalog", default=DEFAULT_CATALOG)
a = ap.parse_args()

conn = cat.connect(a.catalog)
rows = cat.read_csv(ROOT / "kb" / "catalog_free30.csv")
conn.execute("BEGIN")
for r in rows:
    pid = cat.upsert_product(conn, r, free_tier=1, is_test=0)
    for kind, doctype, url in (("manual", "产品说明书", r["manual_url"]), ("clause", "保险条款", r["clause_url"])):
        f = ROOT / "kb" / "md" / f"{pid}-{kind}.md"
        if f.exists():
            cat.ingest_document(conn, pid, doctype, f, source_url=url)
    f = ROOT / "kb" / "fields" / f"{pid}-fields.md"
    if f.exists():
        cat.ingest_document(conn, pid, "条款要点", f, kind="field")
    cat.refresh_status(conn, pid)
cat.bump(conn)
conn.execute("COMMIT")
s = cat.stats(conn)
print(f"目录：{s['catalog_products']} 款（{s['insurers']} 家保险公司），已入库正文 {s['kb_products']} 款，"
      f"免费版范围 {s['free_tier_products']} 款，段落 {s['passages']} 个；"
      f"责任免除要点 {s['exclusion_in_kb']} 款，给付比例要点 {s['ratio_in_kb']} 款")
for r in conn.execute("SELECT product_id, product_name, ratio_status FROM products WHERE ratio_status!='已入库' AND is_test=0"):
    print(f"  给付比例：{r[0]} {r[1]} → {r[2]}")
