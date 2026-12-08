"""把保险条款正文拆成保障责任、给付比例、责任免除条目。

只做切片：条目引文、名称、章节号、金额原文都是条款文本里的连续子串。
对不上的条目状态写「数据补充中」，引文留空。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS_IN = "已入库"
STATUS_GAP = "数据补充中"
KINDS = ("保障责任", "给付比例", "责任免除")
KIND_CODE = {"保障责任": "duty", "给付比例": "ratio", "责任免除": "excl"}

SECTION_RE = re.compile(
    r"(?m)^[ \t\f]*(?P<num>\d{1,2}(?:\.\d+){1,2})[ \t]+(?P<title>保险责任|责任免除|给付比例|赔付比例)(?P<rest>[^\n]*)$"
)
# 中信保诚条款把标题放在编号前面：「保险责任       1.1   在本合同……」
SECTION_TITLE_FIRST = re.compile(
    r"(?m)^[ \t\f]*(?P<title>保险责任|责任免除|给付比例|赔付比例)[ \t]{2,}(?P<num>\d{1,2}(?:\.\d+){1,2})[ \t]+\S"
)
TITLE_FIRST_BOUNDARY = re.compile(
    r"(?m)^[ \t\f]*[\u4e00-\u9fff]{2,16}[ \t]{2,}\d{1,2}(?:\.\d+){1,2}[ \t]+\S"
)
BOUNDARY_RE = re.compile(
    r"(?m)^[ \t\f]*(?:(?P<chapter>第[0-9一二三四五六七八九十百]+章)[ \t]+\S"
    r"|(?P<sec>\d{1,2}(?:\.\d+){1,2})[ \t]+\S|(?P<bare>\d{1,2})[ \t]{2,}\S)"
)
CHILD_RE_TMPL = r"(?m)^[ \t\f]*(?P<num>{num}\.\d+)[ \t]+(?P<rest>\S[^\n]*)$"
BENEFIT_ENUM_RE = re.compile(
    r"(?m)^[ \t\f]*(?P<label>\d{1,2}[、.．](?!\d)|[（(][一二三四五六七八九十]+[）)])[ \t]*(?P<rest>[^\n]{0,80})$"
)
INLINE_BENEFIT_RE = re.compile(
    r"(?:(?<=\n)|(?<=[ \t]{2}))（[一二三四五六七八九十]+）[ \t]*[^\n]{0,24}保险金"
)
PAY_ENUM_RE = re.compile(
    r"(?m)^[ \t\f]*\d{1,2}[、.．](?!\d)[ \t]*(?P<rest>[^\n]*(?:给付比例|赔付比例|免赔额)[^\n]*)$"
)
EXCL_RE = re.compile(
    r"(?m)^[ \t\f]*(?P<label>[（(]\d{1,2}[）)]|\d{1,2}[、.．](?!\d)|[（(][一二三四五六七八九十]+[）)]|发生上述)[ \t]*(?P<rest>[^\n]*)$"
)
FIGURE_RE = re.compile(
    r"\d+(?:\.\d+)?[ \t]*万元|\d+(?:\.\d+)?[ \t]*元|\d+(?:\.\d+)?[ \t]*%"
    r"|\d+(?:\.\d+)?[ \t]*\n[ \t]*倍|\d+(?:\.\d+)?[ \t]*倍"
)
SCHEDULE_LINE_RE = re.compile(r"给付比例")
LABEL_RE = re.compile(
    r"^[ \t\f]*(\d{1,2}(?:\.\d+){1,3}|\d{1,2}[、.．](?!\d)|[（(]\d{1,2}[）)]|[（(][一二三四五六七八九十]+[）)]|发生上述)"
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS source_texts(
  product_id TEXT NOT NULL,
  doc_kind TEXT NOT NULL,
  path TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL,
  text TEXT NOT NULL,
  PRIMARY KEY(product_id, doc_kind)
);
CREATE TABLE IF NOT EXISTS clause_items(
  item_id TEXT PRIMARY KEY,
  product_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  name TEXT NOT NULL,
  quote TEXT NOT NULL,
  section TEXT NOT NULL DEFAULT '',
  item_label TEXT NOT NULL DEFAULT '',
  page INTEGER,
  page_end INTEGER,
  char_start INTEGER,
  char_end INTEGER,
  source_file TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS item_figures(
  id INTEGER PRIMARY KEY,
  item_id TEXT NOT NULL,
  raw TEXT NOT NULL,
  value REAL,
  unit TEXT NOT NULL,
  quote_index INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS source_files(
  product_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  listing_page TEXT NOT NULL DEFAULT '',
  filename TEXT NOT NULL DEFAULT '',
  text_file TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(product_id, kind)
);
"""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def page_of(text: str, offset: int) -> int:
    return text.count("\f", 0, max(0, offset)) + 1


