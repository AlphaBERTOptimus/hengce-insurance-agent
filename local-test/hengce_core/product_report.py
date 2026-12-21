"""产品详情报告 / 2–3 款对比报告：纯标准库生成单文件 HTML（内嵌 CSS + SVG 图表）。

口径（计算防错清单第 5 / 8 / 13 / 14 类）：
- 只摆事实：不推荐、不评价优劣；生成后全量过 consumer_review 审核层再返回。
- 数字同源：每份报告先算一份 data 字典，KPI 卡、图表、表格、结论句都从它渲染，
  同一数字多处出现必然一致；百分比与均值统一四舍五入（ROUND_HALF_UP，不截断）。
- 缺数据明示「未提取到 / 未计入 / 待核实」，不猜、不补、不外推。
- benefit 指标只有示例条件（年龄 / 性别 / 交费期）完全相同且每款都有数据时才横比，
  否则标注不可横比且不并排展示收益率数字。
- 停售状态原样标注；保险金信托对接库内无数据，一律标待核实，不编造门槛。
- 性能：全部按 product_id / category 索引按需查询与聚合，不全量载入 passages。

返回 ReportHTML（str 子类）：本身就是可下载的 HTML 字符串，
.review 是审核记录 dict，.data 是同源计算结果 dict，方便调用方核对与留痕。
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Optional, Union

from hengce_core import consumer_review

CST = timezone(timedelta(hours=8))
MISSING = "未提取到，以条款原文为准"
NOT_COUNTED = "未计入"
TRUST_PENDING = "待核实（库内无数据，未计入）"
_MAX_ITEMS = 50          # 每类要点最多展示条数，超出明示截断
_EXCERPT_CHARS = 800     # 单条要点摘录上限
_REVIEW_PLACEHOLDER = "<!--CONSUMER-REVIEW-NOTE-->"

Groups = dict  # {"责任免除": [item, ...], "给付比例": [item, ...]}，item 为 dict 或 str


class ReportHTML(str):
    """HTML 字符串 + 审核记录 + 同源数据。"""

    review: dict
    data: dict


# ---------------------------------------------------------------- 数字口径

def round_half_up(value, digits: int = 1) -> float:
    """四舍五入（不用 int 截断、不用银行家舍入），报告内所有小数走这里。"""
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP))


def pct(numerator, denominator, digits: int = 1) -> Optional[float]:
    """百分比数值（如 66.7 表示 66.7%）；分母为 0 / 缺失返回 None，不冒充 0%。"""
    if numerator is None or not denominator:
        return None
    return round_half_up(Decimal(str(numerator)) * 100 / Decimal(str(denominator)), digits)


def fmt_pct(value: Optional[float], digits: int = 1) -> str:
    return NOT_COUNTED if value is None else f"{value:.{digits}f}%"


def fmt_num(value, digits: int = 1) -> str:
    if value is None:
        return NOT_COUNTED
    return f"{round_half_up(value, digits):,.{digits}f}"


def fmt_int(value) -> str:
    return NOT_COUNTED if value is None else f"{int(value):,}"


def fmt_diff(value, unit: str = "", digits: int = 1) -> str:
    """差值带符号展示：+12.0 段 / -3.0 段 / 0.0 段。"""
    if value is None:
        return NOT_COUNTED
    v = round_half_up(value, digits)
    sign = "+" if v > 0 else ""
    return f"{sign}{v:,.{digits}f}{unit}"


# ---------------------------------------------------------------- 取数（按需查）

def _columns(conn, table: str) -> set:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _product(conn, pid: str) -> dict:
    cols = [c for c in ("product_id", "insurer", "product_name", "category", "sales_status",
                        "filing_no", "clause_url", "manual_url", "updated_at",
                        "exclusion_status", "ratio_status", "kb_status",
                        "sales_state", "state_checked_at", "off_sale_at")
            if c in _columns(conn, "products")]
    row = conn.execute(
        f"SELECT {', '.join(cols)} FROM products WHERE product_id=?", (pid,)).fetchone()
    if row is None:
        raise ValueError(f"产品不存在：{pid}")
    product = dict(zip(cols, row))
    for key in ("insurer", "product_name", "category", "sales_status", "filing_no",
                "clause_url", "manual_url", "updated_at", "exclusion_status", "ratio_status"):
        product[key] = product.get(key) or ""
    return product


def _passage_count(conn, pid: str) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) FROM passages WHERE product_id=?", (pid,)).fetchone()[0])


def _groups_from_db(conn, pid: str, product: dict) -> Groups:
    groups: Groups = {"责任免除": [], "给付比例": []}
    for doctype, section, body, field in conn.execute(
            "SELECT doctype, section, body, field FROM passages "
            "WHERE product_id=? AND is_field=1 ORDER BY id", (pid,)):
        if field in groups:
            groups[field].append({
                "doctype": doctype, "section": section, "text": body,
                "source": f"{product['insurer']}《{product['product_name']}》{doctype}",
                "url": product["manual_url"] if doctype == "产品说明书" else product["clause_url"],
            })
    return groups


def _norm_items(items) -> list[dict]:
    out = []
    for item in items or []:
        if isinstance(item, dict):
            out.append({"text": item.get("text") or item.get("body") or "",
                        "section": item.get("section") or "",
                        "doctype": item.get("doctype") or "",
                        "source": item.get("source") or "",
                        "url": item.get("url") or ""})
        else:
            out.append({"text": str(item), "section": "", "doctype": "", "source": "", "url": ""})
    return out


def _resolve_groups(conn, pid: str, product: dict, field_groups) -> Groups:
    if callable(field_groups):
        field_groups = field_groups(pid)
    if field_groups is None:
        field_groups = _groups_from_db(conn, pid, product)
    return {"责任免除": _norm_items(field_groups.get("责任免除")),
            "给付比例": _norm_items(field_groups.get("给付比例"))}


def filing_year(filing_no: str) -> Optional[int]:
    m = re.search(r"(19|20)\d{2}", filing_no or "")
    return int(m.group()) if m else None


def product_facts(conn, pid: str, field_groups=None) -> dict:
    """一款产品的同源事实包：详情 / 对比共用，数字只算一次。"""
    product = _product(conn, pid)
    groups = _resolve_groups(conn, pid, product, field_groups)
    present = sum(1 for key in ("责任免除", "给付比例") if groups[key])
    return {
        "product": product,
        "groups": groups,
        "passage_count": _passage_count(conn, pid),
        "exclusion_count": len(groups["责任免除"]),
        "ratio_count": len(groups["给付比例"]),
        "coverage_present": present,
        "coverage_pct": pct(present, 2),
        "filing_year": filing_year(product["filing_no"]),
    }


def category_stats(conn, category: str) -> Optional[dict]:
    """同险种实算均值（已入库、非测试产品）。险种为空返回 None，不硬凑同类。"""
    if not category:
        return None
    cols = _columns(conn, "products")
    where = ["pr.category=?"]
    if "kb_status" in cols:
        where.append("pr.kb_status='已入库'")
    if "is_test" in cols:
        where.append("pr.is_test=0")
    cond = " AND ".join(where)
    row = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT pr.insurer), "
        "SUM(CASE WHEN pr.exclusion_status='已入库' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN pr.ratio_status='已入库' THEN 1 ELSE 0 END) "
        f"FROM products pr WHERE {cond}", (category,)).fetchone()
    n, insurers, excl_in, ratio_in = (row[0] or 0), (row[1] or 0), (row[2] or 0), (row[3] or 0)
    if not n:
        return None
    avg = conn.execute(
        "SELECT AVG(cnt), AVG(exc), AVG(rat) FROM ("
        "  SELECT COUNT(p.id) AS cnt, "
        "  SUM(CASE WHEN p.is_field=1 AND p.field='责任免除' THEN 1 ELSE 0 END) AS exc, "
        "  SUM(CASE WHEN p.is_field=1 AND p.field='给付比例' THEN 1 ELSE 0 END) AS rat "
        "  FROM products pr LEFT JOIN passages p ON p.product_id=pr.product_id "
        f"  WHERE {cond} GROUP BY pr.product_id)", (category,)).fetchone()
    return {
        "category": category,
        "product_count": n,
        "insurer_count": insurers,
        "exclusion_covered": excl_in,
        "ratio_covered": ratio_in,
        "exclusion_coverage_pct": pct(excl_in, n),
        "ratio_coverage_pct": pct(ratio_in, n),
        "avg_passages": None if avg[0] is None else round_half_up(avg[0], 1),
        "avg_exclusion_items": None if avg[1] is None else round_half_up(avg[1], 1),
        "avg_ratio_items": None if avg[2] is None else round_half_up(avg[2], 1),
    }


_TIMELINE_KEYWORDS = ("等待期", "犹豫期", "宽限期", "保证续保", "保险期间")


def timeline(conn, pid: str, product: dict) -> list[dict]:
    """时间轴：备案年份 + 等待期 / 犹豫期 / 宽限期等原文片段，抽不到明示未提取。"""
    year = filing_year(product["filing_no"])
    items = [{"label": "备案年份",
              "value": f"{year} 年" if year else MISSING,
              "snippet": f"备案号：{product['filing_no']}" if product["filing_no"] else "备案号未标注"}]
    for keyword in _TIMELINE_KEYWORDS:
        row = conn.execute(
            "SELECT section, body FROM passages WHERE product_id=? AND body LIKE ? "
            "ORDER BY is_field DESC, id LIMIT 1", (pid, f"%{keyword}%")).fetchone()
        if row is None:
            items.append({"label": keyword, "value": MISSING, "snippet": ""})
            continue
        body = re.sub(r"\s+", " ", row[1] or "")
        at = body.find(keyword)
        snippet = body[max(0, at - 40):at + 140].strip()
        items.append({"label": keyword, "value": "条款原文片段见右", "snippet": snippet,
                      "section": row[0] or ""})
    return items


# ---------------------------------------------------------------- benefit 横比口径

def _benefit_condition(summary) -> Optional[tuple]:
    if not summary:
        return None
    cond = summary.get("condition") or {}
    key = (cond.get("age"), cond.get("gender"), cond.get("pay_years"))
    return key if all(v is not None for v in key) else None


def benefit_comparable(summaries: list) -> tuple[bool, str]:
    """同条件才横比：每款都有数据且年龄 / 性别 / 交费期完全相同。"""
    have = [s for s in summaries if s]
    if not have:
        return False, "所选产品都没有可展示的利益演示数据，利益指标未计入。"
    if len(have) != len(summaries):
        return False, "只有部分产品有利益演示数据，利益指标不可横比，未并排展示收益率数字。"
    if not any(point.get("irr") is not None for summary in summaries
               for point in (summary.get("points") or [])):
        return False, ("各产品现金价值表按基本保险金额列示、未收录年交保费，"
                       "内部收益率算不出来，未并排展示收益率数字。")
    keys = {_benefit_condition(s) for s in summaries}
    if len(keys) != 1 or None in keys:
        return False, "各产品利益演示的示例条件（年龄 / 性别 / 交费期）不同，利益指标不可横比，未并排展示收益率数字。"
    return True, "各产品利益演示示例条件（年龄 / 性别 / 交费期）相同，内部收益率可并排查看；保额、保费不同不影响收益率口径。"


# ---------------------------------------------------------------- HTML / SVG

_CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f1e8;color:#22312b;
font-family:"PingFang SC","Microsoft YaHei",system-ui,sans-serif;line-height:1.65}
main{max-width:960px;margin:0 auto;padding:28px 20px 48px}
.ai-label{background:linear-gradient(90deg,#17352c,#0f6655);color:#f1ecdf;border-radius:10px;padding:10px 16px;font-size:14px}
h1{font-family:"Songti SC","SimSun",serif;font-size:30px;margin:22px 0 4px;color:#17352c}
h2{font-size:20px;margin:34px 0 12px;color:#17352c;border-left:5px solid #b08d3e;padding-left:10px}
h2:nth-of-type(4n+2){border-left-color:#0f6655}h2:nth-of-type(4n+3){border-left-color:#2b5a87}
h2:nth-of-type(4n){border-left-color:#74456a}h2:nth-of-type(4n+1){border-left-color:#a44a2e}
.sub{color:#5c6b63;font-size:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.kpi{background:#fffefb;border:1px solid #e5dfd3;border-top:4px solid #b08d3e;border-radius:14px;padding:14px 16px}
.kpi:nth-child(6n+1){border-top-color:#0f6655;background:#eef6f2}.kpi:nth-child(6n+1) .v{color:#0f6655}
.kpi:nth-child(6n+2){border-top-color:#2b5a87;background:#eef3f9}.kpi:nth-child(6n+2) .v{color:#2b5a87}
.kpi:nth-child(6n+3){border-top-color:#8a5a12;background:#fbf4e2}.kpi:nth-child(6n+3) .v{color:#8a5a12}
.kpi:nth-child(6n+4){border-top-color:#74456a;background:#f7eff5}.kpi:nth-child(6n+4) .v{color:#74456a}
.kpi:nth-child(6n+5){border-top-color:#b3261e;background:#fdf0ef}.kpi:nth-child(6n+5) .v{color:#b3261e}
.kpi:nth-child(6n){border-top-color:#556b2f;background:#f2f5e8}.kpi:nth-child(6n) .v{color:#556b2f}
.kpi .k{font-size:13px;color:#4d5a52;font-weight:600}.kpi .v{font-size:22px;font-weight:700;color:#17352c;word-break:break-all}
.kpi .v.small{font-size:15px;font-weight:600}
.card{background:#fffefb;border:1px solid #e5dfd3;border-radius:14px;padding:16px 18px;margin:12px 0}
.excl{background:#fdf1f0;border:1px solid #d98a80;border-left:5px solid #b3261e;border-radius:10px;
padding:12px 16px;margin:10px 0}
.excl .tag{color:#b3261e;font-weight:700;font-size:13px}
.ratio{background:#eef4ef;border:1px solid #b9cec0;border-left:5px solid #2e6b4f;border-radius:10px;
padding:12px 16px;margin:10px 0}
.ratio .tag{color:#2e6b4f;font-weight:700;font-size:13px}
.missing{color:#8a6d1f;background:#fbf4dd;border:1px dashed #cbb26a;border-radius:10px;padding:10px 14px}
table{border-collapse:collapse;width:100%;background:#fffefb;font-size:14px}
th,td{border:1px solid #e5dfd3;padding:9px 11px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#17352c;color:#f4f1ea}
tr.diff td{background:#fdeec3;font-weight:600;color:#22312b}
tr.diff th{background:#8a5a12;color:#fff}
tr.diff th::after{content:" 差异";background:#f4f1ea;color:#8a5a12;border-radius:999px;padding:0 7px;font-size:11px;font-weight:700;white-space:nowrap}
.badge{display:inline-block;border-radius:999px;padding:1px 10px;font-size:12px;font-weight:700}
.badge.stop{background:#b3261e;color:#fff}.badge.sale{background:#2e6b4f;color:#fff}
.badge.wait{background:#8a6d1f;color:#fff}
.timeline{list-style:none;padding:0;margin:0}
.timeline li{display:flex;gap:14px;padding:10px 0;border-bottom:1px dashed #ddd5c2}
.timeline .dot{flex:0 0 12px;width:12px;height:12px;border-radius:50%;background:#b08d3e;margin-top:7px}
.timeline li:nth-child(4n+1) .dot{background:#0f6655}.timeline li:nth-child(4n+2) .dot{background:#2b5a87}
.timeline li:nth-child(4n+3) .dot{background:#74456a}.timeline li:nth-child(4n) .dot{background:#a44a2e}
.timeline .lab{flex:0 0 96px;font-weight:700;color:#17352c}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.charts .card{border-top:4px solid #0f6655}.charts .card:nth-child(4n+2){border-top-color:#2b5a87}
.charts .card:nth-child(4n+3){border-top-color:#74456a}.charts .card:nth-child(4n){border-top-color:#a44a2e}
.src{font-size:13px;color:#5c6b63}.src a{color:#2e6b4f}
footer{margin-top:40px;font-size:13px;color:#5c6b63;border-top:1px solid #ddd5c2;padding-top:16px}
.review{background:#eef4ef;border:1px solid #b9cec0;border-radius:10px;padding:10px 14px;font-size:13px}
"""


