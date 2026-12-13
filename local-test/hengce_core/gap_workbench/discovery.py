"""客户问卷和同类客户模板。

问卷答案只在导入前暂存。未知不会被写成 0。模板里的数字是示例假设。
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from .model import DEFAULT_ASSUMPTIONS, MEDICAL_ITEMS, ACCIDENT_ITEMS, family_title, load_case

KEEP_DAYS = 7
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
PRIVACY = "填写的内容会暂时保存在服务器上，经纪人导入后立即删除，最长保留 7 天。这些内容只用于这位经纪人的保障缺口分析。"
PRO_HINT = "了解客户需专业版。"
STATUS_WAITING = "等待客户填写"
STATUS_SUBMITTED = "已提交，待导入"
STATUSES = ("confirmed_absent", "unknown", "confirmed", "stated_pending")
CHECK_MAP = {
    "yes": "confirmed",
    "no": "confirmed_absent",
    "unknown": "unknown",
    "pending": "stated_pending",
    "confirmed": "confirmed",
    "confirmed_absent": "confirmed_absent",
    "stated_pending": "stated_pending",
}
STATUS_TEXT = {
    "unknown": "不清楚",
    "confirmed_absent": "没有",
    "confirmed": "已填写",
    "stated_pending": "口述，还没核对",
}
_DIGIT_RUN = re.compile(r"\d{11,}")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def expiry(created: datetime) -> datetime:
    return created + timedelta(days=KEEP_DAYS)


def accept_token(token: str) -> bool:
    return bool(TOKEN_RE.fullmatch(token or ""))


def answers_from_client(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """整理客户提交。失败时不回显原文。"""
    if not isinstance(raw, dict):
        return None, "这次没有保存。"
    packed = _json_size(raw)
    if packed > 24000:
        return None, "问卷过长。"
    members_raw = raw.get("members")
    if not isinstance(members_raw, list) or not members_raw:
        return None, "请至少填写一位成员的称呼。"
    if len(members_raw) > 8:
        return None, "请把成员控制在 8 位以内。"
    members = []
    for item in members_raw:
        if not isinstance(item, dict):
            continue
        label = _label(item.get("label"))
        if label is None:
            return None, "请只用称呼，不要填写电话或证件号。"
        if not label:
            continue
        role = item.get("role") if item.get("role") in ("self", "spouse", "child", "other") else "other"
        members.append({
            "role": role,
            "label": label,
            "age": _age(item.get("age")),
            "annual_income": {"status": "confirmed_absent"} if role == "child" else _money(item.get("annual_income")),
            "life": _cover(item.get("life")),
            "critical": _cover(item.get("critical")),
            "medical": _checks(item.get("medical"), MEDICAL_ITEMS),
            "accident": _checks(item.get("accident"), ACCIDENT_ITEMS),
        })
    if not members:
        return None, "请至少填写一位成员的称呼。"
    title = _label(raw.get("title"))
    if title is None:
        return None, "请只用称呼，不要填写电话或证件号。"
    goals = []
    for goal in raw.get("goals") or []:
        if not isinstance(goal, str):
            continue
        text = _label(goal)
        if text is None:
            return None, "请只用称呼，不要填写电话或证件号。"
        if text:
            goals.append(text[:40])
        if len(goals) >= 6:
            break
    household = raw.get("household") if isinstance(raw.get("household"), dict) else {}
    clean = {
        "title": (title or members[0]["label"])[:40],
        "household": {
            "living_expense": _money(household.get("living_expense")),
            "living_includes_education": _tri(household.get("living_includes_education")),
            "living_includes_mortgage_payment": _tri(household.get("living_includes_mortgage_payment")),
            "mortgage_balance": _money(household.get("mortgage_balance")),
            "mortgage_payment_monthly": _money(household.get("mortgage_payment_monthly")),
            "other_debt": _money(household.get("other_debt")),
            "education_annual": _money(household.get("education_annual")),
            "liquid_assets": _money(household.get("liquid_assets")),
            "liquid_earmarked": _money(household.get("liquid_earmarked")),
        },
        "members": members,
        "goals": goals,
    }
    _relax_earmark(clean["household"])
    return clean, None


def case_from_answers(clean: dict[str, Any], ages: dict | None = None) -> dict[str, Any]:
    """生成工作台案例。年龄不清楚且经纪人未补时，不写入，也不用 0。"""
    fills = ages if isinstance(ages, dict) else {}
    review = []
    needs_age = []
    members = []
    for index, item in enumerate(clean["members"]):
        age, missing = _resolved_age(item, index, fills)
        review.append({"who": item["label"], "field": "年龄", "value": "不清楚，不会当成 0" if missing else f"{age}岁"})
        if missing:
            needs_age.append({"index": index, "label": item["label"]})
        lines = [("身故保障", item["life"]), ("重疾保障", item["critical"])]
        if item["role"] != "child":
            lines = [("年收入", item["annual_income"]), *lines]
        review.extend(_money_lines(item["label"], lines))
        if age is None:
            continue
        members.append({
            "id": f"m{index + 1}",
            "role": item["role"],
            "label": item["label"],
            "age": age,
            "annual_income": {"status": "confirmed_absent"} if item["role"] == "child" else _stored_money(item["annual_income"]),
            "life": _stored_cover(item["life"]),
            "critical": _stored_cover(item["critical"]),
            "education_annual": {"status": "confirmed_absent"},
            "medical": item["medical"],
            "accident": item["accident"],
        })
    house = dict(clean["household"])
    education = house.pop("education_annual", {"status": "unknown"})
    _place_education(members, education)
    review.extend(_money_lines("家庭", [
        ("年日常支出", house["living_expense"]),
        ("每年教育支出", education),
        ("房贷本金", house["mortgage_balance"]),
        ("房贷月供", house["mortgage_payment_monthly"]),
        ("其他负债", house["other_debt"]),
    ]))
    house["living_includes_education"] = "unknown" if education.get("status") == "unknown" else "no"
    if needs_age or not members:
        return {"ok": False, "case": None, "review": review, "needs_age": needs_age}
    title = family_title(members)
    if title == "未命名家庭案例":
        title = (clean.get("title") or "未命名家庭案例")[:40]
    priorities = []
    for index, goal in enumerate(clean.get("goals") or []):
        priorities.append({
            "id": f"p{index + 1}",
            "title": goal[:40],
            "client_note": "客户在问卷里写下的目标，请经纪人核对。",
            "type": "目标",
            "members": [members[0]["id"]],
            "importance": "未设定",
            "urgency": "未设定",
            "status": "待讨论",
            "linked_scenarios": ["death"],
            "visit_log": [],
        })
    case = {
        "schema": "zhiquan.gap.case.v1",
        "title": title,
        "fictional": False,
        "household": {key: (_stored_money(value) if isinstance(value, dict) else value) for key, value in house.items()},
        "members": members,
        "assumptions": dict(DEFAULT_ASSUMPTIONS),
        "priorities": priorities,
    }
    load_case(case)
    return {"ok": True, "case": case, "review": review, "needs_age": []}


def stencil_catalog() -> list[dict[str, str]]:
    return [{"id": item["id"], "title": item["title"], "blurb": item["blurb"]} for item in _STENCILS]


def stencil_case(stencil_id: str) -> dict[str, Any] | None:
    for item in _STENCILS:
        if item["id"] == stencil_id:
            case = item["case"]()
            load_case(case)
            return case
    return None


def _json_size(raw: dict) -> int:
    import json
    return len(json.dumps(raw, ensure_ascii=False))


def _label(value: Any) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if not text:
        return ""
    if any(ord(ch) < 32 for ch in text) or _DIGIT_RUN.search(text):
        return None
    return text[:16]


def _age(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        status = raw.get("status")
        if status != "confirmed":
            return {"status": "unknown"}
        value = _whole(raw.get("value"))
        if value is None:
            return {"status": "unknown"}
        return {"status": "confirmed", "value": value}
    value = _whole(raw)
    if value is None:
        return {"status": "unknown"}
    return {"status": "confirmed", "value": value}


def _whole(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, int) and 0 <= value <= 100:
        return value
    return None


def _money(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {"status": "unknown"}
    status = raw.get("status")
    if status not in STATUSES:
        status = "unknown"
    if status in ("unknown", "confirmed_absent"):
        return {"status": status}
    amount = _amount(raw.get("amount"))
    unit = raw.get("unit") if raw.get("unit") in ("yuan", "wan") else "wan"
    if amount is None:
        return {"status": "unknown"}
    return {"status": status, "amount": amount, "unit": unit}


def _amount(value: Any) -> str | None:
    if isinstance(value, bool) or isinstance(value, float) or value is None:
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d+(\.\d{1,2})?", text):
        return None
    amount = Decimal(text)
    if amount < 0 or amount > Decimal("100000000"):
        return None
    return format(amount, "f")


def _cover(raw: Any) -> dict[str, Any]:
    money = _money(raw if isinstance(raw, dict) else None)
    if money["status"] in ("unknown", "confirmed_absent"):
        return money
    term = {"status": "unknown"}
    raw_term = raw.get("term_end_age") if isinstance(raw, dict) else None
    if isinstance(raw_term, dict) and raw_term.get("status") in ("confirmed", "stated_pending"):
        if raw_term.get("lifelong") is True:
            term = {"status": raw_term["status"], "lifelong": True}
        else:
            end = _whole(raw_term.get("value"))
            if end is not None and end <= 110:
                term = {"status": raw_term["status"], "value": end}
    money["term_end_age"] = term
    return money


def _checks(raw: Any, items: tuple) -> dict[str, str]:
    source = raw if isinstance(raw, dict) else {}
    out = {}
    for key, _title in items:
        out[key] = CHECK_MAP.get(source.get(key), "unknown")
    return out


def _tri(value: Any) -> str:
    if value in ("unknown", "yes", "no"):
        return value
    return "unknown"


def _relax_earmark(household: dict) -> None:
    liquid = _as_yuan(household["liquid_assets"])
    marked = _as_yuan(household["liquid_earmarked"])
    if liquid is not None and marked is not None and marked > liquid:
        household["liquid_earmarked"] = {"status": "unknown"}


def _as_yuan(field: dict) -> Decimal | None:
    if field.get("status") not in ("confirmed", "stated_pending") or "amount" not in field:
        return None
    amount = Decimal(field["amount"])
    return amount * Decimal(10000) if field.get("unit") == "wan" else amount


def _place_education(members: list[dict], education: dict) -> None:
    """教育支出只记在家庭层。有子女时，这笔金额只挂到第一位子女，避免按人数重复计入。"""
    placed = False
    for member in members:
        if member["role"] != "child":
            member["education_annual"] = {"status": "confirmed_absent"}
            continue
        if not placed:
            member["education_annual"] = _stored_money(education)
            placed = True
        else:
            member["education_annual"] = {"status": "confirmed_absent"}


def _resolved_age(item: dict, index: int, fills: dict) -> tuple[int | None, bool]:
    if item["age"].get("status") == "confirmed":
        return int(item["age"]["value"]), False
    override = fills.get(str(index), fills.get(index))
    value = _whole(override)
    if value is None:
        return None, True
    return value, False


def _stored_money(field: dict) -> dict[str, str]:
    if field.get("status") in ("unknown", "confirmed_absent") or "amount" not in field:
        return {"status": field.get("status") if field.get("status") in STATUSES else "unknown"}
    return {"status": field["status"], "amount": field["amount"], "unit": field.get("unit") or "wan"}


def _stored_cover(field: dict) -> dict[str, Any]:
    stored = _stored_money(field)
    if stored["status"] in ("unknown", "confirmed_absent"):
        return stored
    term = field.get("term_end_age") if isinstance(field.get("term_end_age"), dict) else {"status": "unknown"}
    if term.get("status") == "unknown":
        stored["term_end_age"] = {"status": "unknown"}
    elif term.get("lifelong") is True:
        stored["term_end_age"] = {"status": term["status"], "lifelong": True}
    elif "value" in term:
        stored["term_end_age"] = {"status": term["status"], "value": term["value"]}
    else:
        stored["term_end_age"] = {"status": "unknown"}
    return stored


def _money_lines(who: str, pairs: list[tuple[str, dict]]) -> list[dict[str, str]]:
    lines = []
    for field, raw in pairs:
        status = raw.get("status") or "unknown"
        text = STATUS_TEXT.get(status, "不清楚")
        if status in ("confirmed", "stated_pending") and raw.get("amount"):
            unit = "万元" if raw.get("unit") == "wan" else "元"
            text = f"{text} {raw['amount']}{unit}"
        if status == "unknown":
            text = "不清楚，不会当成 0"
        lines.append({"who": who, "field": field, "value": text})
    return lines


def _member(role: str, member_id: str, label: str, age: int, income, life, critical, education=None) -> dict:
    return {
        "id": member_id,
        "role": role,
        "label": label,
        "age": age,
        "annual_income": income,
        "life": life,
        "critical": critical,
        "education_annual": education or {"status": "confirmed_absent"},
        "medical": {key: "unknown" for key, _title in MEDICAL_ITEMS},
        "accident": {key: "unknown" for key, _title in ACCIDENT_ITEMS},
    }


def _wan(amount: str, status: str = "confirmed") -> dict[str, str]:
    return {"status": status, "amount": amount, "unit": "wan"}


def _cover_to(amount: str, end_age: int) -> dict:
    return {"status": "confirmed", "amount": amount, "unit": "wan", "term_end_age": {"status": "confirmed", "value": end_age}}


def _house(living: str, mortgage: str | None, payment: str | None = None) -> dict:
    return {
        "living_expense": _wan(living),
        "living_includes_education": "no",
        "living_includes_mortgage_payment": "no",
        "mortgage_balance": _wan(mortgage) if mortgage else {"status": "confirmed_absent"},
        "mortgage_payment_monthly": {"status": "confirmed", "amount": payment, "unit": "yuan"} if payment else {"status": "confirmed_absent"},
        "other_debt": {"status": "confirmed_absent"},
        "liquid_assets": {"status": "unknown"},
        "liquid_earmarked": {"status": "unknown"},
    }


def _wrap(title: str, household: dict, members: list, note: str) -> dict:
    return {
        "schema": "zhiquan.gap.case.v1",
        "title": title,
        "fictional": True,
        "household": household,
        "members": members,
        "assumptions": dict(DEFAULT_ASSUMPTIONS),
        "priorities": [{
            "id": "p1",
            "title": "先核对示例假设",
            "client_note": note,
            "type": "目标",
            "members": [members[0]["id"]],
            "importance": "未设定",
            "urgency": "未设定",
            "status": "待讨论",
            "linked_scenarios": ["death"],
            "visit_log": [],
        }],
    }


def _stencil_dual() -> dict:
    return _wrap(
        "示例假设 · 双职工有娃有房贷",
        _house("14", "60", "4000"),
        [
            _member("self", "m1", "示例本人", 38, _wan("22"), _cover_to("40", 65), _cover_to("15", 65), {"status": "confirmed_absent"}),
            _member("spouse", "m2", "示例配偶", 36, _wan("16"), {"status": "unknown"}, _cover_to("8", 65)),
            _member("child", "m3", "示例子女", 5, {"status": "confirmed_absent"}, {"status": "unknown"}, {"status": "unknown"}, _wan("1")),
        ],
        "示例假设，供经纪人修改，不是某位真实客户的资料。",
    )


def _stencil_single() -> dict:
    return _wrap(
        "示例假设 · 单身白领",
        _house("8", None),
        [_member("self", "m1", "示例本人", 29, _wan("12"), {"status": "unknown"}, _cover_to("10", 60))],
        "示例假设，供经纪人修改，不是某位真实客户的资料。",
    )


def _stencil_newlywed() -> dict:
    return _wrap(
        "示例假设 · 新婚无娃",
        _house("10", "40", "3000"),
        [
            _member("self", "m1", "示例本人", 28, _wan("11"), {"status": "unknown"}, {"status": "unknown"}),
            _member("spouse", "m2", "示例配偶", 27, _wan("9"), {"status": "unknown"}, {"status": "unknown"}),
        ],
        "示例假设，供经纪人修改，不是某位真实客户的资料。",
    )


def _stencil_single_parent() -> dict:
    house = _house("11", None)
    house["mortgage_balance"] = {"status": "unknown"}
    return _wrap(
        "示例假设 · 单亲家庭",
        house,
        [
            _member("self", "m1", "示例本人", 40, _wan("15"), _cover_to("20", 60), {"status": "unknown"}),
            _member("child", "m2", "示例子女", 9, {"status": "confirmed_absent"}, {"status": "unknown"}, {"status": "unknown"}, _wan("2")),
        ],
        "示例假设，供经纪人修改，不是某位真实客户的资料。房贷本金在这份模板里是不清楚，不会当成 0。",
    )


def _stencil_retire() -> dict:
    house = _house("9", None)
    house["mortgage_balance"] = {"status": "confirmed_absent"}
    return _wrap(
        "示例假设 · 临近退休夫妇",
        house,
        [
            _member("self", "m1", "示例本人", 58, _wan("8"), {"status": "confirmed", "amount": "20", "unit": "wan", "term_end_age": {"status": "confirmed", "lifelong": True}}, _cover_to("10", 80)),
            _member("spouse", "m2", "示例配偶", 56, {"status": "confirmed_absent"}, {"status": "unknown"}, {"status": "unknown"}),
        ],
        "示例假设，供经纪人修改，不是某位真实客户的资料。",
    )


_STENCILS = (
    {"id": "dual-mortgage", "title": "双职工有娃有房贷", "blurb": "两位在职成年人和一名子女，带一笔房贷本金。数字是示例假设。", "case": _stencil_dual},
    {"id": "single", "title": "单身白领", "blurb": "一位在职成年人，没有房贷。数字是示例假设。", "case": _stencil_single},
    {"id": "newlywed", "title": "新婚无娃", "blurb": "两位在职成年人，有一笔较小的房贷。数字是示例假设。", "case": _stencil_newlywed},
    {"id": "single-parent", "title": "单亲家庭", "blurb": "一位成年人和一名子女。房贷标成不清楚，不会当成 0。", "case": _stencil_single_parent},
    {"id": "near-retire", "title": "临近退休夫妇", "blurb": "两位临近退休的成年人，没有房贷。数字是示例假设。", "case": _stencil_retire},
)