def _boundary(text: str, pos: int, sec_num: str, *, title_first: bool = False) -> int:
    hits = []
    for m in BOUNDARY_RE.finditer(text, pos + 1):
        token = m.group("chapter") or m.group("sec") or m.group("bare")
        if token == sec_num or (sec_num and token.startswith(sec_num + ".")):
            continue
        # 标题在前的条款里，「1   一般生存保险金」不是新章节。
        if title_first and m.group("bare"):
            continue
        hits.append(m.start())
        break
    if title_first:
        m = TITLE_FIRST_BOUNDARY.search(text, pos + 1)
        if m:
            hits.append(m.start())
    return min(hits) if hits else len(text)


def find_sections(text: str, title: str) -> list[tuple[int, int, str]]:
    """返回 (start, end, section_no)。只留跨度超过 200 字、且互不重叠的正文段。"""
    found = []
    matches = [(m, False) for m in SECTION_RE.finditer(text)]
    matches += [(m, True) for m in SECTION_TITLE_FIRST.finditer(text)]
    for m, title_first in matches:
        if m.group("title") != title and not (title == "给付比例" and m.group("title") == "赔付比例"):
            continue
        num = m.group("num")
        # 给付比例可能是 2.5.4，保险责任 / 责任免除取「2.4」这种两段编号，避免把 2.4.1 当成整章。
        if title in ("保险责任", "责任免除") and num.count(".") != 1:
            continue
        end = _boundary(text, m.start(), num, title_first=title_first)
        if end - m.start() < 200:
            continue
        body = text[m.start():min(end, m.start() + 800)]
        if title == "责任免除" and "因下列" not in body and "不承担" not in body:
            continue
        if title == "保险责任" and not any(
            token in body for token in ("我们承担", "我们按照", "承担如下", "承担以下", "承担保险责任")
        ):
            continue
        found.append((m.start(), end, num))
    found.sort(key=lambda x: (x[1] - x[0]), reverse=True)
    kept = []
    for span in found:
        if any(not (span[1] <= k[0] or span[0] >= k[1]) for k in kept):
            continue
        kept.append(span)
    kept.sort()
    return kept


def _markers(text: str, start: int, end: int, kind: str) -> list[int]:
    region = text[start:end]
    points = []
    if kind == "责任免除":
        for m in EXCL_RE.finditer(region):
            if m.start() < 5:
                continue
            points.append(start + m.start())
        return sorted(set(points))
    parent = SECTION_RE.match(text[start:end])
    sec = parent.group("num") if parent else ""
    if sec:
        for m in re.finditer(CHILD_RE_TMPL.format(num=re.escape(sec)), region):
            if m.start() > 0:
                points.append(start + m.start())
    for m in BENEFIT_ENUM_RE.finditer(region):
        rest = m.group("rest")
        if any(token in rest for token in ("保险金", "豁免", "给付比例", "赔付比例", "养老年金", "关爱金")) or rest.startswith("年金"):
            if m.start() > 0:
                points.append(start + m.start())
    for m in PAY_ENUM_RE.finditer(region):
        if m.start() > 0:
            points.append(start + m.start())
    for m in INLINE_BENEFIT_RE.finditer(region):
        if m.start() > 0:
            points.append(start + m.start())
    # 2.4.3.1 这种四级编号，只在该行就是责任名称时切开。
    for m in re.finditer(r"(?m)^[ \t\f]*\d{1,2}(?:\.\d+){3}[ \t]+([^\n]*)$", region):
        rest = m.group(1).strip()
        if m.start() > 0 and _is_benefit_title(rest):
            points.append(start + m.start())
    for m in re.finditer(r"(?m)^[ \t\f]*[（(]\d{1,2}[）)][ \t]*([^\n]{0,24})", region):
        rest = m.group(1).strip()
        if m.start() > 0 and rest.startswith(("养老年金", "身故保险金", "满期保险金", "生存保险金", "年金")):
            points.append(start + m.start())
    # 中信保诚把责任名称单独写成「（1） 重大疾病保险金」「一、 一般医疗保险金」。
    # 只在标题在前的条款里切，并且该行本身就是名称，避免改动前几批已经入库的切法。
    if SECTION_TITLE_FIRST.match(region):
        for m in re.finditer(r"(?m)^[ \t\f]*[（(]\d{1,2}[）)][ \t]+([^\n]*)$", region):
            rest = m.group(1).strip()
            if m.start() > 0 and _is_benefit_title(rest):
                points.append(start + m.start())
        for m in re.finditer(r"(?m)^[ \t\f]*[一二三四五六七八九十]+[、.．][ \t]*([^\n]*)$", region):
            rest = m.group(1).strip()
            if m.start() > 0 and _is_benefit_title(rest):
                points.append(start + m.start())
    return sorted(set(points))