def esc(value) -> str:
    return _html.escape("" if value is None else str(value), quote=True)


def _excerpt_html(text: str, limit: int = _EXCERPT_CHARS) -> str:
    raw = (text or "").strip()
    cut = len(raw) > limit
    shown = raw[:limit] + ("……（摘录截断，以原文为准）" if cut else "")
    return esc(shown).replace("\n", "<br>")


def bar_chart(title: str, series: list[tuple[str, Optional[float], str]],
              max_value: Optional[float] = None) -> str:
    """横向条形图。series: (标签, 数值, 展示文字)；数值 None 画空条并标注未计入。"""
    values = [v for _l, v, _d in series if v is not None]
    top = max_value if max_value else (max(values) if values else 1)
    top = top or 1
    width, label_w, bar_h, gap = 420, 118, 22, 10
    height = max(30, len(series) * (bar_h + gap) + 6)
    colors = ("#0f6655", "#2b5a87", "#c07a1a", "#74456a", "#a44a2e", "#556b2f")
    rows = []
    for i, (label, value, display) in enumerate(series):
        y = 4 + i * (bar_h + gap)
        w = 0 if value is None else max(2.0, (width - label_w - 76) * min(value, top) / top)
        rows.append(
            f'<text x="0" y="{y + 15}" font-size="12" fill="#22312b">{esc(label[:12])}</text>'
            f'<rect x="{label_w}" y="{y}" width="{width - label_w - 76}" height="{bar_h}" rx="4" '
            f'fill="#ece5d5"/>'
            f'<rect x="{label_w}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="4" '
            f'fill="{colors[i % len(colors)]}"/>'
            f'<text x="{label_w + w + 6:.1f}" y="{y + 15}" font-size="12" font-weight="700" '
            f'fill="{colors[i % len(colors)]}">{esc(display)}</text>')
    return (f'<div class="card"><div><strong>{esc(title)}</strong></div>'
            f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
            f'aria-label="{esc(title)}">' + "".join(rows) + "</svg></div>")


