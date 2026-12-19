"""家庭责任与重疾的确定性测算。医疗和意外只出核对清单。"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

from .model import (
    ACCIDENT_ITEMS,
    ASSUMPTION_VERSION,
    MEDICAL_ITEMS,
    ROLE_LABELS,
    RULE_NOTES,
    RULE_VERSION,
    SCENARIO_LABELS,
    STATUS_LABELS,
    fen,
    load_case,
    talk_str,
    yuan_str,
)
from .report import build_report, report_lines
from .snapshot_text import snapshot_lines


class Bag:
    def __init__(self) -> None:
        self.pending: list[dict[str, str]] = []
        self.blocked = False
        self.provisional = False
        self.notes: list[str] = []

    def unknown(self, field: str, message: str) -> None:
        self.pending.append({"field": field, "message": message})
        self.blocked = True

    def oral(self, field: str, message: str) -> None:
        self.pending.append({"field": field, "message": message})
        self.provisional = True

    def soft(self, field: str, message: str) -> None:
        self.pending.append({"field": field, "message": message})

    def note(self, message: str) -> None:
        self.notes.append(message)

    def absorb(self, other: "Bag") -> None:
        self.pending.extend(other.pending)
        self.notes.extend(other.notes)
        self.blocked = self.blocked or other.blocked
        self.provisional = self.provisional or other.provisional


def calculate(case: dict, lang: str = "zh") -> dict[str, Any]:
    norm = load_case(case)
    evaluated = evaluate(norm)
    compare = []
    for years in (3, 5):
        horizon = copy.deepcopy(norm)
        horizon["assumptions"]["living_years"] = years
        horizon["canonical"] = copy.deepcopy(norm["canonical"])
        horizon["canonical"]["assumptions"]["living_years"] = years
        compare.append(_compare_view(evaluate(horizon), years))
    result = _pack(norm, evaluated, compare)
    result["report"] = build_report(
        norm, evaluated, compare, _sensitivity(norm, evaluated, compare), _crosscheck(norm, evaluated)
    )
    _attach_document(result)
    if lang == "en":
        from .locale import apply_language

        apply_language(result, "en")
    return result


def evaluate(norm: dict[str, Any]) -> dict[str, Any]:
    death = [_death_member(norm, member) for member in norm["members"]]
    critical = [_critical_member(norm, member) for member in norm["members"]]
    medical, accident, checklist_pending = _checklists(norm)
    return {
        "death": death,
        "critical": critical,
        "medical": medical,
        "accident": accident,
        "checklist_pending": checklist_pending,
    }


def _is_child(member: dict[str, Any]) -> bool:
    if member["role"] == "child":
        return True
    age = member.get("age")
    return isinstance(age, int) and age < 18


def _money_value(bag: Bag, field: dict[str, Any], path: str, label: str) -> Decimal | None:
    status = field["status"]
    if status == "unknown":
        bag.unknown(path, f"{label}是未知，不能当作 0。")
        return None
    if status == "stated_pending":
        bag.oral(path, f"{label}是口述待确认，本次先按所填数字计算，不能导出 PDF。")
        return field["yuan"]
    if status == "confirmed_absent":
        bag.note(f"{label}已确认没有，按 0 计入。")
        return Decimal("0")
    return field["yuan"]


def _household_ready(norm: dict[str, Any]) -> Bag:
    """先把家庭层未知记进同一个袋子。具体金额在身故函数里再取，避免挡住时仍汇总。"""
    bag = Bag()
    household = norm["household"]
    if household["living_includes_education"] == "unknown":
        bag.unknown("household.living_includes_education", "还不知道日常支出是否已包含教育，不能计算，以免教育支出重复或漏计。")
    if household["living_includes_mortgage_payment"] == "unknown":
        bag.unknown(
            "household.living_includes_mortgage_payment",
            "还不知道日常支出是否已包含房贷月供，不能计算，以免和房贷本金重复或漏掉。",
        )
    return bag


def _death_inputs(norm: dict[str, Any]) -> tuple[Bag, dict[str, Any] | None]:
    bag = _household_ready(norm)
    household = norm["household"]
    living = _money_value(bag, household["living_expense"], "household.living_expense", "家庭年日常支出")
    balance = _money_value(bag, household["mortgage_balance"], "household.mortgage_balance", "房贷本金")
    other = _money_value(bag, household["other_debt"], "household.other_debt", "其他负债本金")
    liquid = _money_value(bag, household["liquid_assets"], "household.liquid_assets", "可变现资产")
    marked = _money_value(bag, household["liquid_earmarked"], "household.liquid_earmarked", "已指定用于教育的资产")
    includes_pay = household["living_includes_mortgage_payment"]
    payment = household["mortgage_payment_monthly"]
    payment_yuan: Decimal | None = None
    if payment["status"] == "unknown":
        if includes_pay == "yes":
            bag.unknown("household.mortgage_payment_monthly", "已说明日常支出包含房贷月供，但月供未知，不能当作 0 后再扣减。")
        elif includes_pay == "no":
            bag.soft(
                "household.mortgage_payment_monthly",
                "房贷月供是未知。本次已有本金口径，且日常支出未包含月供，所以不使用月供，也没有把它当成 0。",
            )
    elif payment["status"] == "confirmed_absent":
        payment_yuan = Decimal("0")
        if includes_pay == "yes":
            bag.unknown("household.mortgage_payment_monthly", "已说明日常支出包含房贷月供，但月供确认没有，请核对。")
        else:
            bag.note("房贷月供已确认没有，不计入。")
    else:
        payment_yuan = payment["yuan"]
        if payment["status"] == "stated_pending":
            bag.oral("household.mortgage_payment_monthly", "房贷月供是口述待确认。")
        if includes_pay == "no":
            bag.note("已填写房贷月供，但不计入缺口：房贷只计本金，避免和本金重复。")
    living_adj = living
    if includes_pay == "yes" and living is not None and payment_yuan is not None and not bag.blocked:
        annual_pay = fen(payment_yuan * Decimal(12))
        if living < annual_pay:
            bag.unknown("household.living_expense", "日常支出低于已单列的房贷年供，请核对是否把月供和本金重复填写。")
            living_adj = None
        else:
            living_adj = fen(living - annual_pay)
            bag.note(f"日常支出已包含房贷月供，先扣减年供 {yuan_str(annual_pay)} 元，再计入房贷本金。")
    education, edu_lines = _education(norm, bag)
    if bag.blocked:
        return bag, None
    assert living_adj is not None and balance is not None and other is not None and liquid is not None and marked is not None
    countable_liquid = fen(liquid - marked)
    return bag, {
        "debt": fen(balance + other),
        "balance": fen(balance),
        "other": fen(other),
        "education": education,
        "education_lines": edu_lines,
        "living_annual": living_adj,
        "liquid": countable_liquid,
        "payment_excluded": includes_pay != "yes",
    }


def _education(norm: dict[str, Any], bag: Bag) -> tuple[Decimal | None, list[dict[str, str]]]:
    flag = norm["household"]["living_includes_education"]
    if flag == "unknown":
        return None, []
    if flag == "yes":
        bag.note("教育支出已包含在日常支出中，不再单列。")
        return Decimal("0"), []
    total = Decimal("0")
    lines = []
    end_age = norm["assumptions"]["education_end_age"]
    children = [item for item in norm["members"] if _is_child(item)]
    if not children:
        bag.note("没有子女或未成年成员，教育支出不单列。")
        return Decimal("0"), []
    blocked_before = bag.blocked
    for child in children:
        path = f"members.{child['id']}.education_annual"
        if child.get("age") is None:
            bag.unknown(path, f"{child['label']}的年龄未知，不能把教育年数当成 0。")
            continue
        years = max(0, end_age - child["age"])
        if years == 0:
            bag.note(f"{child['label']}已满演示教育年龄，教育支出不计入。")
            if child["education_annual"]["status"] == "unknown":
                bag.soft(path, f"{child['label']}的每年教育支出是未知，但已满演示教育年龄，本次不使用，也没有当成 0 加进缺口。")
            continue
        amount = _money_value(bag, child["education_annual"], path, f"{child['label']}的每年教育支出")
        if amount is None:
            continue
        part = fen(amount * Decimal(years))
        total += part
        lines.append(
            {
                "label": f"{child['label']}的教育支出",
                "exact_yuan": yuan_str(part),
                "note": f"{yuan_str(amount)} 元/年 × {years} 年，未再计入日常支出。",
            }
        )
    if bag.blocked and not blocked_before:
        return None, lines
    if bag.blocked:
        return None, lines
    return total, lines


def _cover_amount(bag: Bag, cover: dict[str, Any], path: str, label: str, age: int, horizon: int) -> Decimal | None:
    if cover["status"] == "unknown":
        bag.unknown(path, f"{label}是未知，不能当作没有，本次不计算缺口。")
        return None
    if cover["status"] == "confirmed_absent":
        bag.note(f"{label}已确认没有，抵扣为 0。")
        return Decimal("0")
    if cover["status"] == "stated_pending":
        bag.oral(path, f"{label}是口述待确认，本次先按所填数字计算，不能导出 PDF。")
    term = cover["term"]
    if term["status"] == "unknown":
        bag.unknown(path + ".term", f"{label}的保障期限未知。未知期限不能计入，也不能当作 0，本次不计算缺口。")
        return None
    if term["status"] == "stated_pending":
        bag.oral(path + ".term", f"{label}的保障期限是口述待确认。")
    if term["lifelong"]:
        bag.note(f"{label}已确认不设止期年龄，计入 {yuan_str(cover['yuan'])} 元。")
        return cover["yuan"]
    if age is None:
        bag.unknown(path, f"{label}的投保年龄未知，不能判断期限是否覆盖，也不能当成 0。")
        return None
    need_until = age + horizon
    if term["end_age"] >= need_until:
        bag.note(f"{label}止期年龄 {term['end_age']}，情景需要覆盖到 {need_until} 岁，计入 {yuan_str(cover['yuan'])} 元。")
        return cover["yuan"]
    bag.note(
        f"{label}止期年龄 {term['end_age']}，情景需要覆盖到 {need_until} 岁，在需要的期限前到期，未计入。"
    )
    return Decimal("0")


def _survivor_income(norm: dict[str, Any], member: dict[str, Any], bag: Bag) -> Decimal | None:
    total = Decimal("0")
    blocked = False
    for other in norm["members"]:
        if other["id"] == member["id"]:
            continue
        field = other["annual_income"]
        path = f"members.{other['id']}.annual_income"
        if field["status"] == "unknown":
            bag.unknown(path, f"{other['label']}的年收入是未知，不能当成 0 来抵减日常支出。")
            blocked = True
            continue
        if field["status"] == "confirmed_absent":
            bag.note(f"{other['label']}的年收入已确认没有，抵减为 0。")
            continue
        if field["status"] == "stated_pending":
            bag.oral(path, f"{other['label']}的年收入是口述待确认，本次先按所填数字抵减日常支出。")
        total += field["yuan"]
    if blocked:
        return None
    return total


def _death_member(norm: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    base = {
        "member_id": member["id"],
        "label": member["label"],
        "role": member["role"],
        "role_label": ROLE_LABELS[member["role"]],
        "age": member["age"],
    }
    if _is_child(member):
        return {
            **base,
            "status": "not_applicable",
            "display": "不适用",
            "gap_exact_yuan": None,
            "gap_talk_yuan": None,
            "formula": "子女或未满 18 岁，不计算家庭责任身故保额。负债、日常支出和教育支出不记到其名下。",
            "lines": [],
            "notes": ["本情景不适用，不是缺口为 0。"],
            "pending": [],
        }
    own = member["annual_income"]
    if own["status"] == "unknown":
        return _blocked(
            base,
            [{"field": f"members.{member['id']}.annual_income", "message": f"{member['label']}的年收入是未知，无法判断是否承担家庭收入责任，不计算身故缺口。"}],
            "年收入未知，本次不计算该成员的身故缺口。",
        )
    if own["status"] == "confirmed_absent":
        return {
            **base,
            "status": "not_applicable",
            "display": "不适用",
            "gap_exact_yuan": None,
            "gap_talk_yuan": None,
            "formula": "年收入已确认没有。本次不把家务或照护折算成身故保额。",
            "lines": [],
            "notes": ["本情景不适用，不是缺口为 0。"],
            "pending": [],
        }
    bag = Bag()
    if own["status"] == "stated_pending":
        bag.oral(f"members.{member['id']}.annual_income", f"{member['label']}的年收入是口述待确认，本次先按所填数字判断其承担家庭收入责任。")
    ready_bag, ready = _death_inputs(norm)
    bag.absorb(ready_bag)
    survivor = _survivor_income(norm, member, bag)
    horizon = norm["assumptions"]["living_years"]
    cover = _cover_amount(bag, member["life"], f"members.{member['id']}.life", f"{member['label']}的身故保障", member["age"], horizon)
    if bag.blocked or ready is None or survivor is None or cover is None:
        return _blocked(base, _unique(bag.pending), "因为存在未知项，本次不计算缺口，未知不会按 0 处理。")
    ratio = norm["assumptions"]["consumption_ratio"]
    net_annual = ready["living_annual"] * (Decimal(1) - ratio)
    gap_annual = max(Decimal("0"), net_annual - survivor)
    living_capital = fen(gap_annual * Decimal(horizon))
    if gap_annual == 0 and survivor > 0:
        bag.note("其他成员已确认的年收入已覆盖扣除本人消费后的日常支出，改变保障年数不会改变这笔日常支出准备。房贷、教育和一次性费用仍按情景计入。")
    final_expense = fen(norm["assumptions"]["final_expense_yuan"])
    need = ready["debt"] + ready["education"] + living_capital + final_expense
    offset = ready["liquid"] + fen(cover)
    gap = max(Decimal("0"), need - offset)
    lines = [
        {"label": "房贷本金", "exact_yuan": yuan_str(ready["balance"]), "note": "只计本金。"},
        {"label": "其他负债本金", "exact_yuan": yuan_str(ready["other"]), "note": "与房贷本金相加。"},
        *ready["education_lines"],
        {
            "label": "教育支出合计",
            "exact_yuan": yuan_str(ready["education"]),
            "note": "仅包含未写入日常支出的部分。",
        },
        {
            "label": "家庭日常支出准备",
            "exact_yuan": yuan_str(living_capital),
            "note": (
                f"调整后年日常支出 {yuan_str(ready['living_annual'])} 元 × (1 − {ratio:.4f}) "
                f"= {yuan_str(net_annual)} 元/年；减去其他成员年收入 {yuan_str(survivor)} 元后，"
                f"再乘 {horizon} 年。未折现。"
            ),
        },
        {"label": "身故一次性费用", "exact_yuan": yuan_str(final_expense), "note": "演示用的默认数字，可以改。"},
        {"label": "需求合计", "exact_yuan": yuan_str(need), "note": "以上需求相加，分项已按分四舍五入。"},
        {"label": "可计入的可变现资产", "exact_yuan": yuan_str(ready["liquid"]), "note": "已减去指定用于教育、不能再抵扣的部分。"},
        {"label": "可计入的身故保障", "exact_yuan": yuan_str(cover), "note": "只计入覆盖情景期限的本人身故保障。"},
        {"label": "抵扣合计", "exact_yuan": yuan_str(offset), "note": "资产与可计入保障相加。"},
    ]
    status = "provisional" if bag.provisional else "complete"
    return {
        **base,
        "status": status,
        "display": yuan_str(gap),
        "gap_exact_yuan": yuan_str(gap),
        "gap_talk_yuan": talk_str(gap),
        "need_exact_yuan": yuan_str(need),
        "offset_exact_yuan": yuan_str(offset),
        "life_cover_exact_yuan": yuan_str(cover),
        "formula": "缺口 = 房贷本金 + 其他负债 + 未单列教育支出 + 家庭日常支出准备 + 一次性费用 − 可变现资产 − 覆盖期限内的身故保障。",
        "lines": lines,
        "notes": bag.notes,
        "pending": _unique(bag.pending),
    }


def _critical_member(norm: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    base = {
        "member_id": member["id"],
        "label": member["label"],
        "role": member["role"],
        "role_label": ROLE_LABELS[member["role"]],
        "age": member["age"],
    }
    bag = Bag()
    treatment = fen(norm["assumptions"]["ci_treatment_reserve_yuan"])
    years = norm["assumptions"]["ci_income_years"]
    if _is_child(member):
        need = treatment
        formula = "子女的重疾不按收入倍数算，只预留一笔治疗费用。这个数字可以改。"
    else:
        income = member["annual_income"]
        if income["status"] == "unknown":
            return _blocked(
                base,
                [{"field": f"members.{member['id']}.annual_income", "message": f"{member['label']}的年收入是未知，不能当作 0，本次不计算重疾缺口。"}],
                "年收入未知，本次不计算重疾缺口。",
            )
        if income["status"] == "confirmed_absent":
            need = treatment
            formula = "年收入已确认没有，重疾不按收入倍数，只计演示治疗储备。"
        else:
            if income["status"] == "stated_pending":
                bag.oral(f"members.{member['id']}.annual_income", f"{member['label']}的年收入是口述待确认。")
            need = fen(treatment + income["yuan"] * Decimal(years))
            formula = "重疾需求 = 演示治疗储备 + 个人年收入 × 重疾收入补偿年数。不抵扣寿险、医疗、意外、年金或已交保费，也不自动用可变现资产抵扣。"
    cover = _cover_amount(
        bag,
        member["critical"],
        f"members.{member['id']}.critical",
        f"{member['label']}的重疾保障",
        member["age"],
        years,
    )
    if bag.blocked or cover is None:
        return _blocked(base, _unique(bag.pending), "因为存在未知项，本次不计算重疾缺口，未知不会按 0 处理。")
    gap = max(Decimal("0"), need - fen(cover))
    lines = [
        {"label": "重疾需求", "exact_yuan": yuan_str(need), "note": formula},
        {"label": "可计入的重疾保障", "exact_yuan": yuan_str(cover), "note": "只计入覆盖重疾情景期限的本人重疾保障。"},
        {"label": "重疾缺口", "exact_yuan": yuan_str(gap), "note": "需求减可计入保障，不为负。"},
    ]
    return {
        **base,
        "status": "provisional" if bag.provisional else "complete",
        "display": yuan_str(gap),
        "gap_exact_yuan": yuan_str(gap),
        "gap_talk_yuan": talk_str(gap),
        "need_exact_yuan": yuan_str(need),
        "offset_exact_yuan": yuan_str(cover),
        "formula": formula,
        "lines": lines,
        "notes": bag.notes + ["可变现资产不自动抵扣重疾。本版没有用已交保费或年金抵扣。"],
        "pending": _unique(bag.pending),
    }


def _checklists(norm: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    pending = []

    def build(key: str, items: tuple, note: str) -> dict[str, Any]:
        people = []
        for member in norm["members"]:
            rows = []
            for item_key, label in items:
                status = member[key][item_key]
                if status == "unknown":
                    pending.append({"field": f"members.{member['id']}.{key}.{item_key}", "message": f"{member['label']}的{label}是未知，不能当作已核对或确认没有。"})
                elif status == "stated_pending":
                    pending.append({"field": f"members.{member['id']}.{key}.{item_key}", "message": f"{member['label']}的{label}是口述待确认。"})
                rows.append({"key": item_key, "label": label, "status": status, "status_label": STATUS_LABELS[status]})
            people.append({"member_id": member["id"], "label": member["label"], "items": rows})
        return {"calculates_gap": False, "note": note, "members": people}

    medical = build("medical", MEDICAL_ITEMS, "本版只做责任核对，不计算医疗保额缺口，也不使用固定应备保额。")
    accident = build("accident", ACCIDENT_ITEMS, "本版只做责任核对，不计算意外保额缺口，也不按年收入倍数估算。")
    return medical, accident, pending


def _blocked(base: dict[str, Any], pending: list[dict[str, str]], formula: str) -> dict[str, Any]:
    return {
        **base,
        "status": "blocked",
        "display": "待核实",
        "gap_exact_yuan": None,
        "gap_talk_yuan": None,
        "formula": formula,
        "lines": [],
        "notes": [],
        "pending": pending,
    }


def _status_mentions(norm: dict[str, Any]) -> tuple[list[dict[str, str]], bool, bool]:
    found: list[dict[str, str]] = []
    has_unknown = False
    has_oral = False

    def add(path: str, status: str, label: str) -> None:
        nonlocal has_unknown, has_oral
        if status == "unknown":
            has_unknown = True
            found.append({"field": path, "message": f"{label}是未知。"})
        elif status == "stated_pending":
            has_oral = True
            found.append({"field": path, "message": f"{label}是口述待确认。"})

    household = norm["household"]
    add("household.living_expense", household["living_expense"]["status"], "家庭年日常支出")
    add("household.living_includes_education", household["living_includes_education"], "日常支出是否已包含教育")
    add("household.living_includes_mortgage_payment", household["living_includes_mortgage_payment"], "日常支出是否已包含房贷月供")
    add("household.mortgage_balance", household["mortgage_balance"]["status"], "房贷本金")
    add("household.mortgage_payment_monthly", household["mortgage_payment_monthly"]["status"], "房贷月供")
    add("household.other_debt", household["other_debt"]["status"], "其他负债本金")
    add("household.liquid_assets", household["liquid_assets"]["status"], "可变现资产")
    add("household.liquid_earmarked", household["liquid_earmarked"]["status"], "已指定用于教育的资产")
    for member in norm["members"]:
        prefix = f"members.{member['id']}"
        add(f"{prefix}.annual_income", member["annual_income"]["status"], f"{member['label']}的年收入")
        add(f"{prefix}.education_annual", member["education_annual"]["status"], f"{member['label']}的每年教育支出")
        for key, label in (("life", "身故保障"), ("critical", "重疾保障")):
            cover = member[key]
            add(f"{prefix}.{key}", cover["status"], f"{member['label']}的{label}")
            if cover["status"] in ("confirmed", "stated_pending"):
                add(f"{prefix}.{key}.term", cover["term"]["status"], f"{member['label']}的{label}期限")
        for key, items in (("medical", MEDICAL_ITEMS), ("accident", ACCIDENT_ITEMS)):
            for item_key, label in items:
                add(f"{prefix}.{key}.{item_key}", member[key][item_key], f"{member['label']}的{label}")
    return found, has_unknown, has_oral


def _unique_fields(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    out = []
    for item in items:
        if item["field"] in seen:
            continue
        seen.add(item["field"])
        out.append(item)
    return out


def _unique(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    out = []
    for item in items:
        key = (item["field"], item["message"])
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _compare_view(evaluated: dict[str, Any], years: int) -> dict[str, Any]:
    rows = []
    for item in evaluated["death"]:
        rows.append(
            {
                "member_id": item["member_id"],
                "label": item["label"],
                "status": item["status"],
                "display": item["display"],
                "gap_exact_yuan": item["gap_exact_yuan"],
                "gap_talk_yuan": item["gap_talk_yuan"],
                "life_cover_exact_yuan": item.get("life_cover_exact_yuan"),
            }
        )
    return {"living_years": years, "rows": rows, "note": "对照列只用于比较保障年数，不是另一份确认。"}


def _annuity_factor(years: int, rate: Decimal = Decimal("0.03")) -> Decimal:
    if years <= 0:
        return Decimal(0)
    return (Decimal(1) - (Decimal(1) + rate) ** Decimal(-years)) / rate


def _crosscheck(norm: dict[str, Any], evaluated: dict[str, Any]) -> list[dict[str, Any]]:
    """三种口径对照：双十原则、生命价值法、遗属需求法（本报告口径）。"""
    deaths = {item["member_id"]: item for item in evaluated["death"]}
    rows = []
    for member in norm["members"]:
        item = deaths.get(member["id"])
        if not item or not item.get("gap_exact_yuan") or _is_child(member):
            continue
        income_field = member["annual_income"]
        if income_field["status"] not in ("confirmed", "stated_pending"):
            continue
        income = income_field["yuan"]
        cover = Decimal(item.get("life_cover_exact_yuan") or "0")
        age = member["age"] or 60
        hlv = income * Decimal("0.70") * _annuity_factor(max(0, 60 - age))
        values = {
            "double_ten": max(Decimal(0), income * 10 - cover),
            "human_life": max(Decimal(0), hlv - cover),
            "survivor": Decimal(item["gap_exact_yuan"]),
        }
        median = sorted(values.values())[1]
        rows.append({
            "member_id": member["id"],
            "label": member["label"],
            "double_ten": talk_str(values["double_ten"]),
            "human_life": talk_str(values["human_life"]),
            "survivor": talk_str(values["survivor"]),
            "median": talk_str(median),
            "note": "双十原则按年收入 10 倍，生命价值法按 70% 收入折现到 60 岁（折现率 3%），遗属需求法按本报告的责任拆解；都已扣可计入的已有身故保障。",
        })
    return rows


def _sensitivity(norm: dict[str, Any], evaluated: dict[str, Any],
                 compare: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    if len(compare) >= 2:
        for index, row in enumerate(compare[0]["rows"]):
            other = compare[1]["rows"][index]
            if row["gap_talk_yuan"] and other["gap_talk_yuan"]:
                same = row["gap_talk_yuan"] == other["gap_talk_yuan"]
                rows.append({
                    "label": f"{row['label']} · 保障年数",
                    "detail": (
                        f"保障 {compare[0]['living_years']} 年缺口 {row['gap_talk_yuan']}，"
                        f"{compare[1]['living_years']} 年缺口 {other['gap_talk_yuan']}"
                        + ("，一样。日常支出已被其他成员收入覆盖，年数不影响这笔准备。" if same else "。年数越长，要准备的日常支出越多。")
                    ),
                })
    living = norm["household"]["living_expense"]
    if living["status"] in ("confirmed", "stated_pending"):
        variant = copy.deepcopy(norm)
        variant["household"]["living_expense"] = dict(living)
        variant["household"]["living_expense"]["yuan"] = fen(living["yuan"] * Decimal("1.2"))
        variant_eval = evaluate(variant)
        base = {item["member_id"]: item for item in evaluated["death"]}
        for item in variant_eval["death"]:
            before = base.get(item["member_id"])
            if before and before.get("gap_talk_yuan") and item.get("gap_talk_yuan"):
                rows.append({
                    "label": f"{item['label']} · 日常支出高两成",
                    "detail": (
                        f"家庭年日常支出从 {float(living['yuan']) / 10000:g}万元 涨到 {float(variant['household']['living_expense']['yuan']) / 10000:g}万元 时，"
                        f"身故缺口从 {before['gap_talk_yuan']} 变为 {item['gap_talk_yuan']}。"
                    ),
                })
    return {"rows": rows}


def _pack(norm: dict[str, Any], evaluated: dict[str, Any], compare: list[dict[str, Any]]) -> dict[str, Any]:
    pending = []
    for group in (evaluated["death"], evaluated["critical"]):
        for item in group:
            pending.extend(item["pending"])
    pending.extend(evaluated["checklist_pending"])
    status_pending, has_unknown, has_oral = _status_mentions(norm)
    pending.extend(status_pending)
    pending = _unique_fields(pending)
    blocked = any(item["status"] == "blocked" for item in evaluated["death"] + evaluated["critical"])
    if has_unknown or blocked:
        reason = "还有未知项，不能导出 PDF。" if has_unknown else "有情景算不出确定缺口，不能导出 PDF。"
        eligible = False
    elif has_oral:
        reason = "还有口述待确认项，不能导出 PDF。"
        eligible = False
    else:
        reason = "经办人核对后可以导出 PDF。"
        eligible = True
    assumptions = norm["assumptions"]
    figures = []
    for group in (evaluated["death"], evaluated["critical"]):
        for item in group:
            if item["gap_exact_yuan"]:
                figures.append(item["gap_exact_yuan"])
            if item["gap_talk_yuan"]:
                figures.append(item["gap_talk_yuan"])
            for line in item["lines"]:
                figures.append(line["exact_yuan"])
    for block in compare:
        for row in block["rows"]:
            if row["gap_exact_yuan"]:
                figures.append(row["gap_exact_yuan"])
            if row["gap_talk_yuan"]:
                figures.append(row["gap_talk_yuan"])
    return {
        "ok": True,
        "rule_version": RULE_VERSION,
        "assumption_version": ASSUMPTION_VERSION,
        "input_hash": norm["input_hash"],
        "input_snapshot": norm["canonical"],
        "title": norm["title"],
        "fictional": norm["fictional"] is True,
        "banner": "仅使用虚构案例进行验证" if norm["fictional"] is True else "需求分析辅助，不构成投保建议",
        "assumptions": {
            "living_years": {"value": assumptions["living_years"], "label": "家庭支出保障年数", "tag": "演示假设"},
            "consumption_ratio": {"value": f"{assumptions['consumption_ratio']:.4f}", "label": "身故成员消费占日常支出的比例", "tag": "演示假设"},
            "education_end_age": {"value": assumptions["education_end_age"], "label": "教育准备到的年龄", "tag": "演示假设"},
            "ci_income_years": {"value": assumptions["ci_income_years"], "label": "重疾收入补偿年数", "tag": "演示假设"},
            "ci_treatment_reserve_yuan": {"value": yuan_str(assumptions["ci_treatment_reserve_yuan"]), "label": "重疾治疗储备（元）", "tag": "演示假设"},
            "final_expense_yuan": {"value": yuan_str(assumptions["final_expense_yuan"]), "label": "身故一次性费用（元）", "tag": "演示假设"},
            "discount": {"value": "未折现", "label": "折现", "tag": "演示假设"},
        },
        "rule_notes": list(RULE_NOTES),
        "pending": pending,
        "confirmation": {"eligible": eligible, "reason": reason},
        "death": {
            "exclusive": "各成员身故情景互斥，不能相加。",
            "horizon_years": assumptions["living_years"],
            "members": evaluated["death"],
        },
        "critical": {"horizon_years": assumptions["ci_income_years"], "members": evaluated["critical"]},
        "medical": evaluated["medical"],
        "accident": evaluated["accident"],
        "compare": compare,
        "figure_strings": list(dict.fromkeys(figures)),
        "priorities": norm["priorities"],
    }


def _attach_document(result: dict[str, Any]) -> None:
    summary = [
        result["banner"],
        "本文件是需求分析的演算底稿，供经纪人审核。它不是投保建议。产品库匹配参考不构成投保建议，最终方案由持牌经纪人判断。",
        f"案例：{result['title']}",
        f"本次家庭支出保障年数：{result['death']['horizon_years']}（演示假设）",
    ]
    summary.append("这次先聊哪几件事：")
    if result.get("priorities"):
        for index, item in enumerate(result["priorities"], start=1):
            links = "、".join(SCENARIO_LABELS[key] for key in item["linked_scenarios"]) or "未关联测算"
            summary.append(
                f"{index}. {item['title']}｜重要性{item['importance']}｜{item['urgency']}｜{item['status']}｜关联：{links}"
            )
            summary.append(f"客户说明（经办人记录）：{item['client_note'] or '未记录'}")
    else:
        summary.append("本次没有记录优先事项。")
    summary.append("身故情景（互斥，不能相加）：")
    for item in result["death"]["members"]:
        summary.append(_scenario_line("身故", item))
    summary.append("重疾情景：")
    for item in result["critical"]["members"]:
        summary.append(_scenario_line("重疾", item))
    analysis = report_lines(result["report"]) + list(result["rule_notes"])
    analysis.append("待核实：")
    if result["pending"]:
        analysis.extend(item["message"] for item in result["pending"])
    else:
        analysis.append("没有待核实项。")
    analysis.append(result["medical"]["note"])
    for person in result["medical"]["members"]:
        joined = "、".join(f"{row['label']}{row['status_label']}" for row in person["items"])
        analysis.append(f"{person['label']}医疗核对：{joined}")
    analysis.append(result["accident"]["note"])
    for person in result["accident"]["members"]:
        joined = "、".join(f"{row['label']}{row['status_label']}" for row in person["items"])
        analysis.append(f"{person['label']}意外核对：{joined}")
    analysis.append("保障年数对照：")
    for block in result["compare"]:
        for row in block["rows"]:
            if row["gap_exact_yuan"]:
                analysis.append(
                    f"{block['living_years']} 年 · {row['label']} · 精确值 {row['gap_exact_yuan']} 元；沟通值 {row['gap_talk_yuan']}"
                )
            else:
                analysis.append(f"{block['living_years']} 年 · {row['label']} · {row['display']}")
    appendix = ["计算附录使用精确值。沟通值只出现在各情景最终缺口。"]
    for item in result["death"]["members"] + result["critical"]["members"]:
        appendix.append(f"{item['label']}：{item['formula']}")
        for line in item["lines"]:
            appendix.append(f"{item['label']} · {line['label']} · 精确值 {line['exact_yuan']} 元 · {line['note']}")
        if item["gap_exact_yuan"]:
            appendix.append(f"{item['label']}最终缺口精确值 {item['gap_exact_yuan']} 元；沟通值 {item['gap_talk_yuan']}。")
        for note in item["notes"]:
            appendix.append(f"{item['label']}说明：{note}")
    appendix.extend(snapshot_lines(result["input_snapshot"], "zh"))
    result["document"] = {"summary": summary, "analysis": analysis, "appendix": appendix}


_STATUS_ZH = {
    "complete": "已完整",
    "not_applicable": "不适用",
    "provisional": "暂定",
    "blocked": "待核实",
}


def _status_zh(status: str) -> str:
    return _STATUS_ZH.get(status, status)


def _scenario_line(kind: str, item: dict[str, Any]) -> str:
    label = _status_zh(item["status"])
    if item["gap_exact_yuan"]:
        return (
            f"{item['label']}{kind}缺口：{item['gap_talk_yuan']} · 按当前假设计算 · 查看明细；"
            f"结论 {label}。"
        )
    return f"{item['label']}{kind}：{item['display']}；结论 {label}。"


