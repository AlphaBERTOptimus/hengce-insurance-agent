#!/usr/bin/env python3
"""从 kb/sources 里已保存的条款原文生成结构化条目、校验并写入 kb/structured。

不联网。条款引文只从条款 txt 里切片。费率表、现金价值表保留原始文件。
"""
from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core.clause_struct import (  # noqa: E402
    STATUS_GAP,
    STATUS_IN,
    file_magic_ok,
    parse_items,
    sha256_file,
    validate_items,
    write_db,
)

BATCH = ("HC-F30-01", "HC-F30-02", "HC-F30-03", "HC-F30-04", "HC-F30-05",
         "HC-F30-06", "HC-F30-07", "HC-F30-08", "HC-F30-09", "HC-F30-10",
         "HC-F30-11", "HC-F30-12", "HC-F30-13", "HC-F30-14", "HC-F30-15",
         "HC-F30-16", "HC-F30-17", "HC-F30-18", "HC-F30-19", "HC-F30-20",
         "HC-F30-21", "HC-F30-22", "HC-F30-23", "HC-F30-24", "HC-F30-25",
         "HC-F30-26", "HC-F30-27", "HC-F30-28", "HC-F30-29", "HC-F30-30")

# 目录里原来没有、这次在保司公开信息披露页上找到的文件。
FOUND = {
    "HC-F30-10": {"现金价值表": "https://www.generalichina.com/u/cms/www/202609/16093928miv1.xls"},
    "HC-F30-11": {
        "费率表": "https://www.generalichina.com/u/cms/www/202604/02094803nfu7.xlsx",
        "现金价值表": "https://www.generalichina.com/u/cms/www/202604/02094813ajqx.xls",
    },
    "HC-F30-14": {"现金价值表": "https://www.generalichina.com/u/cms/www/202604/01100138y7ag.xlsx"},
    "HC-F30-18": {"现金价值表": "https://www.generalichina.com/u/cms/www/202604/291414030cgt.xls"},
    "HC-F30-16": {"现金价值表": "https://www.generalichina.com/u/cms/www/202611/20123907iu9p.xls"},
    "HC-F30-15": {
        "费率表": "https://www.generalichina.com/u/cms/www/202609/071552275cbl.xlsx",
        "现金价值表": "https://www.generalichina.com/u/cms/www/202609/07155232l6ny.xls",
    },
}

MISSING_REASON = {
    ("HC-F30-04", "现金价值表"): "中英人寿在售产品信息公开页（list-4.shtml）该产品只挂条款、产品说明书、费率表，没有现金价值表。未编造链接。",
    ("HC-F30-10", "费率表"): "中意人寿该产品公开信息披露页没有名为费率表的文件，挂出的是「基本保险金额表」（每1,000元保险费）。未把金额表改称为费率表。",
    ("HC-F30-12", "现金价值表"): "中意人寿该产品公开信息披露页只挂条款、产品说明书、费率表，没有现金价值表。",
    ("HC-F30-05", "现金价值表"): "中英人寿在售产品信息公开页该产品只挂条款、产品说明书、费率表，没有现金价值表。",
    ("HC-F30-13", "现金价值表"): "中意人寿该产品公开信息披露页只挂条款、产品说明书、费率表，没有现金价值表。",
    ("HC-F30-17", "现金价值表"): "中意人寿该产品公开信息披露页只挂条款、产品说明书、费率表，没有现金价值表。",
    ("HC-F30-16", "费率表"): "中意人寿该产品公开信息披露页没有名为费率表的文件，挂出的是「基本保险金额表」。未把金额表改称为费率表。",
    ("HC-F30-22", "费率表"): "中信保诚在售产品页该产品的「产品费率表」链接是空的（/uploadfiles/），页面脚本会去掉这项。没有可下载的正式文件。",
    ("HC-F30-22", "现金价值表"): "中信保诚在售产品页该产品的「现金价值全表」链接是空的（/uploadfiles/），页面脚本会去掉这项。没有可下载的正式文件。",
    ("HC-F30-25", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-25", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-26", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-26", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-27", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-27", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-28", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-28", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-29", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-29", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-30", "费率表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有费率表。个人养老金和新型产品栏目也没有。未编造链接。",
    ("HC-F30-30", "现金价值表"): "同方全球公开信息披露「互联网保险」栏目该产品只挂条款 PDF，没有现金价值表。个人养老金和新型产品栏目也没有。未编造链接。",
}

# 文本层读不出来、OCR 抽查也没对上的，写明原因，不把转写当正文。
TEXT_NOTES = {
    ("HC-F30-02", "费率表"): (
        "原始 PDF 已保存。文本层没有 Unicode 映射，抽出的文字不是可读中文。"
        "另用 300dpi 渲染第一页后做 OCR，抽查年龄 0 岁、1 岁的若干格，OCR 与画面读数不一致，转写不入库。"
    ),
}

# 披露页上的其他正式表。kind 用页面上的名称，不改叫费率表。
EXTRA = {
    "HC-F30-10": [{
        "kind": "基本保险金额表",
        "stem": "basic_amount",
        "url": "https://www.generalichina.com/u/cms/www/202609/160939225ujm.pdf",
    }],
    "HC-F30-16": [{
        "kind": "基本保险金额表",
        "stem": "basic_amount",
        "url": "https://www.generalichina.com/u/cms/www/202611/20123857zg53.pdf",
    }],
}


def _catalog_rows() -> dict[str, dict]:
    path = ROOT / "kb" / "catalog_free30.csv"
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            rows[row["product_id"]] = row
    return rows


def _pdftotext(pdf: Path, dest: Path) -> None:
    subprocess.check_call(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), str(dest)])