def donut(title: str, percent: Optional[float], center_text: str) -> str:
    """环图：percent 为 0–100；None 时画空环并标注未计入。"""
    r, c = 44, 2 * 3.141592653589793 * 44
    filled = 0.0 if percent is None else c * max(0.0, min(100.0, percent)) / 100.0
    return (f'<div class="card"><div><strong>{esc(title)}</strong></div>'
            f'<svg viewBox="0 0 140 120" width="160" role="img" aria-label="{esc(title)}">'
            f'<circle cx="60" cy="60" r="{r}" fill="none" stroke="#e8d9b8" stroke-width="14"/>'
            f'<circle cx="60" cy="60" r="{r}" fill="none" stroke="#0f6655" stroke-width="14" '
            f'stroke-linecap="round" stroke-dasharray="{filled:.1f} {c:.1f}" '
            f'transform="rotate(-90 60 60)"/>'
            f'<text x="60" y="66" text-anchor="middle" font-size="17" font-weight="700" '
            f'fill="#17352c">{esc(center_text)}</text></svg></div>')


def _status_badge(status: str) -> str:
    if not status:
        return '<span class="badge wait">在售状态未标注，待核实</span>'
    if "停售" in status:
        return '<span class="badge stop">停售标注</span>'
    if "待复核" in status or "存疑" in status:
        return '<span class="badge wait">在售待复核</span>'
    if "在售" in status:
        return '<span class="badge sale">在售</span>'
    return '<span class="badge wait">状态待核实</span>'