def _is_benefit_title(rest: str) -> bool:
    return len(rest) <= 24 and "、" not in rest and "。" not in rest and (
        rest.endswith("保险金") or rest in ("养老年金", "年金"))


def _menu_stub(quote: str) -> bool:
    """责任清单里单独成条的名称。正文在后面的分条里，清单本身不记成责任。"""
    compact = "".join(quote.split())
    if len(compact) > 40 or any(token in compact for token in ("若", "我们", "给付", "不承担")):
        return False
    return compact.endswith(("；", "。")) and "保险金" in compact


def _line_name(quote: str) -> tuple[str, str]:
    """返回 (name, item_label)。name 必须是 quote 的连续子串，否则为「数据补充中」。"""
    first = quote.split("\n", 1)[0].replace("\f", "")
    label = ""
    m = LABEL_RE.match(first)
    rest = first
    if m:
        label = m.group(1)
        rest = first[m.end():].strip()
    title = rest.strip()
    split = re.match(r"(\S(?:.{0,40}?))[ \t]{2,}(\S.*)$", title)
    if split:
        title = split.group(1).strip()
    if title and title in quote:
        return title[:80], label if label and label in quote else ""
    if label and label in quote:
        return label, label
    m2 = re.search(r"[^\s\f]{2,24}", quote)
    if m2:
        return m2.group(0), label if label and label in quote else ""
    return STATUS_GAP, ""


def _section_of(quote: str, parent: str) -> str:
    m = re.match(r"[ \t\f]*(\d{1,2}(?:\.\d+){1,2})", quote)
    if m:
        return m.group(1)
    return parent


def _figures(quote: str) -> list[dict]:
    out = []
    for m in FIGURE_RE.finditer(quote):
        raw = m.group(0)
        if raw.rstrip().endswith("倍") and "保险" not in quote and "给付" not in quote:
            continue
        parsed = _parse_figure(raw)
        if not parsed:
            continue
        value, unit = parsed
        out.append({"raw": raw, "value": value, "unit": unit, "quote_index": m.start()})
    return out


def _parse_figure(raw: str) -> tuple[float, str] | None:
    compact = re.sub(r"\s+", "", raw)
    m = re.fullmatch(r"(-?)(\d+(?:\.\d+)?)(万元|元|%|倍|周岁)", compact)
    if not m:
        return None
    sign = -1.0 if m.group(1) else 1.0
    return sign * float(m.group(2)), m.group(3)


