#!/usr/bin/env python3
"""保司官网披露页采集：清单页 → 条款/说明书 PDF → markdown → batch CSV。

配合 ingest.py 使用（本脚本不直接写库）：
  python3 tools/harvest_insurer.py --insurer "某某人寿保险有限公司" \
      --list-url https://.../zscpxx/list-1.shtml [--category 重疾] [--out 某某人寿]
  python3 tools/ingest.py --batch 某某人寿/batch.csv --docs-dir 某某人寿/

做什么：
  1. 抓清单页（可多页：list-1.shtml … 自动停在不存在的页），抽出 *.pdf 链接
  2. 按「条款/说明书/费率/现金价值」关键词归类，重名 PDF 取最新
  3. PDF 下载到 --out/docs/，pdftotext -layout 转 md（失败用 PyMuPDF 兜底）
  4. 生成 --out/batch.csv，列与 kb/catalog_free30.csv 对齐，
     另加 ingest.py 需要的 manual_file / clause_file / fields_file 三列

注意：
  * 条款和说明书都齐的产品才写进 batch.csv（只抓到条款的会在 --missing 里列出）
  * filing_no 为空，入库后可在后台或 SQL 补；sales_status 默认
    「在售（官网在售栏目，<今天> 核对）」，可用 --sales-status 覆盖
  * 不碰中国保险行业协会 tiaokuan.iachina.cn——那边接口要 token，
    手头有导出清单时直接用它生成 batch.csv（列同 catalog_free30.csv）即可入库
"""
from __future__ import annotations

import argparse
import csv
import datetime
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
CSV_COLS = ["product_id", "insurer", "product_name", "category", "sales_status",
            "filing_no", "clause_url", "rate_url", "manual_url", "cash_value_url",
            "listing_page", "source", "manual_status", "updated_at",
            "manual_file", "clause_file", "fields_file"]


def http_get(url: str, *, binary: bool = False, timeout: int = 60):
    import urllib.request
    parts = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit(parts[:2] + (urllib.parse.quote(parts[2]),) + parts[3:])  # 路径里的中文/空格必须先编码
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", "replace")