def _status_cell(status: str) -> str:
    """状态只显示一次：徽标 + 核对日期，不再把原文整句重复一遍。"""
    badge = _status_badge(status)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", status or "")
    if m:
        return badge + f' <span class="sub">官网核对：{m.group(1)}</span>'
    if not status:
        return badge + ' <span class="sub">投保前请向保险公司核实</span>'
    return badge


def _source_links(product: dict) -> str:
    links = []
    if product["clause_url"]:
        links.append(f'<a href="{esc(product["clause_url"])}" rel="noopener">保险条款原文</a>')
    if product["manual_url"]:
        links.append(f'<a href="{esc(product["manual_url"])}" rel="noopener">产品说明书原文</a>')
    if not links:
        return f'<span class="missing">出处链接{MISSING}</span>'
    return " · ".join(links)


def _items_html(items: list[dict], kind: str) -> str:
    if not items:
        return f'<p class="missing">{kind}要点{MISSING}；本报告该项{NOT_COUNTED}，不作推断。</p>'
    shown = items[:_MAX_ITEMS]
    cls, tag = ("excl", "责任免除 · 不赔情形") if kind == "责任免除" else ("ratio", "给付比例要点")
    blocks = []
    for i, item in enumerate(shown, 1):
        src = ""
        if item["source"] or item["url"]:
            link = (f' <a href="{esc(item["url"])}" rel="noopener">原文出处</a>' if item["url"] else "")
            src = f'<div class="src">出处：{esc(item["source"] or item["doctype"])}{link}</div>'
        section = f'（{esc(item["section"])}）' if item["section"] else ""
        blocks.append(f'<div class="{cls}"><span class="tag">{tag} {i}{section}</span>'
                      f'<div>{_excerpt_html(item["text"])}</div>{src}</div>')
    if len(items) > _MAX_ITEMS:
        blocks.append(f'<p class="missing">共 {len(items)} 条，仅展示前 {_MAX_ITEMS} 条，'
                      f'其余{NOT_COUNTED}展示，以条款原文为准。</p>')
    return "".join(blocks)


