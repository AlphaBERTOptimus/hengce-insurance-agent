"""付费 PDF 的第 1 页。只读引擎已经算出的数字，不另算缺口。"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

PINE = (23, 53, 44)
GOLD = (201, 164, 92)
PAPER = (244, 241, 234)
CLAY = (140, 70, 51)
INK = (24, 34, 30)
MUTED = (107, 117, 112)
TRACK = (229, 223, 211)
WHITE = (255, 254, 251)

_ROLE = {
    "zh": {
        "self": "主要收入来源",
        "spouse": "配偶",
        "child": "子女",
        "other": "其他同住成年人",
    },
    "en": {
        "self": "Primary income",
        "spouse": "Spouse",
        "child": "Child",
        "other": "Other adult",
    },
}

_COPY = {
    "zh": {
        "date": "出具日期",
        "case_date": "案例日期",
        "family": "家庭关系",
        "gaps": "缺口",
        "death": "身故",
        "critical": "重疾",
        "need": "需要",
        "have": "已有",
        "gap": "缺口",
        "na": "不适用，不是 0",
        "blocked": "待核实，不当作 0",
        "years": "3 年与 5 年",
        "check": "责任核对提示",
        "medical": "医疗",
        "accident": "意外",
        "no_amount": "不列金额",
        "checked": "已核对",
        "unknown": "有未知项，不当作 0",
        "oral": "有口述待确认",
        "disclaimer": "需求分析辅助，不构成投保建议。结论须经纪人审核。本页不列产品。",
        "rule": "规则版本",
        "assumption": "假设版本",
        "hash": "输入哈希",
        "also": "身故与重疾也不能相加。",
    },
    "en": {
        "date": "Issued",
        "case_date": "Case date",
        "family": "Household",
        "gaps": "Gaps",
        "death": "Death",
        "critical": "Critical illness",
        "need": "Need",
        "have": "In place",
        "gap": "Gap",
        "na": "Not applicable, not 0",
        "blocked": "To verify, not treated as 0",
        "years": "3-year and 5-year",
        "check": "Cover checklist",
        "medical": "Medical",
        "accident": "Accident",
        "no_amount": "no amounts",
        "checked": "checked",
        "unknown": "has an unknown item, not treated as 0",
        "oral": "verbal, still to verify",
        "disclaimer": "Needs analysis. Not advice to buy, and no product is recommended. A broker must review the conclusion.",
        "rule": "Rules",
        "assumption": "Assumptions",
        "hash": "Input",
        "also": "Do not add death and critical illness together.",
    },
}


def draw_client_page(
    pdf,
    result: dict[str, Any],
    *,
    lang: str,
    branding: dict | None,
    fictional: bool,
    issued: str,
    case_date: str = "",
    place_logo: Callable[..., float],
) -> None:
    copy = _COPY["en"] if lang == "en" else _COPY["zh"]
    roles = _ROLE["en"] if lang == "en" else _ROLE["zh"]
    pdf.set_fill_color(*PAPER)
    pdf.rect(0, 0, pdf.w, pdf.h, style="F")
    y = _header(pdf, result, copy, branding, issued, case_date, place_logo)
    members = list(result["death"]["members"])
    family_rows = 2 if any(item.get("role") == "child" for item in members) and any(item.get("role") != "child" for item in members) else 1
    layout = _layout(max(1, len(members)), family_rows, pdf.h, y)
    y = _family(pdf, result, copy, roles, 12, y + 3, pdf.w - 24, layout)
    y = _note(pdf, result, copy, 12, y + 3, pdf.w - 24, layout)
    y = _gaps(pdf, result, copy, lang, 12, y + 2, pdf.w - 24, layout)
    y = _years(pdf, result, copy, lang, 12, y + 3, pdf.w - 24, layout)
    _checks(pdf, result, copy, 12, y + 3, pdf.w - 24, layout)
    _disclaimer(pdf, result, copy, fictional)


def _layout(count: int, family_rows: int, page_h: float, top: float) -> dict[str, float]:
    """按人数把家庭图和条形图放大到接近页脚，人多时再收回去。"""
    bottom = page_h - 36
    fixed = 16 + 12 + 7 * 4 + 8
    budget = max(80, bottom - top - fixed)
    card, row, year, bridge = 36.0, 32.0, 8.5, 12.0
    def total() -> float:
        return family_rows * card + (bridge if family_rows > 1 else 0) + count * row + count * year
    while total() > budget and (row > 13 or card > 16 or year > 5.6 or bridge > 5):
        if row > 13:
            row -= 0.5
        elif card > 16:
            card -= 0.5
        elif year > 5.6:
            year -= 0.25
        else:
            bridge -= 0.5
    spare = budget - total()
    if spare > 2 and count <= 4:
        card = min(42, card + spare * 0.42 / family_rows)
        row = min(38, row + spare * 0.4 / count)
        year = min(11, year + spare * 0.12 / count)
    name = min(13, 8 + max(0, card - 16) * 0.2)
    return {
        "card_h": card,
        "bridge": bridge if family_rows > 1 else 4,
        "card_max_w": 80 if count <= 4 else 46,
        "name_size": name,
        "role_size": max(7, name - 2),
        "gap_row": row,
        "bar_size": min(11, 7 + max(0, row - 14) * 0.18),
        "bar_h": min(4.4, max(1.8, row * 0.1)),
        "year_row": year,
        "year_size": min(11, 8 + max(0, year - 6) * 0.45),
        "title_size": 13 if count <= 4 else 10,
    }


def _header(pdf, result, copy, branding, issued, case_date, place_logo) -> float:
    logo_w = 0.0
    pack = branding or {}
    if pack.get("logo") or pack.get("firm"):
        if pack.get("logo"):
            logo_w = place_logo(pdf, pack, x=12, y=8, fallback=False)
        pdf.set_text_color(*PINE)
        pdf.set_font("hei", size=11)
        pdf.set_xy(12 + logo_w, 8)
        pdf.cell(120, 8, _fit(pdf, str(pack.get("firm") or ""), 120))
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=13)
    pdf.set_xy(12, 18)
    pdf.cell(100, 7, _fit(pdf, str(result.get("title") or ""), 100))
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=9)
    pdf.set_xy(114, 18)
    pdf.cell(84, 6, _fit(pdf, f"{copy['date']} {issued}", 84), align="R")
    if case_date:
        pdf.set_xy(114, 24)
        pdf.cell(84, 6, _fit(pdf, f"{copy['case_date']} {case_date}", 84), align="R")
        return 32
    return 26


def _family(pdf, result, copy, roles, x, y, width, layout) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["title_size"])
    pdf.set_xy(x, y)
    pdf.cell(width, 6, copy["family"])
    y += 7
    members = list(result["death"]["members"])
    adults = [item for item in members if item.get("role") != "child"]
    children = [item for item in members if item.get("role") == "child"]
    if not adults:
        adults, children = members, []
    card_h = layout["card_h"]
    adult_y = y
    adults_box = _boxes(adults, x, width, layout["card_max_w"])
    child_y = adult_y + card_h + layout["bridge"]
    children_box = _boxes(children, x, width, layout["card_max_w"]) if children else []
    pdf.set_draw_color(*PINE)
    pdf.set_line_width(0.4)
    if len(adults_box) >= 2:
        pdf.line(adults_box[0][1], adult_y + card_h / 2, adults_box[-1][1], adult_y + card_h / 2)
    if adults_box and children_box:
        hub = sum(box[1] for box in adults_box) / len(adults_box)
        pdf.line(hub, adult_y + card_h, hub, child_y)
        pdf.line(children_box[0][1], child_y, children_box[-1][1], child_y)
    for person, center, left, card_w in adults_box:
        _person_card(pdf, person, roles, left, adult_y, card_w, card_h, layout)
    for person, center, left, card_w in children_box:
        _person_card(pdf, person, roles, left, child_y, card_w, card_h, layout)
    return (child_y + card_h) if children else (adult_y + card_h)


def _boxes(people, x, width, card_max):
    if not people:
        return []
    gap = 6
    count = len(people)
    card_w = min(card_max, (width - gap * (count - 1)) / count)
    row_w = count * card_w + (count - 1) * gap
    left = x + (width - row_w) / 2
    boxes = []
    for index, person in enumerate(people):
        origin = left + index * (card_w + gap)
        boxes.append((person, origin + card_w / 2, origin, card_w))
    return boxes


def _person_card(pdf, person, roles, x, y, w, h, layout) -> None:
    pdf.set_fill_color(*WHITE)
    pdf.set_draw_color(*PINE)
    pdf.set_line_width(0.4)
    pdf.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=2.4)
    radius = min(4.4, h * 0.16)
    pdf.set_fill_color(*GOLD)
    pdf.set_draw_color(*PINE)
    pdf.circle(x + radius + 3, y + h / 2, radius, style="DF")
    role = roles.get(person.get("role"), person.get("role_label") or "")
    text_x = x + radius * 2 + 6
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["name_size"])
    pdf.set_xy(text_x, y + h * 0.18)
    pdf.cell(w - (text_x - x) - 2, layout["name_size"] * 0.45, _fit(pdf, str(person.get("label") or ""), w - (text_x - x) - 2))
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=layout["role_size"])
    pdf.set_xy(text_x, y + h * 0.55)
    pdf.cell(w - (text_x - x) - 2, layout["role_size"] * 0.5, _fit(pdf, role, w - (text_x - x) - 2))


def _note(pdf, result, copy, x, y, width, layout) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=max(8, layout["title_size"] - 3))
    pdf.set_xy(x, y)
    exclusive = str(result["death"].get("exclusive") or "")
    pdf.multi_cell(width, 4, f"{exclusive}{copy['also']}", align="L")
    return pdf.get_y()


def _gaps(pdf, result, copy, lang, x, y, width, layout) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["title_size"])
    pdf.set_xy(x, y)
    pdf.cell(width, 6, copy["gaps"])
    y += 7
    deaths = {item["member_id"]: item for item in result["death"]["members"]}
    criticals = {item["member_id"]: item for item in result["critical"]["members"]}
    order = [item["member_id"] for item in result["death"]["members"]]
    for extra in criticals:
        if extra not in deaths:
            order.append(extra)
    col_gap = 5
    col_w = (width - col_gap) / 2
    row_h = layout["gap_row"]
    for member_id in order:
        death = deaths.get(member_id) or criticals[member_id]
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=layout["bar_size"])
        pdf.set_xy(x, y)
        pdf.cell(width, 5, _fit(pdf, str(death.get("label") or ""), width))
        _scenario_block(pdf, death, copy["death"], copy, lang, x, y + 5, col_w, layout)
        other = criticals.get(member_id)
        if other:
            _scenario_block(pdf, other, copy["critical"], copy, lang, x + col_w + col_gap, y + 5, col_w, layout)
        y += row_h
    return y


def _scenario_block(pdf, item, kind, copy, lang, x, y, width, layout) -> None:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["bar_size"])
    pdf.set_xy(x, y)
    badge = _coverage_badge(item)
    if lang == "en":
        badge = {
            "已覆盖": "Covered",
            "部分覆盖": "Partial",
            "有缺口": "Gap",
            "不适用": "N/A",
            "待核对": "Check",
        }.get(badge, badge)
    pdf.cell(width * 0.34, 4.2, kind)
    _badge(pdf, x + width * 0.36, y + 0.4, badge)
    if not item.get("gap_exact_yuan") or not item.get("need_exact_yuan") or item.get("offset_exact_yuan") is None:
        phrase = copy["na"] if item.get("status") == "not_applicable" else copy["blocked"]
        pdf.set_text_color(*CLAY)
        pdf.set_xy(x, y + 5)
        pdf.cell(width, 5, _fit(pdf, phrase, width))
        return
    need = Decimal(item["need_exact_yuan"])
    have = Decimal(item["offset_exact_yuan"])
    gap = Decimal(item["gap_exact_yuan"])
    scale = max(need, have, gap, Decimal("1"))
    rows = (
        (copy["need"], _money(item["need_exact_yuan"], None, lang, use_talk=False), need, PINE),
        (copy["have"], _money(item["offset_exact_yuan"], None, lang, use_talk=False), have, GOLD),
        (copy["gap"], _money(item["gap_exact_yuan"], item.get("gap_talk_yuan"), lang, use_talk=True), gap, CLAY),
    )
    cursor = y + 4.4
    step = max(3.4, (layout["gap_row"] - 10) / 3)
    for label, text, amount, color in rows:
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=layout["bar_size"])
        shown = _fit(pdf, f"{label} {text}", width * 0.48)
        label_w = min(width * 0.48, pdf.get_string_width(shown) + 1.4)
        pdf.set_xy(x, cursor)
        pdf.cell(label_w, step, shown)
        track_x = x + label_w + 1.2
        track_w = max(8, width - label_w - 1.2)
        bar_h = layout["bar_h"]
        pdf.set_fill_color(*TRACK)
        pdf.rect(track_x, cursor + max(0.4, (step - bar_h) / 2), track_w, bar_h, style="F")
        if amount > 0:
            pdf.set_fill_color(*color)
            pdf.rect(track_x, cursor + max(0.4, (step - bar_h) / 2), max(0.8, float(amount / scale) * track_w), bar_h, style="F")
        cursor += step


def _years(pdf, result, copy, lang, x, y, width, layout) -> float:
    blocks = result.get("compare") or []
    if not blocks:
        return y
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["title_size"])
    pdf.set_xy(x, y)
    pdf.cell(width, 6, copy["years"])
    y += 7
    name_w = 32
    col_w = (width - name_w) / len(blocks)
    row_h = layout["year_row"]
    pdf.set_fill_color(*PINE)
    pdf.set_text_color(*WHITE)
    pdf.set_font("hei", size=layout["year_size"])
    pdf.rect(x, y, width, row_h, style="F")
    pdf.set_xy(x + 1.5, y + 1)
    pdf.cell(name_w, row_h - 2, "")
    for index, block in enumerate(blocks):
        label = f"{block['living_years']} 年" if lang != "en" else f"{block['living_years']} yr"
        pdf.set_xy(x + name_w + index * col_w, y + 1)
        pdf.cell(col_w, row_h - 2, label)
    y += row_h
    labels = blocks[0]["rows"]
    for row_index, row in enumerate(labels):
        if row_index % 2 == 0:
            pdf.set_fill_color(*WHITE)
            pdf.rect(x, y, width, row_h, style="F")
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=layout["year_size"])
        pdf.set_xy(x + 1.5, y + 1)
        pdf.cell(name_w - 2, row_h - 2, _fit(pdf, str(row["label"]), name_w - 3))
        for index, block in enumerate(blocks):
            cell = _compare_cell(block["rows"][row_index], lang)
            pdf.set_xy(x + name_w + index * col_w, y + 1)
            pdf.cell(col_w, row_h - 2, _fit(pdf, cell, col_w - 1))
        y += row_h
    return y


def _checks(pdf, result, copy, x, y, width, layout) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=layout["title_size"])
    pdf.set_xy(x, y)
    pdf.cell(width, 6, copy["check"])
    y += 6.5
    pdf.set_text_color(*INK)
    pdf.set_font("hei", size=max(8, layout["year_size"] - 1))
    for key in ("medical", "accident"):
        block = result[key]
        pdf.set_xy(x, y)
        pdf.multi_cell(width, 3.6, f"{copy[key]}：{_check_phrase(block, copy)}。{copy['no_amount']}。", align="L")
        y = pdf.get_y()
    return y


def _check_phrase(block, copy) -> str:
    bits = []
    for person in block["members"]:
        statuses = [item["status"] for item in person["items"]]
        if any(status == "unknown" for status in statuses):
            bits.append(f"{person['label']}{copy['unknown']}")
        elif any(status == "stated_pending" for status in statuses):
            bits.append(f"{person['label']}{copy['oral']}")
        else:
            bits.append(f"{person['label']}{copy['checked']}")
    return "、".join(bits)


def _disclaimer(pdf, result, copy, fictional: bool) -> None:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=8)
    pdf.set_xy(12, pdf.h - 28)
    pdf.multi_cell(pdf.w - 24, 3.8, copy["disclaimer"], align="L")
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=7)
    pdf.set_x(12)
    short = str(result.get("input_hash") or "")[:8]
    pdf.multi_cell(
        pdf.w - 24,
        3.6,
        f"{copy['rule']} {result.get('rule_version')} · {copy['assumption']} {result.get('assumption_version')} · {copy['hash']} {short}",
        align="L",
    )
    if fictional:
        pdf.set_x(12)
        mark = "仅使用虚构案例进行验证" if copy is _COPY["zh"] else "Fictional cases only."
        pdf.multi_cell(pdf.w - 24, 3.6, mark, align="L")


def _coverage_badge(item: dict) -> str:
    if item.get("status") == "not_applicable":
        return "不适用"
    if not item.get("gap_exact_yuan"):
        return "待核对"
    gap = Decimal(str(item["gap_exact_yuan"]))
    offset = Decimal(str(item.get("offset_exact_yuan") or "0"))
    if gap == 0:
        return "已覆盖"
    if offset > 0:
        return "部分覆盖"
    return "有缺口"


def _badge(pdf, x: float, y: float, label: str) -> None:
    colors = {
        "已覆盖": (31, 107, 69),
        "部分覆盖": (201, 164, 92),
        "有缺口": (140, 70, 51),
        "不适用": (107, 117, 112),
        "待核对": (141, 106, 50),
    }
    fill = colors.get(label, MUTED)
    size = 3.2
    pdf.set_fill_color(*fill)
    pdf.set_draw_color(*PINE)
    pdf.set_line_width(0.15)
    pdf.polygon([
        (x + size / 2, y),
        (x + size, y + size * 0.28),
        (x + size, y + size * 0.58),
        (x + size / 2, y + size),
        (x, y + size * 0.58),
        (x, y + size * 0.28),
    ], style="DF")
    pdf.set_text_color(*fill)
    pdf.set_font("hei", size=7)
    pdf.set_xy(x + size + 1, y)
    pdf.cell(18, 3.4, label, align="L")


def _compare_cell(row, lang: str) -> str:
    if row.get("gap_talk_yuan"):
        talk = str(row["gap_talk_yuan"])
        if lang != "en" and talk.endswith("元"):
            return talk[:-1]
        return talk
    if row.get("status") == "not_applicable":
        return "不适用" if lang != "en" else "Not applicable"
    if row.get("status") == "blocked":
        return "待核实，不当作 0" if lang != "en" else "To verify, not 0"
    return str(row.get("display") or "")


def _money(exact: str, talk_value: str | None, lang: str, *, use_talk: bool) -> str:
    if lang == "en":
        return f"{Decimal(exact):,.2f}"
    if use_talk and isinstance(talk_value, str) and talk_value.endswith("万元"):
        return talk_value[:-1]
    wan = (Decimal(exact) / Decimal("10000")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{wan}万"


def _fit(pdf, text: str, width: float) -> str:
    if width <= 0:
        return ""
    if pdf.get_string_width(text) <= width:
        return text
    mark = "…"
    while text and pdf.get_string_width(text + mark) > width:
        text = text[:-1]
    return text + mark
