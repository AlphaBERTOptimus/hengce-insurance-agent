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
        "disclaimer": "需求分析辅助，不构成投保建议，不推荐具体产品。结论须经纪人审核。",
        "rule": "规则版本",
        "assumption": "假设版本",
        "hash": "输入哈希",
        "also": "身故与重疾也不能相加。",
    },
    "en": {
        "date": "Issued",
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
    place_logo: Callable[..., float],
) -> None:
    copy = _COPY["en"] if lang == "en" else _COPY["zh"]
    roles = _ROLE["en"] if lang == "en" else _ROLE["zh"]
    pdf.set_fill_color(*PAPER)
    pdf.rect(0, 0, pdf.w, pdf.h, style="F")
    y = _header(pdf, result, copy, branding, issued, place_logo)
    y = _family(pdf, result, copy, roles, 12, y + 2, pdf.w - 24)
    y = _note(pdf, result, copy, 12, y + 2, pdf.w - 24)
    y = _gaps(pdf, result, copy, lang, 12, y + 1, pdf.w - 24)
    y = _years(pdf, result, copy, lang, 12, y + 2, pdf.w - 24)
    _checks(pdf, result, copy, 12, y + 2, pdf.w - 24)
    _disclaimer(pdf, result, copy, fictional)


def _header(pdf, result, copy, branding, issued, place_logo) -> float:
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
    pdf.cell(118, 7, _fit(pdf, str(result.get("title") or ""), 118))
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=8)
    pdf.set_xy(130, 18)
    pdf.cell(68, 7, _fit(pdf, f"{copy['date']} {issued}", 68), align="R")
    return 27


def _family(pdf, result, copy, roles, x, y, width) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=10)
    pdf.set_xy(x, y)
    pdf.cell(width, 5, copy["family"])
    y += 6
    members = list(result["death"]["members"])
    adults = [item for item in members if item.get("role") != "child"]
    children = [item for item in members if item.get("role") == "child"]
    if not adults:
        adults, children = members, []
    card_h = 16
    adult_y = y
    adults_box = _boxes(adults, x, width)
    child_y = adult_y + card_h + 6
    children_box = _boxes(children, x, width) if children else []
    pdf.set_draw_color(*PINE)
    pdf.set_line_width(0.4)
    if len(adults_box) >= 2:
        pdf.line(adults_box[0][1], adult_y + card_h / 2, adults_box[-1][1], adult_y + card_h / 2)
    if adults_box and children_box:
        hub = sum(box[1] for box in adults_box) / len(adults_box)
        pdf.line(hub, adult_y + card_h, hub, child_y)
        pdf.line(children_box[0][1], child_y, children_box[-1][1], child_y)
    for person, center, left, card_w in adults_box:
        _person_card(pdf, person, roles, left, adult_y, card_w, card_h)
    for person, center, left, card_w in children_box:
        _person_card(pdf, person, roles, left, child_y, card_w, card_h)
    return (child_y + card_h) if children else (adult_y + card_h)


def _boxes(people, x, width):
    if not people:
        return []
    gap = 4
    count = len(people)
    card_w = min(52, (width - gap * (count - 1)) / count)
    row_w = count * card_w + (count - 1) * gap
    left = x + (width - row_w) / 2
    boxes = []
    for index, person in enumerate(people):
        origin = left + index * (card_w + gap)
        boxes.append((person, origin + card_w / 2, origin, card_w))
    return boxes


def _person_card(pdf, person, roles, x, y, w, h) -> None:
    pdf.set_fill_color(*WHITE)
    pdf.set_draw_color(*PINE)
    pdf.set_line_width(0.35)
    pdf.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=2)
    pdf.set_fill_color(*GOLD)
    pdf.set_draw_color(*PINE)
    pdf.circle(x + 6, y + h / 2, 2.3, style="DF")
    role = roles.get(person.get("role"), person.get("role_label") or "")
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=8)
    pdf.set_xy(x + 10, y + 2.2)
    pdf.cell(w - 12, 4.5, _fit(pdf, str(person.get("label") or ""), w - 12))
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=7)
    pdf.set_xy(x + 10, y + 8)
    pdf.cell(w - 12, 4, _fit(pdf, role, w - 12))


def _note(pdf, result, copy, x, y, width) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=8)
    pdf.set_xy(x, y)
    exclusive = str(result["death"].get("exclusive") or "")
    pdf.multi_cell(width, 4, f"{exclusive}{copy['also']}")
    return pdf.get_y()