def _benefit_detail_html(summary) -> str:
    if not summary:
        return (f'<p class="missing">利益演示数据{NOT_COUNTED}：没有可展示的现金价值表，'
                f'本报告不展示利益数字，也不做推算。</p>')
    points = summary.get("points") or []
    has_irr = any(point.get("irr") is not None for point in points)
    has_gold = any(point.get("gold") is not None for point in points)
    rows = []
    for point in points:
        cells = [f'<td>第 {esc(point.get("year"))} 年</td>']
        if has_irr:
            irr = point.get("irr")
            cells.append(f'<td>{fmt_pct(None if irr is None else round_half_up(irr, 2), 2)}</td>')
        if has_gold:
            gold = point.get("gold")
            cells.append(f'<td>{NOT_COUNTED if gold is None else fmt_num(gold, 2) + " 倍"}</td>')
        cells.append(f'<td>{fmt_int(point.get("cash_value"))} 元</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = "<th>保单年度</th>"
    if has_irr:
        head += "<th>内部收益率</th>"
    if has_gold:
        head += "<th>含金量</th>"
    head += "<th>现金价值</th>"
    if has_irr or has_gold:
        explain = ("内部收益率为本工具按说明书现金价值计算，含金量为现金价值 ÷ 累计已交保费；"
                   "演示数字不等于保证收益，分红（如有）不计入保证部分。")
        breakeven = summary.get("breakeven_year")
        tail = (f'<p>现金价值首次达到累计已交保费的年度：'
                f'{("第 " + str(breakeven) + " 年") if breakeven else NOT_COUNTED + "（表内年度未达到或数据缺失）"}。</p>')
    else:
        # 现金价值表按基本保险金额列示、未收录该条件年交保费时，
        # 内部收益率与含金量算不出来：整列不展示并说明，不留「未计入」空列。
        explain = ("现金价值表按基本保险金额列示，未收录这一示例条件的年交保费，"
                   "内部收益率和含金量需要保费才能算，本报告不展示这两项，也不推算；"
                   "演示数字不等于保证收益，分红（如有）不计入保证部分。")
        tail = ""
    return (
        f'<p>示例条件：{esc(summary.get("condition_text") or "未标注")}。{explain}</p>'
        f'<table><tr>{head}</tr>' + "".join(rows) + "</table>" + tail)


def _shell(title: str, body: str, generated_on: str, state_footer: str = "") -> str:
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(title)}</title><style>{_CSS}</style></head><body><main>'
        f'<div class="ai-label">{esc(consumer_review.AI_LABEL)}</div>'
        + body
        + _REVIEW_PLACEHOLDER
        + f'<footer><p>{esc(consumer_review.DISCLAIMER)}</p>'
          f'<p>{esc(consumer_review.AI_LABEL_SHORT)} · 报告生成日期：{esc(generated_on)} · '
          f'数据来自保险公司公开披露文件，出处链接见正文。'
          + (f' {esc(state_footer)}。' if state_footer else '') + '</p></footer>'
          '</main></body></html>')


def _state_footer(conn) -> str:
    try:
        from . import product_status
        return product_status.footer_label(conn)
    except Exception:
        return ""


def _finish(html_text: str, data: dict, model=None) -> ReportHTML:
    """全量审核后才返回；审核记录附注进正文，.review 可查。"""
    result = consumer_review.review(html_text, model=model)
    findings = result["findings"]
    deleted = sum(1 for f in findings if f["action"] == "删除违规句")
    rewritten = sum(1 for f in findings if f["action"] == "改中性表述")
    if findings:
        note = (f'本报告只整理条款事实，不推荐产品、不承诺收益；'
                f'发布前已检查表述，改写 {deleted + rewritten} 处。')
    else:
        note = "本报告只整理条款事实，不推荐产品、不承诺收益。"
    final = result["revised"].replace(
        _REVIEW_PLACEHOLDER, f'<section class="review">{esc(note)}</section>')
    out = ReportHTML(final)
    out.review = {**result, "revised": final}
    out.data = data
    return out


def _today() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 详情报告