def _dump_table(path: Path, dest: Path) -> None:
    lines = [f"# 单元格转写，原始文件 {path.name}。利益演示未使用这份转写。"]
    if path.suffix.lower() == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        for ws in wb.worksheets:
            lines.append(f"# sheet\t{ws.title}")
            for row in ws.iter_rows(values_only=True):
                vals = []
                for value in row:
                    if value is None:
                        vals.append("")
                    elif isinstance(value, float) and value.is_integer():
                        vals.append(str(int(value)))
                    else:
                        vals.append(str(value))
                if any(vals):
                    lines.append("\t".join(vals))
        wb.close()
    else:
        import xlrd
        book = xlrd.open_workbook(str(path))
        for sheet in book.sheets():
            lines.append(f"# sheet\t{sheet.name}")
            for r in range(sheet.nrows):
                vals = []
                for c in range(sheet.ncols):
                    value = sheet.cell_value(r, c)
                    if value == "":
                        vals.append("")
                    elif isinstance(value, float) and value.is_integer():
                        vals.append(str(int(value)))
                    else:
                        vals.append(str(value))
                if any(vals):
                    lines.append("\t".join(vals))
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _locate(directory: Path, stem: str) -> Path | None:
    for suf in (".pdf", ".xlsx", ".xls"):
        p = directory / f"{stem}{suf}"
        if p.exists():
            return p
    return None


def _ensure_text(path: Path) -> Path:
    dest = path.with_suffix(".txt")
    if path.suffix.lower() == ".pdf":
        if not dest.exists() or dest.stat().st_mtime < path.stat().st_mtime:
            _pdftotext(path, dest)
    else:
        if not dest.exists() or dest.stat().st_mtime < path.stat().st_mtime:
            _dump_table(path, dest)
    return dest


def _file_obj(pid: str, kind: str, path: Path | None, url: str, listing: str, reason: str) -> dict:
    if path is None:
        return {
            "kind": kind, "status": STATUS_GAP, "url": url, "listing_page": listing,
            "filename": "", "text_file": "", "sha256": "", "bytes": 0, "reason": reason,
        }
    if not file_magic_ok(path):
        raise SystemExit(f"{path} 不是预期的原始文件")
    text_path = _ensure_text(path)
    extracted = text_path.read_text(encoding="utf-8", errors="replace")
    noted = TEXT_NOTES.get((pid, kind))
    if noted:
        reason = noted
    elif not any(token in extracted for token in ("费率", "现金价值", "保险金额", "保险费", "保费", "条款")):
        reason = (reason + " " if reason else "") + "原始文件已保存。文本层没有可用的 Unicode 映射，抽出的文字不是可读中文，未当作引文。"
    return {
        "kind": kind, "status": STATUS_IN, "url": url, "listing_page": listing,
        "filename": _rel(path), "text_file": _rel(text_path), "sha256": sha256_file(path),
        "bytes": path.stat().st_size, "reason": reason,
    }


def _gaps(text: str, files: list[dict]) -> list[dict]:
    gaps = []
    for f in files:
        if f["status"] == STATUS_GAP:
            gaps.append({"kind": f["kind"], "status": STATUS_GAP, "reason": f["reason"]})
    if "附录 1 保险计划表" in text and "有基本医疗保险" in text:
        gaps.append({
            "kind": "院后康复赔付比例",
            "status": STATUS_GAP,
            "reason": "附录 1 里院后康复的赔付比例是多列对照，文本层把「有基本医疗保险」「无基本医疗保险」和百分数拆开，没有按格拆成条目。一般医疗里单独成句的百分数，以及质子重离子同一行写出的赔付比例，已经入库。",
        })
    if "保障计划表" in text:
        gaps.append({
            "kind": "保障计划表金额",
            "status": STATUS_GAP,
            "reason": "条款后部有保障计划表。文本层里多列金额挤在同一行，除单独成行且含给付比例和百分数的句子外，没有按格拆成条目。",
        })
    return gaps