def _gaps(pdf, result, copy, lang, x, y, width) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=10)
    pdf.set_xy(x, y)
    pdf.cell(width, 5, copy["gaps"])
    y += 6
    deaths = {item["member_id"]: item for item in result["death"]["members"]}
    criticals = {item["member_id"]: item for item in result["critical"]["members"]}
    order = [item["member_id"] for item in result["death"]["members"]]
    for extra in criticals:
        if extra not in deaths:
            order.append(extra)
    col_gap = 4
    col_w = (width - col_gap) / 2
    row_h = 15 if len(order) > 5 else 18
    for member_id in order:
        death = deaths.get(member_id) or criticals[member_id]
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=8)
        pdf.set_xy(x, y)
        pdf.cell(width, 4, _fit(pdf, str(death.get("label") or ""), width))
        _scenario_block(pdf, death, copy["death"], copy, lang, x, y + 4, col_w)
        other = criticals.get(member_id)
        if other:
            _scenario_block(pdf, other, copy["critical"], copy, lang, x + col_w + col_gap, y + 4, col_w)
        y += row_h
    return y


def _scenario_block(pdf, item, kind, copy, lang, x, y, width) -> None:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=7)
    pdf.set_xy(x, y)
    pdf.cell(width, 3.4, kind)
    if not item.get("gap_exact_yuan") or not item.get("need_exact_yuan") or item.get("offset_exact_yuan") is None:
        phrase = copy["na"] if item.get("status") == "not_applicable" else copy["blocked"]
        pdf.set_text_color(*CLAY)
        pdf.set_xy(x, y + 3.6)
        pdf.cell(width, 4, _fit(pdf, phrase, width))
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
    cursor = y + 3.4
    for label, text, amount, color in rows:
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=6.5)
        shown = _fit(pdf, f"{label} {text}", width * 0.62)
        label_w = min(width * 0.62, pdf.get_string_width(shown) + 1.2)
        pdf.set_xy(x, cursor)
        pdf.cell(label_w, 3, shown)
        track_x = x + label_w + 1
        track_w = max(8, width - label_w - 1)
        pdf.set_fill_color(*TRACK)
        pdf.rect(track_x, cursor + 0.7, track_w, 1.6, style="F")
        if amount > 0:
            pdf.set_fill_color(*color)
            pdf.rect(track_x, cursor + 0.7, max(0.6, float(amount / scale) * track_w), 1.6, style="F")
        cursor += 3.05


def _years(pdf, result, copy, lang, x, y, width) -> float:
    blocks = result.get("compare") or []
    if not blocks:
        return y
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=10)
    pdf.set_xy(x, y)
    pdf.cell(width, 5, copy["years"])
    y += 6
    name_w = 28
    col_w = (width - name_w) / len(blocks)
    pdf.set_fill_color(*PINE)
    pdf.set_text_color(*WHITE)
    pdf.set_font("hei", size=7)
    pdf.rect(x, y, width, 5, style="F")
    pdf.set_xy(x + 1, y + 0.6)
    pdf.cell(name_w, 4, "")
    for index, block in enumerate(blocks):
        label = f"{block['living_years']} 年" if lang != "en" else f"{block['living_years']} yr"
        pdf.set_xy(x + name_w + index * col_w, y + 0.6)
        pdf.cell(col_w, 4, label)
    y += 5
    labels = blocks[0]["rows"]
    for row_index, row in enumerate(labels):
        if row_index % 2 == 0:
            pdf.set_fill_color(*WHITE)
            pdf.rect(x, y, width, 5, style="F")
        pdf.set_text_color(*INK)
        pdf.set_font("hei", size=7)
        pdf.set_xy(x + 1, y + 0.6)
        pdf.cell(name_w - 1, 4, _fit(pdf, str(row["label"]), name_w - 2))
        for index, block in enumerate(blocks):
            cell = _compare_cell(block["rows"][row_index], lang)
            pdf.set_xy(x + name_w + index * col_w, y + 0.6)
            pdf.cell(col_w, 4, _fit(pdf, cell, col_w - 1))
        y += 5
    return y


def _checks(pdf, result, copy, x, y, width) -> float:
    pdf.set_text_color(*PINE)
    pdf.set_font("hei", size=10)
    pdf.set_xy(x, y)
    pdf.cell(width, 5, copy["check"])
    y += 5.5
    pdf.set_text_color(*INK)
    pdf.set_font("hei", size=7)
    for key in ("medical", "accident"):
        block = result[key]
        pdf.set_xy(x, y)
        pdf.multi_cell(width, 3.6, f"{copy[key]}：{_check_phrase(block, copy)}。{copy['no_amount']}。")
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
    pdf.multi_cell(pdf.w - 24, 3.8, copy["disclaimer"])
    pdf.set_text_color(*MUTED)
    pdf.set_font("hei", size=7)
    pdf.set_x(12)
    short = str(result.get("input_hash") or "")[:8]
    pdf.multi_cell(
        pdf.w - 24,
        3.6,
        f"{copy['rule']} {result.get('rule_version')} · {copy['assumption']} {result.get('assumption_version')} · {copy['hash']} {short}",
    )
    if fictional:
        pdf.set_x(12)
        mark = "仅使用虚构案例进行验证" if copy is _COPY["zh"] else "Fictional cases only."
        pdf.multi_cell(pdf.w - 24, 3.6, mark)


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