def _slice_item(product_id: str, text: str, start: int, end: int, kind: str, parent: str,
                source_file: str, source_url: str) -> dict | None:
    quote = text[start:end]
    if len(quote.strip()) < 12:
        return None
    # 条目在下一个条目标题处结束，去掉尾部多余空行，但必须仍是原文切片。
    trimmed = quote.rstrip()
    if len(trimmed) < 12:
        return None
    end = start + len(trimmed)
    quote = text[start:end]
    name, label = _line_name(quote)
    section = _section_of(quote, parent)
    head = quote.split("\n", 1)[0]
    if kind != "责任免除" and ("给付比例" in head or "赔付比例" in head or "免赔额" in head):
        kind = "给付比例"
    return {
        "kind": kind,
        "status": STATUS_IN,
        "name": name,
        "quote": quote,
        "section": section,
        "item_label": label,
        "page": page_of(text, start),
        "page_end": page_of(text, end - 1),
        "char_start": start,
        "char_end": end,
        "source_file": source_file,
        "source_url": source_url,
        "figures": _figures(quote),
        "reason": "",
    }


def _ratio_blocks(text: str) -> list[tuple[int, int, str]]:
    """附表里单独成块、逐行写出百分数的给付比例表。只切到表结束，不把后面的伤残代码表带进来。"""
    spans = []
    key = "伤残等级与保险金给付比例关系表"
    start_at = 0
    while True:
        i = text.find(key, start_at)
        if i < 0:
            break
        start_at = i + len(key)
        window = text[i:i + 700]
        if "一级" not in window or "100%" not in window or "十级" not in window:
            continue
        line = text.rfind("\n", 0, i) + 1
        ten = window.find("十级")
        end = i + ten
        end = text.find("\n", end)
        if end < 0:
            end = len(text)
        section = "附表" if "附表" in text[max(0, line - 80):line + 20] else "附件 1"
        if section not in text:
            section = STATUS_GAP
        spans.append((line, end, section))
    key2 = "人身保险骨折程度与保险金给付比例表"
    start_at = 0
    while True:
        i = text.find(key2, start_at)
        if i < 0:
            break
        start_at = i + len(key2)
        if "开放性骨折" not in text[i:i + 800]:
            continue
        line = text.rfind("\n", 0, i) + 1
        marker = "所有同侧跗骨作为同一骨处理。"
        j = text.find(marker, i)
        if j > 0:
            section = "附件 2" if "附件 2" in text[max(0, line - 40):line + 80] else STATUS_GAP
            if section != STATUS_GAP and section not in text:
                section = STATUS_GAP
            spans.append((line, j + len(marker), section))
        break
    return spans


