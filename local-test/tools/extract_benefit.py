"""从保险公司官方产品说明书 PDF（pdftotext -layout）还原「利益演示」表里的年度现金价值，写成 kb/benefit/<产品编号>.json。

只收录能可靠还原的产品：
- 说明书 PDF 在本机，文字层完整，pdftotext -layout 能按行对齐；
- 每一行都能通过自检：已达年龄 = 投保年龄 + 保单年度；累计保费 = 年交保费 × min(年度, 交费年数)；交费期后当年度保费为「-」。
任何一项自检不过，就不写文件（该产品在工作台显示「尚未收录」）。

说明书里的利益演示只对应一个示例条件（某个年龄 / 性别 / 交费期 / 保额），这里只记录这一组，不外推到其他年龄。

用法：python3 tools/extract_benefit.py [--pdf-dir /workspace/hengce-free30/pdfs] [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kb" / "benefit"

# 每款人工核对过表头列序后登记。cv_col = 现金价值在数字列里的序号（0 起，按行内数字顺序）。
SPECS = {
    "HC-F30-07": {
        "pages": (3, 4), "cv_col": 7, "ncols": 8,
        "age": 40, "gender": "男", "pay_years": 10, "pay_mode": "年交", "premium": 49140, "sum_assured": 1000000,
        "insured": "英先生", "columns": "保单年度｜年末已达年龄｜当年度保险费｜累计保险费｜身故保险金｜重大自然灾害意外身故保险金｜航空公共交通工具意外身故保险金｜现金价值",
        "timing": "说明书注明：当年度保险费、累计保险费为期初值，现金价值为期末值。",
    },
    "HC-F30-15": {
        "pages": (4, 4), "cv_col": 4, "ncols": 6,
        "age": 40, "gender": "男", "pay_years": 10, "pay_mode": "年交", "premium": 58660, "sum_assured": 1000000,
        "insured": "李某", "columns": "保单年度｜已达年龄｜各年度保险费｜累计保险费｜现金价值｜身故保险金",
        "timing": "说明书未写明期初 / 期末；测算按保费年初交、现金价值为年末值处理（与常见说明书口径一致）。",
    },
}

ROW = re.compile(r"^\s*(\d{1,3})\s+(\d{1,3})\s+(.*)$")


def num(tok: str):
    return None if tok in ("-", "—") else int(tok.replace(",", ""))


def parse(pid: str, pdf: Path) -> dict:
    s = SPECS[pid]
    txt = subprocess.run(["pdftotext", "-f", str(s["pages"][0]), "-l", str(s["pages"][1]), "-layout", str(pdf), "-"],
                         capture_output=True, text=True, check=True).stdout
    rows, errors = [], []
    for line in txt.splitlines():
        m = ROW.match(line)
        if not m:
            continue
        toks = [m.group(1), m.group(2)] + m.group(3).split()
        if len(toks) != s["ncols"] or not all(re.fullmatch(r"[\d,]+|-", t) for t in toks):
            continue
        year, age = int(toks[0]), int(toks[1])
        prem, cum, cv = num(toks[2]), num(toks[3]), num(toks[s["cv_col"]])
        if age != s["age"] + year:
            errors.append(f"第 {year} 年：已达年龄 {age} ≠ {s['age']}+{year}")
        want_cum = s["premium"] * min(year, s["pay_years"])
        if cum != want_cum:
            errors.append(f"第 {year} 年：累计保费 {cum} ≠ {want_cum}")
        want_prem = s["premium"] if year <= s["pay_years"] else None
        if prem != want_prem:
            errors.append(f"第 {year} 年：当年度保费 {prem} ≠ {want_prem}")
        if cv is None:
            errors.append(f"第 {year} 年：现金价值缺失")
        rows.append({"year": year, "age": age, "premium": prem or 0, "cum_premium": cum, "cash_value": cv})
    years = [r["year"] for r in rows]
    if years != sorted(set(years)) or not years or years[0] != 1:
        errors.append(f"保单年度不连续或重复：{years}")
    if any(y not in years for y in range(1, s["pay_years"] + 1)):
        errors.append("交费期内年度不全")
    return {"rows": rows, "errors": errors}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-dir", default="/workspace/hengce-free30/pdfs")
    ap.add_argument("--catalog", default=str(ROOT / "kb" / "catalog.db"))
    ap.add_argument("--check", action="store_true", help="只校验，不写文件；与已有 json 不一致时报错")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from hengce_core import catalog as cat
    c = cat.connect(a.catalog)
    bad = 0
    for pid, s in SPECS.items():
        pdf = Path(a.pdf_dir) / f"{pid}_manual.pdf"
        if not pdf.exists():
            print(f"{pid}: 找不到 {pdf}，跳过"); bad += 1; continue
        res = parse(pid, pdf)
        if res["errors"]:
            print(f"{pid}: 自检不通过，不收录：" + "；".join(res["errors"])); bad += 1; continue
        m = c.execute("SELECT * FROM products WHERE product_id=?", (pid,)).fetchone()
        doc = {
            "product_id": pid, "product_name": m["product_name"], "insurer": m["insurer"], "filing_no": m["filing_no"],
            "condition": {k: s[k] for k in ("age", "gender", "pay_years", "pay_mode", "premium", "sum_assured", "insured")},
            "rows": res["rows"],
            "source": {"doc": "产品说明书 · 二、利益演示", "url": m["manual_url"], "pages": list(s["pages"]),
                       "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(), "columns": s["columns"], "timing": s["timing"],
                       "method": "pdftotext -layout 按行还原，逐行自检年龄、累计保费、交费期后保费为「-」"},
            "scope": f"仅为说明书示例：{s['age']} 周岁{s['gender']}性、{s['pay_mode']} {s['pay_years']} 年、年交保费 {s['premium']:,} 元。其他年龄 / 性别 / 交费期没有收录现金价值表，不外推。",
        }
        path = OUT / f"{pid}.json"
        if a.check:
            old = json.loads(path.read_text("utf-8")) if path.exists() else None
            ok = old and old["rows"] == doc["rows"] and old["condition"] == doc["condition"]
            print(f"{pid}: {'一致' if ok else '与已存文件不一致'}（{len(doc['rows'])} 行）"); bad += 0 if ok else 1
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), "utf-8")
            print(f"{pid}: 写入 {path.relative_to(ROOT)}（{len(doc['rows'])} 行）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