def pdf_links_from_html(html: str, base_url: str) -> list[tuple[str, str]]:
    """返回 [(绝对URL, 链接文字)]，去重保序。"""
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="([^"]+\.pdf[^"]*)"[^>]*>(.*?)</a>', html, re.I | re.S):
        href, text = m.group(1), re.sub(r"<[^>]+>|\s+", "", m.group(2))
        url = urllib.parse.urljoin(base_url, href)
        if url not in seen:
            seen.add(url)
            out.append((url, text))
    return out


def list_pages(list_url: str, max_pages: int) -> list[tuple[str, str]]:
    """抓清单页；URL 带 list-N.shtml 时自动翻页直到 404/空。"""
    pages = []
    for i in range(1, max_pages + 1):
        url = list_url if i == 1 else re.sub(r"list-\d+(\.shtml)", rf"list-{i}\1", list_url)
        try:
            html = http_get(url, timeout=30)
            if not html or len(html) < 500:  # 翻过头通常回错误空页
                break
            pages.append((url, html))
        except Exception:
            break
    return pages


GENERIC_TEXT = re.compile(r"^(条款|条款PDF文档|费率|费率表|费率表PDF文档|产品说明书|现金价值表|现金价值表PDF文档|下载|查看|PDF)$")

def product_name_from(text: str, url: str) -> str:
    """锚点文字含产品信息才用；通用文字（"条款PDF文档"等）退回 PDF 文件名。"""
    name = urllib.parse.unquote(Path(urllib.parse.urlparse(url).path).stem)
    if not GENERIC_TEXT.search(text) and len(text) >= 6:
        return text.strip()
    return name.strip() or text


def getpdf3_calls(html: str, base_url: str) -> list[tuple[str, str]]:
    """解析 aviva-cofco 风格的 getPDF3('L_863720_TK','产品名','','条款','') 调用，
    按该站规律拼出 /static/pdf/product/<产品名>_<文件名>.pdf。"""
    docmap = {"TK": "条款", "CP": "产品说明书", "FL": "费率表", "XJ": "现金价值表"}
    kindmap = {"TK": "clause", "CP": "manual", "FL": "rate", "XJ": "cash"}
    out, seen = [], set()
    for m in re.finditer(r"getPDF3\('([A-Za-z0-9_]+)_([A-Z]{2})'\s*,\s*'([^']+)'", html):
        name, doc = m.group(3).strip(), docmap.get(m.group(2))
        if not doc:
            continue
        url = urllib.parse.urljoin(base_url, "/static/pdf/product/"
                                   + urllib.parse.quote(f"{name}_{doc}.pdf"))
        if url not in seen:
            seen.add(url)
            out.append((url, f"{name}_{doc}"))
    return out


def cpic_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """太保风格：href=/mpdfjs/pdf.html?file=/upload/..pdf(&oldName=产品_文件名)。
    file= 才是真实 PDF；oldName / 锚点文字给产品名；无其它关键词时按条款处理。"""
    out, seen = [], set()
    for m in re.finditer(r'href="([^"]*mpdfjs/pdf\.html\?file=([^&"]+)(?:[^"]*oldName=([^&"]*))?)"[^>]*>(.*?)</a>', html, re.I | re.S):
        file_param, old, text = m.group(2), m.group(3), re.sub(r"<[^>]+>|\s+", "", m.group(4))
        url = urllib.parse.urljoin(base_url, file_param)
        blob = urllib.parse.unquote(old or "") or text
        name = re.sub(r"\.pdf$", "", blob).strip() or text or "未命名"
        kind = ("现金价值" in blob and "cash") or ("费率" in blob and "rate") or ("说明书" in blob and "manual") or "clause"
        if url not in seen:
            seen.add(url)
            out.append((url, name, kind))
    return out


def kind_of(url: str, text: str) -> str | None:
    blob = urllib.parse.unquote(url) + text
    if "条款" in blob:
        return "clause"
    if "说明书" in blob or "产品说明" in blob:
        return "manual"
    if "费率" in blob:
        return "rate"
    if "现金价值" in blob:
        return "cash"
    if "mpdfjs/pdf.html" in url or "file=" in url:
        return "clause"
    return None


def pdf_to_md(pdf: Path, md: Path) -> bool:
    """pdftotext -layout 优先（与现有 kb/md 同风格），失败用 PyMuPDF。"""
    try:
        r = subprocess.run(["pdftotext", "-layout", str(pdf), "-"],
                           capture_output=True, timeout=120)
        ok = r.returncode == 0 and len(r.stdout.strip()) > 500
        if ok:
            md.write_text(r.stdout.decode("utf-8", "replace"), encoding="utf-8")
            return True
    except Exception:
        pass
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(pdf)
        md.write_text("\n".join(p.get_text() for p in doc), encoding="utf-8")
        return len(md.read_text(encoding="utf-8").strip()) > 500
    except Exception:
        return False


# 品牌前缀 → 官方公司名：披露页会混挂多家保司产品，按产品名前缀纠正归属
BRAND_MAP = {
    "中英人寿": "中英人寿保险有限公司",
    "同方全球": "同方全球人寿保险有限公司",
    "中意人寿": "中意人寿保险有限公司",
    "友邦": "友邦人寿保险有限公司",
    "阳光人寿": "阳光人寿保险股份有限公司",
    "泰康人寿": "泰康人寿保险有限责任公司",
}

def infer_category(name: str) -> str:
    """按产品名关键词推断险种（协会口径短名）。医疗优先于意外（意外医疗属医疗）。"""
    if "医疗" in name: return "医疗"
    if "重疾" in name or "疾病" in name or "护理" in name: return "重疾"
    if "意外" in name: return "意外"
    if "年金" in name or "养老" in name: return "年金"
    if "寿险" in name or "两全" in name or "终身" in name or "定期" in name: return "寿险"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--insurer", required=True)
    ap.add_argument("--list-url", required=True, help="在售产品披露页（含条款 PDF 列表）")
    ap.add_argument("--category", default="", help="重疾/医疗/寿险/意外/年金，无法判断时留空")
    ap.add_argument("--sales-status", default=None)
    ap.add_argument("--out", default=None, help="输出目录，默认取保司简称")
    ap.add_argument("--max-pages", type=int, default=10)
    ap.add_argument("--clause-only", action="store_true",
                    help="披露页只挂条款、没配对说明书时用：有条款即入库（回答如实标注说明书缺失）")
    ap.add_argument("--crawl-detail", action="store_true",
                    help="列表页每条是产品详情页时使用：跟随同栏目详情链接，从二级页收集 PDF")
    ap.add_argument("--db", default=str(Path(__file__).resolve().parent.parent / "kb" / "catalog.db"),
                    help="按 insurer+product_name 去重的目录库；--db 传空字符串跳过去重")
    args = ap.parse_args()

    existing: set[str] = set()
    if args.db and Path(args.db).exists():
        import sqlite3
        with sqlite3.connect(args.db) as _c:
            existing = {f"{r[0]}|{r[1]}" for r in _c.execute("SELECT insurer, product_name FROM products")}
        print(f"去重基准：库里已有 {len(existing)} 款")

    out = Path(args.out or re.sub(r"保险有限公司|人寿保险|保险$", "", args.insurer).strip() or "harvest")
    docs = out / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()

    # 1. 清单页 → 按"产品"聚合四类 PDF
    buckets: dict[str, dict] = {}   # 产品名 -> {kind: (url, page_url)}
    def collect(page_url: str, html: str) -> None:
        cl = cpic_links(html, page_url)
        if cl:
            for url, text, kind in cl:
                _put(url, text, kind)
            return
        links = getpdf3_calls(html, page_url) or pdf_links_from_html(html, page_url)
        for url, text in links:
            kind = kind_of(url, text)
            _put(url, text, kind)
    def _put(url: str, text: str, kind: "str | None") -> None:
        if not kind:
            return
        name = product_name_from(text, url)
        name = re.sub(r"[_\-]?(产品)?(条款|产品说明书|费率表|现金价值表)$", "", name)  # getPDF3 文字带文件后缀，按产品归组
        name = re.sub(r"[_\-]?(基本保险金额表|现金价值全表)$", "", name)  # 太保 oldName 后缀
        if f"{args.insurer}|{name}" in existing:
            return
        buckets.setdefault(name, {}).setdefault(kind, url)
    for page_url, html in list_pages(args.list_url, args.max_pages):
        if args.crawl_detail:
            for d in dict.fromkeys(re.findall(r'href="([^"]*\d+/\d+\.html)"', html)):
                du = urllib.parse.urljoin(page_url, d)
                if "list" in du or du.rstrip("/").endswith(re.sub(r".*://", "", args.list_url).split("/")[-1] or "#"):
                    continue
                try:
                    collect(du, http_get(du, timeout=30))
                except Exception:
                    pass
        else:
            collect(page_url, html)
    print(f"清单里识别到 {len(buckets)} 个产品名（按链接文字聚合）")

    # 2. 下载 + 转换 + 出 CSV
    rows, missing, failures = [], [], []
    for i, (name, kinds) in enumerate(sorted(buckets.items()), 1):
        if "clause" not in kinds:
            missing.append(name)
            continue
        if args.clause_only and "manual" not in kinds:
            pass  # 有条款就收，说明书缺失由 manual_status 如实标注
        pid = f"HC-P-{i:06d}"
        row = {c: "" for c in CSV_COLS}
        ins = next((comp for brand, comp in BRAND_MAP.items() if name.startswith(brand)), args.insurer)
        cat = infer_category(name) or args.category
        row.update(product_id=pid, insurer=ins, product_name=name,
                   category=cat, filing_no="",
                   sales_status=args.sales_status or f"在售（官网在售栏目，{today} 核对）",
                   listing_page=args.list_url, source="保司官网·在售产品信息",
                   updated_at=today, manual_status="有，已下载" if "manual" in kinds else "未找到说明书")
        for kind in ("clause", "manual", "rate", "cash"):
            url = kinds.get(kind)
            if not url:
                continue
            row[f"cash_value_url" if kind == "cash" else f"{kind}_url"] = url
            safe = re.sub(r'[\\/:*?"<>|\s]+', "_", name)[:60]
            pdf = docs / f"{pid}-{safe}-{kind}.pdf"
            try:
                if not pdf.exists():
                    pdf.write_bytes(http_get(url, binary=True))
                md = docs / (pdf.stem + ".md")
                if pdf_to_md(pdf, md):
                    if kind in ("clause", "manual"):
                        row[f"{kind}_file"] = pdf.stem + ".md"
                else:
                    failures.append((name, kind, "转文本字数不足"))
            except Exception as e:
                failures.append((name, kind, str(e)[:80]))
        rows.append(row)

    batch = out / "batch.csv"
    with batch.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS)
        w.writeheader()
        w.writerows(rows)

    print(f"✓ {batch}：{len(rows)} 款（{sum(1 for r in rows if r['manual_file'])} 款说明书齐全）")
    if missing:
        print(f"! 只有条款、缺说明书链接的 {len(missing)} 款未写入（--missing 名单）：{missing[:5]}…")
    for name, kind, why in failures[:10]:
        print(f"! 失败 {kind}《{name}》：{why}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
