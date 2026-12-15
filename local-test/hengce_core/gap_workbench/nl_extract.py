"""专业版一句话只抽取字段。不计算缺口，不推荐产品。"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .model import SCHEMA, STATUSES, family_title, load_case

NL_LIMIT = 500
_MONEY = (
    "living_expense",
    "mortgage_balance",
    "mortgage_payment_monthly",
    "other_debt",
    "liquid_assets",
    "liquid_earmarked",
)
_TRI = ("living_includes_education", "living_includes_mortgage_payment")
_MEMBER_MONEY = ("annual_income", "education_annual")
_COVERS = ("life", "critical")
_MEDICAL = ("inpatient", "outside_social", "deductible_checked", "term_12m")
_ACCIDENT = ("death", "disability", "medical", "term_covers")
_ROLES = {"self", "spouse", "child", "other"}


class NotConfigured(Exception):
    pass


class ExtractError(Exception):
    pass


def fill_from_text(text: str, *, fictional: bool) -> tuple[dict[str, Any], list[str]]:
    raw = complete_chat(text)
    case, highlights = sanitize_extraction(raw, fictional=fictional)
    load_case(case)
    return case, highlights


def complete_chat(text: str) -> dict[str, Any]:
    mock = os.environ.get("ZHIQUAN_LLM_MOCK_FILE", "").strip()
    if mock:
        path = Path(mock)
        if not path.is_file():
            raise NotConfigured()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ExtractError("这次没有识别成表格。") from exc
        if data.get("not_configured") is True:
            raise NotConfigured()
        return data
    key = os.environ.get("ZHIQUAN_LLM_API_KEY", "").strip()
    if not key:
        raise NotConfigured()
    base = (os.environ.get("ZHIQUAN_LLM_BASE_URL") or "https://api.deepseek.com").rstrip("/")
    model = os.environ.get("ZHIQUAN_LLM_MODEL") or "deepseek-chat"
    body = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": text[:NL_LIMIT]},
        ],
    }
    request = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except Exception as exc:
        raise ExtractError("这次没有识别成表格。") from exc
    if not isinstance(parsed, dict):
        raise ExtractError("这次没有识别成表格。")
    return parsed


def sanitize_extraction(raw: Any, *, fictional: bool) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(raw, dict):
        raw = {}
    highlights: list[str] = []
    household = {key: {"status": "unknown"} for key in _MONEY}
    household["living_includes_education"] = "unknown"
    household["living_includes_mortgage_payment"] = "unknown"
    source_house = _household_source(raw)
    for key in _MONEY:
        taken, note = _money(source_house.get(key))
        if taken:
            household[key] = taken
            highlights.append(f"household.{key}")
            if note:
                highlights.append(note)
    for key in _TRI:
        taken_tri = _tri(source_house.get(key))
        if taken_tri:
            household[key] = taken_tri
            highlights.append(f"household.{key}")
    members = []
    source_members = raw.get("members") if isinstance(raw.get("members"), list) else []
    for index, item in enumerate(source_members[:8]):
        built = _member(item, index, highlights)
        if built:
            members.append(built)
    if not members:
        members.append(_empty_member("m1", "self", "本人"))
    title = _title(raw.get("title"), members)
    case = {
        "schema": SCHEMA,
        "title": title,
        "fictional": fictional is True,
        "household": household,
        "members": members,
        "assumptions": {
            "living_years": 5,
            "consumption_ratio": "0.30",
            "education_end_age": 22,
            "ci_income_years": 3,
            "ci_treatment_reserve_yuan": "300000",
            "final_expense_yuan": "0",
        },
        "priorities": [],
    }
    return case, highlights


def _member(raw: Any, index: int, highlights: list[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str):
        return None
    label = label.strip()
    if not label or len(label) > 16 or any(ord(ch) < 32 for ch in label) or _looks_like_id(label):
        return None
    role = _role(raw.get("role"), label)
    if role is None:
        return None
    if raw.get("age") in (None, ""):
        age = None
    else:
        age = _whole(raw.get("age"), 0, 100)
        if age is None:
            return None
    prefix = f"members.{index}"
    income, income_note = _money(_member_amount(raw, "annual_income"))
    income = income or {"status": "unknown"}
    if income.get("status") != "unknown":
        highlights.append(f"{prefix}.annual_income")
        if income_note:
            highlights.append(income_note)
    education, _education_note = _money(raw.get("education_annual"))
    education = education or {"status": "unknown"}
    if education.get("status") != "unknown":
        highlights.append(f"{prefix}.education_annual")
    life = _cover(_member_amount(raw, "life"))
    critical = _cover(_member_amount(raw, "critical"))
    if life.get("status") != "unknown":
        highlights.append(f"{prefix}.life")
    if critical.get("status") != "unknown":
        highlights.append(f"{prefix}.critical")
    medical = _checks(raw.get("medical"), _MEDICAL, f"{prefix}.medical", highlights)
    accident = _checks(raw.get("accident"), _ACCIDENT, f"{prefix}.accident", highlights)
    return {
        "id": f"m{index + 1}",
        "role": role,
        "label": label,
        "age": age,
        "annual_income": income,
        "life": life,
        "critical": critical,
        "education_annual": education,
        "medical": medical,
        "accident": accident,
    }


def _empty_member(member_id: str, role: str, label: str) -> dict[str, Any]:
    return {
        "id": member_id,
        "role": role,
        "label": label,
        "age": None,
        "annual_income": {"status": "unknown"},
        "life": {"status": "unknown"},
        "critical": {"status": "unknown"},
        "education_annual": {"status": "unknown"},
        "medical": {key: "unknown" for key in _MEDICAL},
        "accident": {key: "unknown" for key in _ACCIDENT},
    }


def _money(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw, str):
        if _is_absent(raw):
            return {"status": "confirmed_absent"}, None
        matched = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(万|万元|元)?\s*", raw)
        if matched:
            raw = {"amount": matched.group(1), "unit": "yuan" if matched.group(2) == "元" else "wan"}
        else:
            raw = None
    if isinstance(raw, (int, Decimal)) and not isinstance(raw, bool):
        raw = {"amount": raw, "unit": "wan"}
    if not isinstance(raw, dict):
        return None, None
    status = _status(raw.get("status"))
    if status == "unknown":
        return None, None
    if status == "confirmed_absent" or _is_absent(raw.get("amount")) or _is_absent(raw.get("value")):
        return {"status": "confirmed_absent"}, None
    unit = _unit(raw.get("unit") or raw.get("单位"))
    amount = _decimal(raw.get("amount"))
    if amount is None:
        amount = _decimal(raw.get("value") if "value" in raw else raw.get("金额"))
    if amount is None or amount < 0 or amount > Decimal("100000000"):
        return None, None
    if unit is None:
        unit = "wan"
    period = raw.get("period") or raw.get("周期")
    note = None
    if period in ("month", "月", "monthly"):
        shown = _amount_text(amount)
        amount = amount * 12
        note = f"月收入 {shown}{'万' if unit == 'wan' else '元'}按 12 个月换算为年收入 {_amount_text(amount)}{'万' if unit == 'wan' else '元'}。"
    if amount > Decimal("100000000"):
        return None, None
    return {"status": status or "confirmed", "amount": _amount_text(amount), "unit": unit}, note


def _cover(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str) and (_is_absent(raw) or raw.strip() in ("不清楚", "未知")):
        return {"status": "confirmed_absent"} if _is_absent(raw) else {"status": "unknown"}
    if isinstance(raw, (int, Decimal)) and not isinstance(raw, bool):
        raw = {"amount": raw, "unit": "wan"}
    if isinstance(raw, str):
        raw = {"amount": raw, "unit": "wan"}
    money, _note = _money(raw if isinstance(raw, dict) else None)
    if not money:
        return {"status": "unknown"}
    if money["status"] == "confirmed_absent":
        return money
    term = raw.get("term_end_age") if isinstance(raw, dict) else None
    if isinstance(term, dict) and term.get("lifelong") is True and "value" not in term:
        money["term_end_age"] = {"status": "confirmed", "lifelong": True}
        return money
    age = _whole(term.get("value"), 0, 110) if isinstance(term, dict) else None
    if age is None:
        money["term_end_age"] = {"status": "unknown"}
        return money
    money["term_end_age"] = {"status": "confirmed", "value": age}
    return money


def _checks(raw: Any, keys: tuple[str, ...], prefix: str, highlights: list[str]) -> dict[str, str]:
    source = raw if isinstance(raw, dict) else {}
    out = {}
    for key in keys:
        status = source.get(key)
        if status in STATUSES and status != "unknown":
            out[key] = status
            highlights.append(f"{prefix}.{key}")
        else:
            out[key] = "unknown"
    return out


def _tri(value: Any) -> str | None:
    if value in ("yes", "no"):
        return value
    return None


def _whole(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or isinstance(value, float):
        return None
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return None
    if low <= number <= high:
        return number
    return None


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _title(value: Any, members: list[dict[str, Any]]) -> str:
    made = family_title(members)
    if made != "未命名家庭案例":
        return made
    if isinstance(value, str):
        text = value.strip()
        if text and not text.startswith("口述") and len(text) <= 40 and not any(ord(ch) < 32 for ch in text) and not _looks_like_id(text):
            return text
    return "未命名家庭案例"


def _household_source(raw: dict[str, Any]) -> dict[str, Any]:
    house = dict(raw.get("household")) if isinstance(raw.get("household"), dict) else {}
    aliases = {
        "房贷": "mortgage_balance",
        "房贷余额": "mortgage_balance",
        "房贷本金": "mortgage_balance",
        "mortgage": "mortgage_balance",
        "月供": "mortgage_payment_monthly",
    }
    for key in _MONEY:
        if key not in house and key in raw:
            house[key] = raw[key]
    for src, dest in aliases.items():
        if dest not in house and src in house:
            house[dest] = house[src]
        if dest not in house and src in raw:
            house[dest] = raw[src]
    return house


def _member_amount(raw: dict[str, Any], key: str) -> Any:
    if key == "annual_income":
        for alt in ("月薪", "月收入", "monthly_income"):
            if alt in raw and raw.get("annual_income") is None:
                value = raw[alt]
                if isinstance(value, dict):
                    value = dict(value)
                    value.setdefault("period", "month")
                    return value
                return {"amount": value, "unit": "wan", "period": "month"}
        for alt in ("年收入", "收入"):
            if alt in raw and "annual_income" not in raw:
                return raw[alt]
    if key == "life":
        return raw.get("life", raw.get("寿险", raw.get("身故保额")))
    if key == "critical":
        return raw.get("critical", raw.get("重疾", raw.get("重疾险")))
    return raw.get(key)


def _role(role: Any, label: str) -> str | None:
    if role in _ROLES:
        return role
    text = f"{role or ''}{label}"
    if any(word in text for word in ("太太", "老婆", "妻子", "配偶", "夫人")):
        return "spouse"
    if any(word in text for word in ("孩子", "儿子", "女儿", "子女")):
        return "child"
    if any(word in text for word in ("本人", "自己", "老公", "丈夫", "先生", "妈妈", "爸爸")):
        return "self"
    return None


def _status(value: Any) -> str | None:
    if value in ("unknown", "不清楚", "未知", None, ""):
        return "unknown" if value not in (None, "") else None
    if value in ("confirmed_absent", "none", "absent", "没有", "无"):
        return "confirmed_absent"
    if value in ("confirmed", "已确认"):
        return "confirmed"
    if value in ("stated_pending", "口述待确认"):
        return "stated_pending"
    if value in STATUSES:
        return value
    return None


def _unit(value: Any) -> str | None:
    if value in ("wan", "万", "万元"):
        return "wan"
    if value in ("yuan", "元"):
        return "yuan"
    return None


def _is_absent(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return text in ("没有", "无", "没买", "没有房贷", "无房贷", "未投保", "没有买") or text.startswith("没有")


def _amount_text(amount: Decimal) -> str:
    text = format(amount, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _looks_like_id(text: str) -> bool:
    digits = "".join(ch for ch in text if ch.isdigit())
    return len(digits) >= 11


_SYSTEM = (
    "你只把保险经纪人的一句话拆成下面这种 JSON，不要计算缺口，不要推荐产品，不要写结论。"
    "没提到的字段不要输出。说没有、无、没买，status 用 confirmed_absent，不要填 0。"
    "说不清楚，status 用 unknown，不要填 0。说了数字，status 用 confirmed。"
    "金额的 unit 只能是 wan 或 yuan。月薪、月收入要加 period 为 month，amount 仍写月金额，不要自己乘 12。"
    "没有说保到多少岁时，不要编 term_end_age。没有说年龄时，不要编 age。"
    "role 只能是 self、spouse、child、other。称呼用口述里的叫法。"
    "示例："
    '{"household":{"mortgage_balance":{"status":"confirmed","amount":"120","unit":"wan"}},'
    '"members":['
    '{"role":"self","label":"先生","age":35,"annual_income":{"status":"confirmed","amount":"30","unit":"wan"}},'
    '{"role":"spouse","label":"太太","annual_income":{"status":"confirmed","amount":"15","unit":"wan"}},'
    '{"role":"child","label":"孩子","age":8}'
    ']}'
    "没有房贷时 mortgage_balance 的 status 是 confirmed_absent。"
    "月薪示例：annual_income 为 {\"status\":\"confirmed\",\"amount\":\"2\",\"unit\":\"wan\",\"period\":\"month\"}。"
    "有保额但没说期限：life 为 {\"status\":\"confirmed\",\"amount\":\"100\",\"unit\":\"wan\"}。"
)


def followup_questions(case: dict[str, Any]) -> list[str]:
    """抽取后还缺什么，就追问什么。答不上来保持 unknown，不猜。"""
    questions: list[str] = []
    household = case.get("household") or {}
    labels = {
        "living_expense": "这个家一年日常支出大概多少？",
        "mortgage_balance": "家里有房贷吗？有的话本金还剩多少？",
        "mortgage_payment_monthly": "每月房贷月供多少？",
        "other_debt": "房贷之外还有其他借款吗？",
        "liquid_assets": "能马上动用的存款大概多少？",
    }
    for key, question in labels.items():
        if (household.get(key) or {}).get("status") == "unknown":
            questions.append(question)
    for member in case.get("members") or []:
        label = member.get("label") or "这位成员"
        if member.get("role") != "child" and (member.get("annual_income") or {}).get("status") == "unknown":
            questions.append(f"{label}一年收入大概多少？")
        if (member.get("life") or {}).get("status") == "unknown":
            questions.append(f"{label}现在有寿险吗？身故保额多少？")
        if (member.get("critical") or {}).get("status") == "unknown":
            questions.append(f"{label}现在有重疾险吗？保额多少？")
        if member.get("age") is None:
            questions.append(f"{label}今年多大？")
    return questions[:12]
