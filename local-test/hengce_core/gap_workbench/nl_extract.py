"""专业版一句话只抽取字段。不计算缺口，不推荐产品。"""

from __future__ import annotations

import json
import os
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .model import SCHEMA, STATUSES, load_case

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
    source_house = raw.get("household") if isinstance(raw.get("household"), dict) else {}
    for key in _MONEY:
        taken = _money(source_house.get(key))
        if taken:
            household[key] = taken
            highlights.append(f"household.{key}")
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
        members.append(_empty_member("m1", "self", "成员甲"))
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
    role = raw.get("role")
    if role not in _ROLES:
        return None
    label = raw.get("label")
    if not isinstance(label, str):
        return None
    label = label.strip()
    if not label or len(label) > 16 or any(ord(ch) < 32 for ch in label) or _looks_like_id(label):
        return None
    age = _whole(raw.get("age"), 0, 100)
    if age is None:
        return None
    prefix = f"members.{index}"
    income = _money(raw.get("annual_income")) or {"status": "unknown"}
    if income.get("status") != "unknown":
        highlights.append(f"{prefix}.annual_income")
    education = _money(raw.get("education_annual")) or {"status": "unknown"}
    if education.get("status") != "unknown":
        highlights.append(f"{prefix}.education_annual")
    life = _cover(raw.get("life"))
    critical = _cover(raw.get("critical"))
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
        "age": 35,
        "annual_income": {"status": "unknown"},
        "life": {"status": "unknown"},
        "critical": {"status": "unknown"},
        "education_annual": {"status": "unknown"},
        "medical": {key: "unknown" for key in _MEDICAL},
        "accident": {key: "unknown" for key in _ACCIDENT},
    }


def _money(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    status = raw.get("status")
    if status not in STATUSES or status == "unknown":
        return None
    if status == "confirmed_absent":
        return {"status": "confirmed_absent"}
    unit = raw.get("unit")
    if unit not in ("yuan", "wan"):
        return None
    amount = _decimal(raw.get("amount"))
    if amount is None or amount < 0 or amount > Decimal("100000000"):
        return None
    text = format(amount, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return {"status": status, "amount": text, "unit": unit}


def _cover(raw: Any) -> dict[str, Any]:
    money = _money(raw)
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
        return {"status": "unknown"}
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
    if isinstance(value, str):
        text = value.strip()
        if text and len(text) <= 40 and not any(ord(ch) < 32 for ch in text) and not _looks_like_id(text):
            return text
    names = "、".join(item["label"] for item in members[:3])
    text = f"口述 {names}"
    return text[:40]


def _looks_like_id(text: str) -> bool:
    digits = "".join(ch for ch in text if ch.isdigit())
    return len(digits) >= 11


_SYSTEM = (
    "你只把保险经纪人的一句话拆成 JSON 字段，不要计算缺口，不要推荐产品，不要写结论。"
    "没提到的金额不要输出。提到没有、无、没买，status 用 confirmed_absent。"
    "提到了具体数字，status 用 confirmed，unit 用 wan 或 yuan。"
    "角色只能是 self、spouse、child、other。称呼用口述里的叫法，不要编真实姓名。"
    "household 可含 living_expense、mortgage_balance、mortgage_payment_monthly、other_debt、liquid_assets、liquid_earmarked，"
    "以及 living_includes_education、living_includes_mortgage_payment（yes 或 no）。"
    "members 每项含 role、label、age、annual_income、education_annual、life、critical、medical、accident。"
    "life 和 critical 在有保额时要带 term_end_age。medical 的键是 inpatient、outside_social、deductible_checked、term_12m。"
    "accident 的键是 death、disability、medical、term_covers。核对项的值只能是 confirmed、confirmed_absent、unknown、stated_pending。"
)