def detail_report(conn, pid: str, field_groups=None, benefit_summary=None,
                  model=None, generated_on: Optional[str] = None) -> ReportHTML:
    """单款产品详情报告。field_groups 为 server.field_groups 的返回值（可为 None，
    此时按 product_id 从 passages 查 is_field 要点）。"""
    facts = product_facts(conn, pid, field_groups)
    product, groups = facts["product"], facts["groups"]
    stats = category_stats(conn, product["category"])
    line = timeline(conn, pid, product)
    data = {**{k: v for k, v in facts.items() if k != "groups"},
            "category_stats": stats, "timeline": line,
            "benefit_present": bool(benefit_summary)}

    kpis = [
        ("保险公司", product["insurer"] or "未标注", True),
        ("险种", product["category"] or "未标注", False),
        ("备案号", product["filing_no"] or "未标注", True),
        ("条款段数", fmt_int(facts["passage_count"]), False),
        ("责任免除要点", f'{facts["exclusion_count"]} 条', False),
        ("给付比例要点", f'{facts["ratio_count"]} 条', False),
        ("要点覆盖", f'{facts["coverage_present"]}/2（{fmt_pct(facts["coverage_pct"])}）', False),
        ("数据更新日期", product["updated_at"] or "未标注", True),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="k">{esc(k)}</div>'
        f'<div class="v{" small" if small else ""}">{esc(v)}</div></div>'
        for k, v, small in kpis)

    if stats:
        avg_pass = stats["avg_passages"]
        diff_pass = None if avg_pass is None else facts["passage_count"] - avg_pass
        compare_html = (
            f'<p>同类口径：险种「{esc(stats["category"])}」已入库产品 {fmt_int(stats["product_count"])} 款、'
            f'{fmt_int(stats["insurer_count"])} 家保险公司。覆盖率 = 该项要点已入库款数 ÷ 同类款数；'
            f'均值按同类每款实算后四舍五入到 1 位小数，本款与均值之差同源计算。</p>'
            '<div class="charts">'
            + bar_chart("条款段数：本款 vs 同类平均", [
                ("本款", facts["passage_count"], f'{fmt_int(facts["passage_count"])} 段'),
                ("同类平均", avg_pass, f'{fmt_num(avg_pass)} 段')])
            + bar_chart("责任免除要点条数：本款 vs 同类平均", [
                ("本款", facts["exclusion_count"], f'{facts["exclusion_count"]} 条'),
                ("同类平均", stats["avg_exclusion_items"],
                 f'{fmt_num(stats["avg_exclusion_items"])} 条')])
            + bar_chart("给付比例要点条数：本款 vs 同类平均", [
                ("本款", facts["ratio_count"], f'{facts["ratio_count"]} 条'),
                ("同类平均", stats["avg_ratio_items"],
                 f'{fmt_num(stats["avg_ratio_items"])} 条')])
            + bar_chart("同类要点覆盖率", [
                ("责任免除覆盖率", stats["exclusion_coverage_pct"],
                 f'{fmt_pct(stats["exclusion_coverage_pct"])}'
                 f'（{fmt_int(stats["exclusion_covered"])}/{fmt_int(stats["product_count"])}）'),
                ("给付比例覆盖率", stats["ratio_coverage_pct"],
                 f'{fmt_pct(stats["ratio_coverage_pct"])}'
                 f'（{fmt_int(stats["ratio_covered"])}/{fmt_int(stats["product_count"])}）')],
                max_value=100)
            + '</div>'
            f'<table><tr><th>指标</th><th>本款</th><th>同类平均 / 覆盖率</th><th>差值</th></tr>'
            f'<tr><td>条款段数</td><td>{fmt_int(facts["passage_count"])} 段</td>'
            f'<td>{fmt_num(avg_pass)} 段</td><td>{fmt_diff(diff_pass, " 段")}</td></tr>'
            f'<tr><td>责任免除要点</td><td>{facts["exclusion_count"]} 条</td>'
            f'<td>平均 {fmt_num(stats["avg_exclusion_items"])} 条 · '
            f'覆盖率 {fmt_pct(stats["exclusion_coverage_pct"])}</td>'
            f'<td>{fmt_diff(None if stats["avg_exclusion_items"] is None else facts["exclusion_count"] - stats["avg_exclusion_items"], " 条")}</td></tr>'
            f'<tr><td>给付比例要点</td><td>{facts["ratio_count"]} 条</td>'
            f'<td>平均 {fmt_num(stats["avg_ratio_items"])} 条 · '
            f'覆盖率 {fmt_pct(stats["ratio_coverage_pct"])}</td>'
            f'<td>{fmt_diff(None if stats["avg_ratio_items"] is None else facts["ratio_count"] - stats["avg_ratio_items"], " 条")}</td></tr>'
            '</table>'
            '<p class="sub">条数与段数只反映已入库整理程度，不代表保障范围大小。</p>')
    else:
        compare_html = (f'<p class="missing">同类均值对比{NOT_COUNTED}：'
                        f'{"险种字段为空，无法同类归组" if not product["category"] else "同类已入库产品为 0 款"}，'
                        f'不硬凑均值。</p>')

    timeline_html = '<ul class="timeline">' + "".join(
        f'<li><span class="dot"></span><span class="lab">{esc(item["label"])}</span>'
        f'<span>{esc(item["value"])}'
        + (f'<br><span class="sub">{esc(item["snippet"])}</span>' if item["snippet"] else "")
        + "</span></li>" for item in line) + "</ul>"

    body = (
        f'<h1>{esc(product["product_name"])}</h1>'
        f'<p class="sub">{esc(product["insurer"])} · 产品详情报告（事实整理）</p>'
        f'<p>{_status_cell(product["sales_status"])}</p>'
        f'<div class="kpis">{kpi_html}</div>'
        '<div class="charts">'
        + donut("要点覆盖（责任免除 / 给付比例）", facts["coverage_pct"],
                fmt_pct(facts["coverage_pct"]))
        + bar_chart("要点条数", [
            ("责任免除", facts["exclusion_count"], f'{facts["exclusion_count"]} 条'),
            ("给付比例", facts["ratio_count"], f'{facts["ratio_count"]} 条')])
        + '</div>'
        '<h2>保障图解：给付比例要点</h2>'
        + _items_html(groups["给付比例"], "给付比例")
        + '<h2>免责标红：责任免除逐条</h2>'
        + _items_html(groups["责任免除"], "责任免除")
        + '<h2>时间轴：备案与期限原文</h2>' + timeline_html
        + '<h2>同类均值对比（同险种实算）</h2>' + compare_html
        + '<h2>利益演示（说明书示例）</h2>' + _benefit_detail_html(benefit_summary)
        + '<h2>保险金信托对接</h2>'
        + f'<table><tr><th>字段</th><th>本款情况</th></tr>'
          f'<tr><td>可对接信托公司</td><td>{TRUST_PENDING}</td></tr>'
          f'<tr><td>对接门槛金额</td><td>{TRUST_PENDING}</td></tr>'
          f'<tr><td>对接方式与费用</td><td>{TRUST_PENDING}</td></tr></table>'
          '<p class="sub">信托对接条件以保险公司与信托公司公开文件为准，本报告不列未核实信息。</p>'
        + '<h2>出处与数据日期</h2>'
        + f'<p class="src">出处：{_source_links(product)}<br>'
          f'数据更新日期：{esc(product["updated_at"] or "未标注")} · '
          f'要点状态：责任免除 {esc(product["exclusion_status"] or "未标注")} / '
          f'给付比例 {esc(product["ratio_status"] or "未标注")}</p>'
    )
    return _finish(_shell(f'{product["product_name"]} · 产品详情报告', body,
                          generated_on or _today(), _state_footer(conn)), data, model=model)


