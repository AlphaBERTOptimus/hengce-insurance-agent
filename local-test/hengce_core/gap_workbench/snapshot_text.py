"""把输入快照写成给人读的条目。不参与测算。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

_STATUS = {
    "zh": {
        "confirmed": "已确认",
        "confirmed_absent": "确认没有",
        "unknown": "未知（不当 0）",
        "stated_pending": "口述待确认",
    },
    "en": {
        "confirmed": "Confirmed",
        "confirmed_absent": "Confirmed none",
        "unknown": "Unknown (not treated as 0)",
        "stated_pending": "Verbal, to verify",
    },
}
_ROLE = {
    "zh": {"self": "本人", "spouse": "配偶", "child": "子女", "other": "其他同住成年人"},
    "en": {"self": "Self", "spouse": "Spouse", "child": "Child", "other": "Other adult"},
}
_YES = {
    "zh": {"yes": "是", "no": "否", "unknown": "未知（不当 0）"},
    "en": {"yes": "Yes", "no": "No", "unknown": "Unknown (not treated as 0)"},
}
_MEDICAL = (
    ("inpatient", "住院医疗责任", "Inpatient medical cover"),
    ("outside_social", "社保外费用", "Costs outside social insurance"),
    ("deductible_checked", "免赔额是否已核对", "Deductible checked"),
    ("term_12m", "保障期限是否覆盖未来 12 个月", "Cover runs for the next 12 months"),
)
_ACCIDENT = (
    ("death", "意外身故责任", "Accidental death"),
    ("disability", "意外伤残责任", "Accidental disability"),
    ("medical", "意外医疗责任", "Accident medical cover"),
    ("term_covers", "保障期限是否覆盖要核对的期间", "Term covers the period being checked"),
)


def snapshot_lines(snapshot: dict[str, Any], lang: str = "zh") -> list[str]:
    en = lang == "en"
    lines = [
        "Input record" if en else "输入快照",
        f"{'Rules' if en else '规则版本'} {snapshot.get('rule_version')}",
        f"{'Assumptions version' if en else '假设版本'} {snapshot.get('assumption_version')}",
    ]
    lines.append("Assumptions" if en else "假设参数")
    assumptions = snapshot.get("assumptions") or {}
    lines.extend(
        [
            _pair(en, "Years of household spending", "生活支出保障年数", _years(assumptions.get("living_years"), en)),
            _pair(en, "Consumption share", "消费比例", _ratio(assumptions.get("consumption_ratio"))),
            _pair(en, "Years of income replaced after critical illness", "重疾收入补偿年数", _years(assumptions.get("ci_income_years"), en)),
            _pair(en, "Critical-illness treatment reserve", "重疾治疗储备", _yuan(assumptions.get("ci_treatment_reserve_yuan"), en)),
            _pair(en, "Age until education is funded", "教育截止年龄", _age(assumptions.get("education_end_age"), en)),
            _pair(en, "One-off expense at death", "丧葬费用", _yuan(assumptions.get("final_expense_yuan"), en)),
        ]
    )
    household = snapshot.get("household") or {}
    lines.append("Household" if en else "家庭")
    lines.extend(
        [
            _pair(en, "Liquid assets", "流动资产", _money_field(household.get("liquid_assets"), en)),
            _pair(en, "Assets already earmarked", "已指定用途资产", _money_field(household.get("liquid_earmarked"), en)),
            _pair(en, "Annual living expense", "年生活支出", _money_field(household.get("living_expense"), en)),
            _pair(en, "Living expense already includes education", "年生活支出是否含教育", _yes(household.get("living_includes_education"), en)),
            _pair(en, "Living expense already includes the mortgage payment", "年生活支出是否含房贷", _yes(household.get("living_includes_mortgage_payment"), en)),
            _pair(en, "Mortgage balance", "房贷余额", _money_field(household.get("mortgage_balance"), en)),
            _pair(en, "Monthly mortgage payment", "月供", _money_field(household.get("mortgage_payment_monthly"), en)),
            _pair(en, "Other debt", "其他负债", _money_field(household.get("other_debt"), en)),
        ]
    )
    for member in snapshot.get("members") or []:
        lines.append(str(member.get("label") or ("Member" if en else "成员")))
        lines.extend(_member_lines(member, en))
    lines.append("Priorities" if en else "优先事项")
    priorities = snapshot.get("priorities") or []
    if not priorities:
        lines.append("None recorded." if en else "没有记录。")
    for index, item in enumerate(priorities, start=1):
        lines.extend(_priority_lines(index, item, en))
    return lines


def _member_lines(member: dict[str, Any], en: bool) -> list[str]:
    role = _ROLE["en" if en else "zh"].get(str(member.get("role")), str(member.get("role") or ""))
    lines = [
        _pair(en, "Name", "称呼", str(member.get("label") or "")),
        _pair(en, "Role", "角色", role),
        _pair(en, "Age", "年龄", _age(member.get("age"), en)),
        _pair(en, "Annual income", "年收入", _money_field(member.get("annual_income"), en)),
        _pair(en, "Life cover and term", "寿险保额与保障至年龄", _cover(member.get("life"), en)),
        _pair(en, "Critical-illness cover and term", "重疾保额与保障至年龄", _cover(member.get("critical"), en)),
        _pair(en, "Annual education expense", "年教育支出", _money_field(member.get("education_annual"), en)),
    ]
    lines.extend(_checks(en, "Medical", "医疗", member.get("medical") or {}, _MEDICAL))
    lines.extend(_checks(en, "Accident", "意外", member.get("accident") or {}, _ACCIDENT))
    return lines


def _priority_lines(index: int, item: dict[str, Any], en: bool) -> list[str]:
    note = item.get("client_note") or ("Not recorded." if en else "未记录")
    lines = [
        _pair(en, f"{index}. Title", f"{index}. 标题", str(item.get("title") or "")),
        _pair(en, "Importance", "重要性", str(item.get("importance") or "")),
        _pair(en, "Urgency", "紧迫度", str(item.get("urgency") or "")),
        _pair(en, "Status", "状态", str(item.get("status") or "")),
        _pair(en, "Client note", "客户说明", str(note)),
    ]
    for visit in item.get("visit_log") or []:
        if en:
            lines.append(f"Review: {visit.get('date', '')}. {visit.get('conclusion', '')} {visit.get('change', '')}".strip())
        else:
            lines.append(f"复盘：{visit.get('date', '')}，{visit.get('conclusion', '')}。{visit.get('change', '')}")
    return lines


def _checks(en: bool, en_name: str, zh_name: str, raw: dict[str, Any], items: tuple) -> list[str]:
    lines = []
    for key, zh, en_label in items:
        lines.append(_pair(en, f"{en_name} · {en_label}", f"{zh_name} · {zh}", _status(raw.get(key), en)))
    return lines


def _pair(en: bool, en_label: str, zh_label: str, value: str) -> str:
    return f"{en_label}: {value}" if en else f"{zh_label}：{value}"


def _money_field(field: Any, en: bool) -> str:
    if not isinstance(field, dict):
        return _status(field, en)
    status = _status(field.get("status"), en)
    yuan = field.get("yuan")
    if not yuan:
        return status
    return f"{_yuan(yuan, en)}（{status}）" if not en else f"{_yuan(yuan, en)} ({status})"


def _cover(field: Any, en: bool) -> str:
    if not isinstance(field, dict):
        return _status(field, en)
    amount = _money_field(field, en)
    if field.get("status") in ("unknown", "confirmed_absent") or "term" not in field:
        return amount
    term = field.get("term") or {}
    if term.get("lifelong"):
        term_text = "No end age" if en else "不设止期"
    elif term.get("end_age") is not None:
        term_text = f"to age {term['end_age']}" if en else f"保障至 {term['end_age']} 岁"
    else:
        term_text = _status(term.get("status"), en)
    joiner = ", " if en else "，"
    return f"{amount}{joiner}{term_text}"


def _status(value: Any, en: bool) -> str:
    table = _STATUS["en" if en else "zh"]
    return table.get(str(value), str(value or ""))


def _yes(value: Any, en: bool) -> str:
    table = _YES["en" if en else "zh"]
    return table.get(str(value), _status(value, en))


def _yuan(value: Any, en: bool) -> str:
    if value in (None, ""):
        return ""
    amount = Decimal(str(value))
    if amount == 0:
        return "0 CNY" if en else "0 元"
    wan = amount / Decimal("10000")
    if wan == wan.to_integral_value() and abs(amount) >= Decimal("10000"):
        return f"{amount:,.0f} CNY" if en else f"{int(wan)} 万元"
    if amount == amount.to_integral_value():
        return f"{amount:,.0f} CNY" if en else f"{amount:,.0f} 元"
    return f"{amount:,.2f} CNY" if en else f"{amount:,.2f} 元"


def _years(value: Any, en: bool) -> str:
    if value in (None, ""):
        return ""
    return f"{value} years" if en else f"{value} 年"


def _age(value: Any, en: bool) -> str:
    if value in (None, ""):
        return ""
    return f"{value}" if en else f"{value} 岁"


def _ratio(value: Any) -> str:
    if value in (None, ""):
        return ""
    number = Decimal(str(value))
    return f"{number:.2f}"