def _schedule_lines(text: str, covered: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """主文之外、单独成行、同时写出给付比例和百分数的短句。多列挤在一行的金额表不收。"""
    spans = []
    for m in SCHEDULE_LINE_RE.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        if line_end < 0:
            line_end = len(text)
        if any(line_start >= a and line_end <= b for a, b in covered):
            continue
        line = text[line_start:line_end]
        stripped = line.strip().replace("\f", "")
        if not stripped.startswith("给付比例") or "可选择" not in stripped or "%" not in stripped:
            continue
        if len(stripped) > 100 or len(stripped) < 8:
            continue
        spans.append((line_start, line_end))
    uniq = []
    seen = set()
    for span in spans:
        if span in seen:
            continue
        seen.add(span)
        uniq.append(span)
    return uniq


def _nearby_heading(text: str, pos: int) -> str:
    window = text[max(0, pos - 2500):pos]
    for line in reversed(window.splitlines()):
        s = line.replace("\f", "").strip()
        if not s or len(s) > 40:
            continue
        if "保障计划表" in s or s.startswith("附表") or SECTION_RE.match(line.replace("\f", "")):
            if s in text:
                return s
    return STATUS_GAP


def parse_items(product_id: str, text: str, source_file: str, source_url: str) -> list[dict]:
    raw: list[dict] = []
    covered: list[tuple[int, int]] = []
    for title, kind in (("保险责任", "保障责任"), ("给付比例", "给付比例"), ("责任免除", "责任免除")):
        for start, end, num in find_sections(text, title):
            points = [start, *_markers(text, start, end, "责任免除" if kind == "责任免除" else "保障责任"), end]
            for a, b in zip(points, points[1:]):
                item = _slice_item(product_id, text, a, b, kind, num, source_file, source_url)
                if item:
                    raw.append(item)
                    covered.append((item["char_start"], item["char_end"]))
    for a, b in _schedule_lines(text, covered):
        item = _slice_item(product_id, text, a, b, "给付比例", "", source_file, source_url)
        if not item:
            continue
        if not re.fullmatch(r"\d{1,2}(?:\.\d+)+", item["section"] or ""):
            item["section"] = "保障计划表" if "保障计划表" in text[:a] else _nearby_heading(text, a)
        raw.append(item)
    for a, b, section in _ratio_blocks(text):
        if any(not (b <= x or a >= y) for x, y in covered):
            continue
        item = _slice_item(product_id, text, a, b, "给付比例", section, source_file, source_url)
        if not item:
            continue
        item["kind"] = "给付比例"
        item["section"] = section
        raw.append(item)
        covered.append((item["char_start"], item["char_end"]))

    # 保障责任里已经写明比例或金额的，再记一条给付比例，引文仍是同一段原文。
    twins = []
    for item in raw:
        if item["kind"] != "保障责任" or not item["figures"]:
            continue
        twin = dict(item)
        twin["kind"] = "给付比例"
        twin["figures"] = [dict(fig) for fig in item["figures"]]
        twins.append(twin)
    raw.extend(twins)
    duty_spans = [(a, b) for a, b, _n in find_sections(text, "保险责任")]
    for a, b in _paragraphs(text):
        if "较晚者" in text[a:b]:
            nxt = text.find("9.2", b)
            if nxt > b:
                line = text.rfind("\n", a, nxt)
                if line > a:
                    b = line
        quote = text[a:b]
        in_duty = any(not (b <= x or a >= y) for x, y in duty_spans)
        if in_duty or _is_guarantee(quote) or any(token in quote for token in ("开始领取日", "开始领取年龄", "起始领取年龄")):
            raw.extend(_annuity_items(product_id, text, a, b, source_file, source_url))
    for start, end, kind, name in _rule_blocks(text):
        if "演示" in text[start:end] or "假设红利" in text[start:end]:
            continue
        item = _slice_item(product_id, text, start, end, kind, "", source_file, source_url)
        if not item or name not in item["quote"]:
            continue
        item["kind"] = kind
        item["name"] = name
        if kind == "费率调整":
            fixed = []
            for fig in item["figures"]:
                idx = fig["quote_index"]
                if idx > 0 and item["quote"][idx - 1] == "-":
                    fig = dict(fig)
                    fig["quote_index"] = idx - 1
                    fig["raw"] = item["quote"][idx - 1:idx + len(fig["raw"])]
                    parsed = _parse_figure(fig["raw"])
                    if parsed:
                        fig["value"], fig["unit"] = parsed
                fixed.append(fig)
            item["figures"] = fixed
        raw.append(item)
    raw = [it for it in raw if not (it["kind"] == "保障责任" and _menu_stub(it["quote"]))]

    grouped = {k: [it for it in raw if it["kind"] == k] for k in KINDS}
    items = []
    for kind in KINDS:
        rows = grouped[kind]
        if not rows:
            items.append({
                "item_id": f"{product_id}-{KIND_CODE[kind]}-000",
                "kind": kind,
                "status": STATUS_GAP,
                "name": STATUS_GAP,
                "quote": "",
                "section": "",
                "item_label": "",
                "page": None,
                "page_end": None,
                "char_start": None,
                "char_end": None,
                "source_file": source_file,
                "source_url": source_url,
                "figures": [],
                "reason": _gap_reason(kind),
            })
            continue
        for n, item in enumerate(rows, 1):
            item["item_id"] = f"{product_id}-{KIND_CODE[kind]}-{n:03d}"
            items.append(item)
    extra = [it for it in raw if it["kind"] in ("年金领取", "保证利率", "分红规则", "费率调整")]
    seen = set()
    seq = {"年金领取": 0, "保证利率": 0, "分红规则": 0, "费率调整": 0}
    code = {"年金领取": "ann", "保证利率": "gr", "分红规则": "div", "费率调整": "adj"}
    for item in extra:
        key = (item["kind"], item["name"], item["char_start"], item["char_end"])
        if key in seen:
            continue
        seen.add(key)
        seq[item["kind"]] += 1
        item["item_id"] = f"{product_id}-{code[item['kind']]}-{seq[item['kind']]:03d}"
        items.append(item)
    return items


def _rule_blocks(text: str) -> list[tuple[int, int, str, str]]:
    """分红规则和费率调整规则。只切条款里写明规则的章节，不收红利演示或假设红利。"""
    out = []
    specs = (
        ("保单红利", "分红规则", "保单红利"),
        ("保险费率调整", "费率调整", "保险费率调整"),
    )
    for title, kind, name in specs:
        found = re.search(
            rf"(?m)^[ \t\f]*{title}[ \t]{{2,}}\d{{1,2}}(?:\.\d+){{1,2}}[ \t]+\S", text)
        if not found:
            continue
        end = _next_rule_end(text, found.end())
        out.append((found.start(), end, kind, name))
    # 只有真有「保单红利」专节的产品才收这些段落。19 的名词释义提到储存生息利率，但没有分红专节，不收。
    if any(kind == "分红规则" for _a, _b, kind, _n in out):
        for key, kind, name in (
            ("我们不分配红利", "分红规则", "不分配红利"),
            ("红利分配而产生的相关利益是不", "分红规则", "红利分配"),
            ("不再享有保险单借款、红利", "分红规则", "现金红利"),
            ("公布现金红利储存生息利率", "分红规则", "现金红利储存生息利率"),
            ("有效保险金额的基础", "给付比例", "有效保险金额"),
        ):
            i = text.find(key)
            if i < 0:
                continue
            start = text.rfind("\n\n", 0, i)
            start = 0 if start < 0 else start + 2
            end = text.find("\n\n", i)
            end = len(text) if end < 0 else end
            bound = TITLE_FIRST_BOUNDARY.search(text, i)
            if bound and bound.start() < end:
                end = bound.start()
            # 递增比例的计算公式在下一段，收到下一节标题为止，仍是 1.1 的原文。
            if key == "有效保险金额的基础" and bound and start < bound.start() < start + 1200:
                end = bound.start()
            if name not in text[start:end]:
                continue
            if "演示" in text[start:end] or "假设" in text[start:end]:
                continue
            out.append((start, end, kind, name))
    out.extend(_payout_lines(text))
    return out


def _payout_lines(text: str) -> list[tuple[int, int, str, str]]:
    """费率可调医疗险附录里能单独成句的赔付比例。多列金额表不整表入库。"""
    i = -1
    start_at = 0
    while True:
        found = text.find("附录 1 保险计划表", start_at)
        if found < 0:
            break
        start_at = found + 8
        if "赔付比例" in text[found:found + 2500]:
            i = found
    if i < 0:
        return []
    j = text.find("附录 2", i + 10)
    if j < 0:
        return []
    block = text[i:j]
    spans = []
    # 一般医疗：三行写明医院和百分数。
    a = block.find("公立医院普通部：")
    b = block.find("90%", a if a >= 0 else 0)
    if a >= 0 and b > a and "60%" in block[a:b + 3]:
        end = block.find("\n", b)
        spans.append((i + a, i + (end if end > 0 else b + 3), "给付比例", "赔付比例"))
    # 质子重离子：赔付比例和 100% 在同一行。
    key = "离子医疗"
    k = block.find(key)
    if k >= 0:
        line = block.rfind("\n", 0, k) + 1
        line_end = block.find("\n", k)
        row = block[line:line_end if line_end > 0 else len(block)]
        if "赔付比例" in row and "100%" in row:
            spans.append((i + line, i + (line_end if line_end > 0 else len(block)), "给付比例", "赔付比例"))
    return spans


def _next_rule_end(text: str, pos: int) -> int:
    hits = []
    m = TITLE_FIRST_BOUNDARY.search(text, pos)
    if m:
        hits.append(m.start())
    m = re.search(r"(?m)^[ \t\f]*\d{1,2}[ \t]{2,}如何", text[pos:])
    if m:
        hits.append(pos + m.start())
    return min(hits) if hits else len(text)


def _paragraphs(text: str) -> list[tuple[int, int]]:
    out = []
    i = 0
    while i < len(text):
        m = re.search(r"\n[ \t]*\n", text[i:])
        if not m:
            if text[i:].strip():
                out.append((i, len(text)))
            break
        end = i + m.start()
        if text[i:end].strip():
            out.append((i, end))
        i = i + m.end()
    return out


def _is_guarantee(quote: str) -> bool:
    return "最低保证利率" in quote and "演示" not in quote and re.search(r"\d+(?:\.\d+)?[ \t]*%", quote) is not None


def _annuity_names(quote: str) -> list[tuple[str, str]]:
    """返回 (kind, name)。name 必须是 quote 里的连续文字。演示利率不收。结算利率本身不单列。"""
    if "演示" in quote:
        return []
    found = []
    if _is_guarantee(quote):
        found.append(("保证利率", "最低保证利率"))
    if any(token in quote for token in ("开始领取年龄", "开始领取日")) and "给付比例为" not in quote:
        name = "开始领取年龄" if "开始领取年龄" in quote else "开始领取日"
        found.append(("年金领取", name))
    if "领取频率" in quote or ("按年领取" in quote and "按月领取" in quote):
        name = "领取频率" if "领取频率" in quote else "按年领取"
        found.append(("年金领取", name))
    if "给付比例" in quote and "年金" in quote and re.search(r"\d+(?:\.\d+)?[ \t]*%", quote) and not _is_guarantee(quote):
        found.append(("年金领取", "给付比例"))
    if "保单周年日" in quote and any(token in quote for token in ("生存保险金", "养老年金", "关爱金", "特别关爱金")) and "%" in quote:
        found.append(("年金领取", "保单周年日"))
    # 同方全球年金把「开始」写成「起始」，月领写成「年领方式 / 月领方式」。旧条款没有这些写法。
    if "起始领取年龄" in quote and ("五种" in quote or "不得变更" in quote):
        found.append(("年金领取", "起始领取年龄"))
    if ("年领方式" in quote or "月领方式" in quote) and "基本保险金额" in quote and ("倍" in quote or "0.085" in quote):
        found.append(("年金领取", "年领方式" if "年领方式" in quote else "月领方式"))
    if "保证领取期" in quote and "合计领取" in quote:
        found.append(("年金领取", "保证领取期"))
    if ("生存年金" in quote and "保单周年日" in quote and "%" in quote
            and "开始领取日" not in quote and "开始领取年龄" not in quote):
        found.append(("年金领取", "生存年金"))
    return found


def _age_figures(quote: str, figures: list[dict]) -> list[dict]:
    out = [dict(fig) for fig in figures]
    used = {fig["quote_index"] for fig in out}
    for m in re.finditer(r"\d{1,3}[ \t]*周岁", quote):
        if m.start() in used:
            continue
        raw = m.group(0)
        out.append({"raw": raw, "value": float(re.match(r"\d+", raw).group()), "unit": "周岁", "quote_index": m.start()})
    return out


def _annuity_items(product_id: str, text: str, start: int, end: int, source_file: str, source_url: str) -> list[dict]:
    quote = text[start:end]
    out = []
    for kind, name in _annuity_names(quote):
        if name not in quote:
            continue
        item = _slice_item(product_id, text, start, end, kind, "", source_file, source_url)
        if not item:
            continue
        item["kind"] = kind
        item["name"] = name
        if kind == "年金领取":
            item["figures"] = _age_figures(item["quote"], item["figures"])
        elif kind == "保证利率":
            # 只留百分数。这段里的 1% 是条款写明的最低保证利率，不是演示利率或结算利率。
            item["figures"] = [fig for fig in item["figures"] if fig["unit"] == "%"]
        out.append(item)
    return out


def _gap_reason(kind: str) -> str:
    if kind == "给付比例":
        return "条款正文里没有定位到给付比例、百分数或金额的原文条目。"
    if kind == "责任免除":
        return "条款正文里没有定位到「责任免除」章节。"
    return "条款正文里没有定位到「保险责任」章节。"


def validate_items(text: str, items: list[dict]) -> list[str]:
    errors = []
    seen = set()
    for item in items:
        iid = item.get("item_id", "")
        if iid in seen:
            errors.append(f"{iid} 重复")
        seen.add(iid)
        status = item.get("status")
        quote = item.get("quote") or ""
        if status == STATUS_GAP:
            if quote:
                errors.append(f"{iid} 标了数据补充中，引文却不是空的")
            if item.get("name") != STATUS_GAP:
                errors.append(f"{iid} 数据补充中的名称应写数据补充中")
            if item.get("figures"):
                errors.append(f"{iid} 数据补充中不应带数值")
            continue
        if status != STATUS_IN:
            errors.append(f"{iid} 状态无法识别")
            continue
        if not quote:
            errors.append(f"{iid} 已入库但没有引文")
            continue
        start, end = item.get("char_start"), item.get("char_end")
        if not isinstance(start, int) or not isinstance(end, int):
            errors.append(f"{iid} 缺少原文位置")
            continue
        if text[start:end] != quote:
            errors.append(f"{iid} 引文与原文切片不一致")
        if quote not in text:
            errors.append(f"{iid} 引文不是原文的连续子串")
        name = item.get("name") or ""
        if name != STATUS_GAP and name not in quote:
            errors.append(f"{iid} 名称不在引文中")
        section = item.get("section") or ""
        if section and section != STATUS_GAP and section not in text:
            errors.append(f"{iid} 章节号不在原文中")
        label = item.get("item_label") or ""
        if label and label not in quote:
            errors.append(f"{iid} 条号不在引文中")
        if item.get("page") != page_of(text, start):
            errors.append(f"{iid} 起始页码与原文分页符不一致")
        if item.get("page_end") != page_of(text, end - 1):
            errors.append(f"{iid} 结束页码与原文分页符不一致")
        for fig in item.get("figures") or []:
            raw = fig.get("raw") or ""
            idx = fig.get("quote_index")
            if not isinstance(idx, int) or quote[idx:idx + len(raw)] != raw:
                errors.append(f"{iid} 数值原文不在引文的记录位置")
                continue
            parsed = _parse_figure(raw)
            if not parsed or parsed != (fig.get("value"), fig.get("unit")):
                errors.append(f"{iid} 数值字段与引文中的「{raw}」不一致")
    return errors


def file_magic_ok(path: Path) -> bool:
    head = path.read_bytes()[:8]
    suf = path.suffix.lower()
    if suf == ".pdf":
        return head.startswith(b"%PDF")
    if suf == ".xlsx":
        return head.startswith(b"PK")
    if suf == ".xls":
        return head.startswith(b"\xd0\xcf\x11\xe0")
    if suf == ".txt":
        return True
    return False


def write_db(db_path: Path, products: list[dict], texts: dict[tuple[str, str], str]) -> None:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)
    for (pid, kind), text in texts.items():
        conn.execute(
            "INSERT INTO source_texts(product_id, doc_kind, path, url, sha256, text) VALUES(?,?,?,?,?,?)",
            (pid, kind, "", "", sha256_text(text), text),
        )
    for prod in products:
        pid = prod["product_id"]
        src = prod["source_text"]
        conn.execute(
            "UPDATE source_texts SET path=?, url=? WHERE product_id=? AND doc_kind=?",
            (src["text_file"], src["url"], pid, "保险条款"),
        )
        for f in prod["files"]:
            conn.execute(
                "INSERT INTO source_files(product_id, kind, status, url, listing_page, filename, text_file, sha256, reason)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (pid, f["kind"], f["status"], f.get("url") or "", f.get("listing_page") or "",
                 f.get("filename") or "", f.get("text_file") or "", f.get("sha256") or "", f.get("reason") or ""),
            )
        for item in prod["items"]:
            conn.execute(
                "INSERT INTO clause_items(item_id, product_id, kind, status, name, quote, section, item_label,"
                " page, page_end, char_start, char_end, source_file, source_url, reason)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (item["item_id"], pid, item["kind"], item["status"], item["name"], item["quote"],
                 item.get("section") or "", item.get("item_label") or "", item.get("page"), item.get("page_end"),
                 item.get("char_start"), item.get("char_end"), item.get("source_file") or "",
                 item.get("source_url") or "", item.get("reason") or ""),
            )
            for fig in item.get("figures") or []:
                conn.execute(
                    "INSERT INTO item_figures(item_id, raw, value, unit, quote_index) VALUES(?,?,?,?,?)",
                    (item["item_id"], fig["raw"], fig["value"], fig["unit"], fig["quote_index"]),
                )
    conn.commit()
    conn.close()