def build_one(row: dict) -> tuple[dict, str]:
    pid = row["product_id"]
    directory = ROOT / "kb" / "sources" / pid
    listing = row.get("listing_page") or ""
    clause = _locate(directory, "clause")
    if clause is None:
        raise SystemExit(f"{pid} 没有条款原件")
    clause_txt = _ensure_text(clause)
    text = clause_txt.read_text(encoding="utf-8")
    source_file = _rel(clause_txt)
    items = parse_items(pid, text, source_file, row["clause_url"])
    errors = validate_items(text, items)
    if errors:
        raise SystemExit(f"{pid} 校验失败\n" + "\n".join(errors[:30]))
    files = [_file_obj(pid, "保险条款", clause, row["clause_url"], listing, "")]
    for kind, stem, col in (("费率表", "rate", "rate_url"), ("现金价值表", "cash_value", "cash_value_url")):
        url = (FOUND.get(pid, {}).get(kind) or row.get(col) or "").strip()
        path = _locate(directory, stem)
        reason = ""
        if path is None:
            reason = MISSING_REASON.get((pid, kind), "公开信息披露页未找到该文件，未编造链接。")
            url = ""
        files.append(_file_obj(pid, kind, path, url, listing, reason))
    for extra in EXTRA.get(pid, []):
        files.append(_file_obj(pid, extra["kind"], _locate(directory, extra["stem"]), extra["url"], listing, ""))
    doc = {
        "product_id": pid,
        "product_name": row["product_name"],
        "insurer": row["insurer"],
        "category": row["category"],
        "filing_no": row["filing_no"],
        "batch": 1,
        "source_text": {
            "doc_kind": "保险条款",
            "filename": _rel(clause),
            "text_file": source_file,
            "url": row["clause_url"],
            "listing_page": listing,
            "sha256": sha256_file(clause),
            "text_sha256": sha256_file(clause_txt),
            "pages": text.count("\f") + 1,
        },
        "files": files,
        "gaps": _gaps(text, files),
        "items": items,
    }
    return doc, text


def _update_catalog(docs: list[dict]) -> None:
    """只改这几款新增的费率 / 现金价值链接，不动其余单元格和换行。"""
    csv_path = ROOT / "kb" / "catalog_free30.csv"
    raw = csv_path.read_bytes()
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = text.split(nl)
    by_id = {d["product_id"]: d for d in docs}
    for i, line in enumerate(lines):
        pid = line.split(",", 1)[0]
        doc = by_id.get(pid)
        if not doc:
            continue
        cols = line.split(",")
        # 列序固定：7 rate_url，9 cash_value_url（0-based 7 和 9）。链接本身不含逗号。
        if len(cols) < 10:
            continue
        for f in doc["files"]:
            if f["status"] != STATUS_IN or not f["url"]:
                continue
            if f["kind"] == "费率表" and cols[7] != f["url"]:
                cols[7] = f["url"]
            elif f["kind"] == "现金价值表" and cols[9] != f["url"]:
                cols[9] = f["url"]
        lines[i] = ",".join(cols)
    # 目录里曾写入残缺链接 https:/uploadfiles/，披露页上没有对应文件，清空以免当成正式地址。
    for i, line in enumerate(lines):
        if "https:/uploadfiles/" not in line:
            continue
        cols = line.split(",")
        if len(cols) < 10:
            continue
        for idx in (7, 9):
            if cols[idx] == "https:/uploadfiles/":
                cols[idx] = ""
        lines[i] = ",".join(cols)
    out = nl.join(lines)
    if not out.endswith(nl) and raw.endswith(nl.encode()):
        out += nl
    body = out.encode("utf-8")
    if raw.startswith(b"\xef\xbb\xbf"):
        body = b"\xef\xbb\xbf" + body
    csv_path.write_bytes(body)
    db = ROOT / "kb" / "catalog.db"
    conn = sqlite3.connect(db)
    for doc in docs:
        rate = next((f["url"] for f in doc["files"] if f["kind"] == "费率表" and f["status"] == STATUS_IN), "")
        cash = next((f["url"] for f in doc["files"] if f["kind"] == "现金价值表" and f["status"] == STATUS_IN), "")
        if rate:
            conn.execute("UPDATE products SET rate_url=? WHERE product_id=?", (rate, doc["product_id"]))
        if cash:
            conn.execute("UPDATE products SET cash_value_url=? WHERE product_id=?", (cash, doc["product_id"]))
    conn.execute("UPDATE products SET rate_url='' WHERE rate_url='https:/uploadfiles/'")
    conn.execute("UPDATE products SET cash_value_url='' WHERE cash_value_url='https:/uploadfiles/'")
    conn.commit()
    conn.close()


def main() -> int:
    rows = _catalog_rows()
    out_dir = ROOT / "kb" / "structured"
    out_dir.mkdir(parents=True, exist_ok=True)
    docs = []
    texts = {}
    for pid in BATCH:
        doc, text = build_one(rows[pid])
        docs.append(doc)
        texts[(pid, "保险条款")] = text
        dest = out_dir / f"{pid}.json"
        dest.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        counts = {k: sum(1 for it in doc["items"] if it["kind"] == k and it["status"] == STATUS_IN) for k in ("保障责任", "给付比例", "责任免除")}
        gaps = [f["kind"] for f in doc["files"] if f["status"] == STATUS_GAP]
        print(f"{pid} 保障责任 {counts['保障责任']} 给付比例 {counts['给付比例']} 责任免除 {counts['责任免除']} 缺 {gaps or '无'}")
    write_db(out_dir / "items.db", docs, texts)
    _update_catalog(docs)
    print(f"写入 {len(docs)} 款")
    return 0


if __name__ == "__main__":
    sys.exit(main())