# ---------------------------------------------------------------- 对比报告

def _groups_for(conn, pid: str, product: dict, field_groups_by_pid) -> Groups:
    if callable(field_groups_by_pid):
        return _resolve_groups(conn, pid, product, field_groups_by_pid(pid))
    if isinstance(field_groups_by_pid, dict) and pid in field_groups_by_pid:
        return _resolve_groups(conn, pid, product, field_groups_by_pid[pid])
    return _resolve_groups(conn, pid, product, None)


def _first_excerpt(items: list[dict], limit: int = 160) -> str:
    if not items:
        return MISSING
    text = re.sub(r"\s+", " ", items[0]["text"]).strip()
    return text[:limit] + ("……" if len(text) > limit else "")


def compare_report(conn, pids, field_groups_by_pid=None, benefit_summaries=None,
                   model=None, generated_on: Optional[str] = None) -> ReportHTML:
    """2–3 款全维度事实对比。结论只陈述差异，不评价优劣。"""
    ids = list(dict.fromkeys(pids or []))
    if not 2 <= len(ids) <= 3:
        raise ValueError("产品对比需要 2 到 3 款不同的产品。")
    facts_list = []
    for pid in ids:
        product = _product(conn, pid)
        groups = _groups_for(conn, pid, product, field_groups_by_pid)
        present = sum(1 for key in ("责任免除", "给付比例") if groups[key])
        facts_list.append({
            "product": product, "groups": groups,
            "passage_count": _passage_count(conn, pid),
            "exclusion_count": len(groups["责任免除"]),
            "ratio_count": len(groups["给付比例"]),
            "coverage_present": present, "coverage_pct": pct(present, 2),
            "filing_year": filing_year(product["filing_no"]),
        })
    summaries = [(benefit_summaries or {}).get(pid) for pid in ids]
    comparable, benefit_note = benefit_comparable(summaries)

    def row(label: str, values: list[str], raw: Optional[list] = None) -> str:
        keys = raw if raw is not None else values
        diff = len({str(v) for v in keys}) > 1
        cells = "".join(f"<td>{v}</td>" for v in values)
        return f'<tr class="{"diff" if diff else ""}"><th>{esc(label)}</th>{cells}</tr>'

    def plain(values):  # 已转义的纯文本单元格
        return [esc(v) for v in values]

    head = "".join(f'<th>{esc(f["product"]["product_name"])}</th>' for f in facts_list)
    rows = [
        row("保险公司", plain([f["product"]["insurer"] or "未标注" for f in facts_list])),
        row("险种", plain([f["product"]["category"] or "未标注" for f in facts_list])),
        row("备案号", plain([f["product"]["filing_no"] or "未标注" for f in facts_list])),
        row("备案年份", plain([f'{f["filing_year"]} 年' if f["filing_year"] else MISSING
                               for f in facts_list])),
        row("在售状态", [_status_cell(f["product"]["sales_status"])
                         for f in facts_list],
            raw=[f["product"]["sales_status"] for f in facts_list]),
        row("条款段数", plain([f'{fmt_int(f["passage_count"])} 段' for f in facts_list]),
            raw=[f["passage_count"] for f in facts_list]),
        row("责任免除要点条数", plain([f'{f["exclusion_count"]} 条' for f in facts_list]),
            raw=[f["exclusion_count"] for f in facts_list]),
        row("给付比例要点条数", plain([f'{f["ratio_count"]} 条' for f in facts_list]),
            raw=[f["ratio_count"] for f in facts_list]),
        row("要点覆盖", plain([f'{f["coverage_present"]}/2（{fmt_pct(f["coverage_pct"])}）'
                               for f in facts_list]),
            raw=[f["coverage_present"] for f in facts_list]),
        row("责任免除要点摘录（首条）",
            plain([_first_excerpt(f["groups"]["责任免除"]) for f in facts_list])),
        row("给付比例要点摘录（首条）",
            plain([_first_excerpt(f["groups"]["给付比例"]) for f in facts_list])),
        row("保险金信托对接", plain([TRUST_PENDING] * len(facts_list))),
        row("数据更新日期", plain([f["product"]["updated_at"] or "未标注" for f in facts_list])),
        row("出处链接", [_source_links(f["product"]) for f in facts_list],
            raw=[f["product"]["clause_url"] for f in facts_list]),
    ]

    # 结论：只陈述差异，数字与上表同源。
    diffs: list[str] = []
    cats = [f["product"]["category"] or "未标注" for f in facts_list]
    diffs.append("险种" + ("相同，均为「" + cats[0] + "」。" if len(set(cats)) == 1
                           else "不同，分别为：" + "、".join(cats) + "。"))
    for label, key, unit in (("条款段数", "passage_count", "段"),
                             ("责任免除要点条数", "exclusion_count", "条"),
                             ("给付比例要点条数", "ratio_count", "条")):
        values = [f[key] for f in facts_list]
        diffs.append(f'{label}分别为 {"、".join(fmt_int(v) for v in values)} {unit}，'
                     f'相差 {fmt_int(max(values) - min(values))} {unit}'
                     f'（条数与段数只反映已入库整理程度）。')
    years = [f["filing_year"] for f in facts_list]
    diffs.append("备案年份分别为：" + "、".join(
        f"{y} 年" if y else "未提取到" for y in years) + "。")
    stopped = [f["product"]["product_name"] for f in facts_list
               if "停售" in f["product"]["sales_status"]]
    diffs.append(("其中带停售标注：" + "、".join(stopped) + "，投保前请向保险公司核实。"
                  if stopped else "所选产品均未带停售标注，在售状态以各行原文为准。"))
    diffs.append(benefit_note)

    if comparable:
        years_union = sorted({p.get("year") for s in summaries
                                for p in (s.get("points") or []) if p.get("year")})
        benefit_rows = []
        for year in years_union:
            cells = []
            for summary in summaries:
                point = next((p for p in summary.get("points") or []
                              if p.get("year") == year), None)
                irr = point.get("irr") if point else None
                cells.append(f'<td>{fmt_pct(None if irr is None else round_half_up(irr, 2), 2)}</td>')
            benefit_rows.append(f'<tr><td>第 {esc(year)} 年内部收益率</td>' + "".join(cells) + "</tr>")
        benefit_html = (
            f'<p>{esc(benefit_note)}示例条件：'
            f'{esc(summaries[0].get("condition_text") or "未标注")}。'
            f'演示数字不等于保证收益。</p>'
            f'<table><tr><th>指标</th>{head}</tr>' + "".join(benefit_rows) + "</table>")
    else:
        cond_cells = "".join(
            f'<td>{esc(s.get("condition_text")) if s else NOT_COUNTED + "（无利益演示数据）"}</td>'
            for s in summaries)
        benefit_html = (
            f'<p class="missing">{esc(benefit_note)}</p>'
            f'<table><tr><th>利益演示示例条件</th>{head}</tr>'
            f'<tr><td>示例条件</td>{cond_cells}</tr></table>')

    short = [f["product"]["product_name"][:14] for f in facts_list]
    body = (
        '<h1>产品对比报告</h1>'
        f'<p class="sub">{" vs ".join(esc(f["product"]["product_name"]) for f in facts_list)}'
        f' · 全维度事实对比，差异行已高亮</p>'
        '<div class="charts">'
        + bar_chart("条款段数", [(short[i], f["passage_count"],
                                  f'{fmt_int(f["passage_count"])} 段')
                                 for i, f in enumerate(facts_list)])
        + bar_chart("责任免除要点条数", [(short[i], f["exclusion_count"],
                                          f'{f["exclusion_count"]} 条')
                                         for i, f in enumerate(facts_list)])
        + bar_chart("给付比例要点条数", [(short[i], f["ratio_count"],
                                          f'{f["ratio_count"]} 条')
                                         for i, f in enumerate(facts_list)])
        + bar_chart("要点覆盖率", [(short[i], f["coverage_pct"], fmt_pct(f["coverage_pct"]))
                                   for i, f in enumerate(facts_list)], max_value=100)
        + '</div>'
        f'<h2>全维度事实对比表</h2><table><tr><th>维度</th>{head}</tr>'
        + "".join(rows) + "</table>"
        + '<h2>利益演示指标</h2>' + benefit_html
        + '<h2>差异陈述（只列事实）</h2><ul>'
        + "".join(f"<li>{esc(d)}</li>" for d in diffs) + "</ul>"
        + '<p class="sub">以上只陈述已入库事实之间的差异。保障责任、免赔额、等待期等'
          '具体约定请逐款核对条款原文；要点缺失处已标注未提取到，不作推断。</p>'
    )
    data = {"products": [{k: v for k, v in f.items() if k != "groups"} for f in facts_list],
            "benefit_comparable": comparable, "benefit_note": benefit_note, "diffs": diffs}
    return _finish(_shell("产品对比报告", body, generated_on or _today(), _state_footer(conn)), data, model=model)
