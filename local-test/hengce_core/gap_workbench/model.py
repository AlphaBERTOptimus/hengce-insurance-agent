"""案例结构、金额单位、输入快照和确认哈希。

未知和口述待确认会原样保留，不会在这里被换成 0。
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

RULE_VERSION = "gap-wb-1"
ASSUMPTION_VERSION = "demo-2026.12-a"
SCHEMA = "zhiquan.gap.case.v1"
LEGACY_SCHEMA = "hengce.gap.case.v1"

PAGE_BANNER = "仅使用虚构案例进行验证"
PAGE_PRIVACY = "案例保存在本机；计算时会发送至服务器处理。"

STATUSES = ("confirmed_absent", "unknown", "confirmed", "stated_pending")
STATUS_LABELS = {
    "confirmed_absent": "确认没有",
    "unknown": "未知",
    "confirmed": "已确认",
    "stated_pending": "口述待确认",
}
TRI = ("unknown", "yes", "no")
ROLES = ("self", "spouse", "child", "other")
ROLE_LABELS = {"self": "本人", "spouse": "配偶", "child": "子女", "other": "其他同住成年人"}

MEDICAL_ITEMS = (
    ("inpatient", "住院医疗责任"),
    ("outside_social", "社保外费用"),
    ("deductible_checked", "免赔额是否已核对"),
    ("term_12m", "保障期限是否覆盖未来 12 个月"),
)
ACCIDENT_ITEMS = (
    ("death", "意外身故责任"),
    ("disability", "意外伤残责任"),
    ("medical", "意外医疗责任"),
    ("term_covers", "保障期限是否覆盖要核对的期间"),
)

DEFAULT_ASSUMPTIONS = {
    "living_years": 5,
    "consumption_ratio": "0.30",
    "education_end_age": 22,
    "ci_income_years": 3,
    "ci_treatment_reserve_yuan": "300000",
    "final_expense_yuan": "0",
}

RULE_NOTES = [
    "以下参数都是演示假设，不是监管标准。公式按常见的家庭责任思路写成示例，未折现，不代表任何机构的正式规定。",
    "未知不会按 0 参与计算。确认没有才会按 0 计入，并在附录中写明。",
    "房贷只计入本金。已经填写本金时，月供不计入；如果日常支出里已经含有月供，会先扣掉年供，再计入本金。",
    "教育支出只在「日常支出未包含教育」时单列。已经包含在日常支出中的，不再加一次。",
    "身故保障和重疾保障只有在覆盖情景期限时才抵扣。止期早于「当前年龄 + 情景年数」的，不计入。期限未知时，不给出缺口数字。",
    "各成员的身故情景是互斥的，不能相加。",
    "子女和未满 18 岁的成员不计算家庭责任身故保额。年收入已确认没有的成年人，不把家务折算成保额。",
    "重疾按「演示治疗储备 + 有收入成年人的年收入 × 补偿年数」计算。不抵扣寿险、医疗、意外、年金或已交保费，也不自动用可变现资产抵扣。子女不按收入倍数估算。",
    "医疗和意外只做责任核对，不计算保额缺口。",
    "分项金额换算到分后四舍五入，再加总。沟通值只把最终缺口四舍五入到万元，中间步骤不向上取整。",
    "确认版只在经办人确认、且输入哈希仍与快照一致时生成。修改任何输入都会使确认失效。本机修改记录只用于复盘，不是防篡改审计。",
]

TOP_KEYS = {
    "schema",
    "title",
    "fictional",
    "household",
    "members",
    "assumptions",
    "priorities",
    "local_log",
    "confirmation",
}
HOUSE_KEYS = {
    "living_expense",
    "living_includes_education",
    "living_includes_mortgage_payment",
    "mortgage_balance",
    "mortgage_payment_monthly",
    "other_debt",
    "liquid_assets",
    "liquid_earmarked",
}
MEMBER_KEYS = {
    "id",
    "role",
    "label",
    "age",
    "annual_income",
    "life",
    "critical",
    "education_annual",
    "medical",
    "accident",
}
MONEY_KEYS = {"status", "amount", "unit"}
COVER_KEYS = {"status", "amount", "unit", "term_end_age"}
TERM_KEYS = {"status", "value", "lifelong"}
ASSUMPTION_KEYS = set(DEFAULT_ASSUMPTIONS)
PRIORITY_TYPES = ("目标", "顾虑", "即将发生的决定")
IMPORTANCE = ("高", "中", "低", "未设定")
URGENCY = ("近期", "一年内", "较远", "未设定")
PRIORITY_STATUS = ("待讨论", "已讨论", "跟进中", "已完成")
SCENARIO_LINKS = ("death", "critical", "medical", "accident")
SCENARIO_LABELS = {
    "death": "身故（家庭责任）",
    "critical": "重疾",
    "medical": "医疗核对",
    "accident": "意外核对",
}


class CaseError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(errors[0] if errors else "案例没有通过校验")


def fen(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def yuan_str(value: Decimal) -> str:
    return f"{fen(value):.2f}"


def talk_str(value: Decimal) -> str:
    wan = (fen(value) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{int(wan)}万元"


def apply_import(current: dict | None, raw: str) -> dict[str, Any]:
    """校验导入文本。失败时原样返回 current，不替换。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "case": current, "errors": ["文件不是 JSON，原有案例未改动。"], "replaced": False}
    if isinstance(data, dict) and "case" in data and "schema" not in data:
        data = data["case"]
    try:
        load_case(data)
    except CaseError as exc:
        return {"ok": False, "case": current, "errors": list(exc.errors), "replaced": False}
    return {"ok": True, "case": data, "errors": [], "replaced": True}


def load_case(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CaseError(["案例必须是 JSON 对象。"])
    unknown = sorted(set(data) - TOP_KEYS)
    if unknown:
        raise CaseError([f"不能识别的字段：{'、'.join(unknown)}。"])
    if data.get("schema") not in (SCHEMA, LEGACY_SCHEMA):
        raise CaseError(["案例版本不正确。请使用本工作台导出的文件。"])
    if not isinstance(data.get("fictional"), bool):
        raise CaseError(["请标明案例是虚构演示还是真实客户。"])
    title = data.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 40 or _controls(title):
        raise CaseError(["请填写 40 字以内的案例标题，不要使用真实姓名。"])
    household = _household(data.get("household"))
    members_raw = data.get("members")
    if not isinstance(members_raw, list) or not members_raw or len(members_raw) > 8:
        raise CaseError(["请至少填写 1 位成员，最多 8 位。"])
    members = [_member(item, index) for index, item in enumerate(members_raw)]
    ids = [item["id"] for item in members]
    if len(ids) != len(set(ids)):
        raise CaseError(["成员编号重复。"])
    assumptions = _assumptions(data.get("assumptions", {}))
    priorities = _priorities(data.get("priorities", []), {item["id"] for item in members})
    _check_earmark(household)
    norm = {
        "schema": SCHEMA,
        "title": title.strip(),
        "fictional": data.get("fictional") is True,
        "household": household,
        "members": members,
        "assumptions": assumptions,
        "priorities": priorities,
    }
    norm["canonical"] = _canonical(norm)
    norm["input_hash"] = hashlib.sha256(
        json.dumps(norm["canonical"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return norm


def review_confirmation(case: dict, confirmation: Any, result: dict | None = None) -> dict[str, Any]:
    if result is None:
        from .engine import calculate

        result = calculate(case)
    if not isinstance(confirmation, dict):
        return {"valid": False, "reason": "缺少确认记录。", "operator_label": ""}
    label = confirmation.get("operator_label")
    if not isinstance(label, str):
        label = ""
    label = label.strip()
    if not label or len(label) > 20 or _controls(label):
        return {"valid": False, "reason": "请填写 20 字以内的岗位或化名，不要填写客户姓名。", "operator_label": ""}
    if confirmation.get("input_hash") != result["input_hash"]:
        return {"valid": False, "reason": "输入已变化，确认已失效。", "operator_label": label}
    if not result["confirmation"]["eligible"]:
        return {"valid": False, "reason": result["confirmation"]["reason"], "operator_label": label}
    return {"valid": True, "reason": "确认与当前输入一致。", "operator_label": label}


def _controls(text: str) -> bool:
    return any(ord(ch) < 32 for ch in text)


def _household(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaseError(["请填写家庭资料。"])
    unknown = sorted(set(raw) - HOUSE_KEYS)
    if unknown:
        raise CaseError([f"家庭资料有不能识别的字段：{'、'.join(unknown)}。"])
    missing = sorted(HOUSE_KEYS - set(raw))
    if missing:
        raise CaseError([f"家庭资料缺少：{'、'.join(missing)}。"])
    return {
        "living_expense": _money(raw["living_expense"], "家庭年日常支出"),
        "living_includes_education": _tri(raw["living_includes_education"], "日常支出是否已包含教育"),
        "living_includes_mortgage_payment": _tri(raw["living_includes_mortgage_payment"], "日常支出是否已包含房贷月供"),
        "mortgage_balance": _money(raw["mortgage_balance"], "房贷本金"),
        "mortgage_payment_monthly": _money(raw["mortgage_payment_monthly"], "房贷月供"),
        "other_debt": _money(raw["other_debt"], "其他负债本金"),
        "liquid_assets": _money(raw["liquid_assets"], "可变现资产"),
        "liquid_earmarked": _money(raw["liquid_earmarked"], "已指定用于教育的资产"),
    }


def _check_earmark(household: dict[str, Any]) -> None:
    liquid = household["liquid_assets"]
    marked = household["liquid_earmarked"]
    if liquid["yuan"] is None or marked["yuan"] is None:
        return
    if marked["yuan"] > liquid["yuan"]:
        raise CaseError(["已指定用于教育的金额不能大于可变现资产。"])


def _member(raw: Any, index: int) -> dict[str, Any]:
    where = f"第 {index + 1} 位成员"
    if not isinstance(raw, dict):
        raise CaseError([f"{where}的格式不正确。"])
    unknown = sorted(set(raw) - MEMBER_KEYS)
    if unknown:
        raise CaseError([f"{where}有不能识别的字段：{'、'.join(unknown)}。"])
    missing = sorted(MEMBER_KEYS - set(raw))
    if missing:
        raise CaseError([f"{where}缺少：{'、'.join(missing)}。"])
    member_id = raw["id"]
    if not isinstance(member_id, str) or not _member_id(member_id):
        raise CaseError([f"{where}的编号不正确。"])
    role = raw["role"]
    if role not in ROLES:
        raise CaseError([f"{where}的角色不正确。"])
    label = raw["label"]
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > 16 or _controls(label):
        raise CaseError([f"{where}请填写 16 字以内的称呼，不要使用真实姓名。"])
    age = _optional_age(raw.get("age"), f"{where}的年龄")
    return {
        "id": member_id,
        "role": role,
        "label": label.strip(),
        "age": age,
        "annual_income": _money(raw["annual_income"], f"{label.strip()}的年收入"),
        "life": _cover(raw["life"], f"{label.strip()}的身故保障"),
        "critical": _cover(raw["critical"], f"{label.strip()}的重疾保障"),
        "education_annual": _money(raw["education_annual"], f"{label.strip()}的每年教育支出"),
        "medical": _checklist(raw["medical"], MEDICAL_ITEMS, f"{label.strip()}的医疗核对"),
        "accident": _checklist(raw["accident"], ACCIDENT_ITEMS, f"{label.strip()}的意外核对"),
    }


def _member_id(value: str) -> bool:
    if not value or len(value) > 12 or not value[0].isalpha() or not value.islower():
        return False
    return all(ch.islower() or ch.isdigit() for ch in value)


def _money(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaseError([f"{label}的格式不正确。"])
    unknown = sorted(set(raw) - MONEY_KEYS)
    if unknown:
        raise CaseError([f"{label}有不能识别的字段。"])
    status = raw.get("status")
    if status not in STATUSES:
        raise CaseError([f"请重新选择{label}。"])
    if status in ("unknown", "confirmed_absent"):
        return {"status": status, "yuan": None}
    if "amount" not in raw or "unit" not in raw:
        raise CaseError([f"{label}需要填写金额和单位。"])
    unit = raw["unit"]
    if unit not in ("yuan", "wan"):
        raise CaseError([f"{label}的单位只能是元或万元。"])
    amount = _decimal(raw["amount"], label)
    yuan = amount * Decimal(10000) if unit == "wan" else amount
    if yuan < 0:
        raise CaseError([f"{label}不能为负数。"])
    if yuan > Decimal("1000000000000"):
        raise CaseError([f"{label}超出演示可以处理的范围。"])
    return {"status": status, "yuan": fen(yuan)}


def _cover(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaseError([f"{label}的格式不正确。"])
    unknown = sorted(set(raw) - COVER_KEYS)
    if unknown:
        raise CaseError([f"{label}有不能识别的字段。"])
    status = raw.get("status")
    if status not in STATUSES:
        raise CaseError([f"请重新选择{label}。"])
    if status in ("unknown", "confirmed_absent"):
        return {"status": status, "yuan": None, "term": {"status": "unknown", "lifelong": False, "end_age": None}}
    money = _money({"status": status, "amount": raw.get("amount"), "unit": raw.get("unit")}, label)
    term = _term(raw.get("term_end_age"), f"{label}的期限")
    return {"status": status, "yuan": money["yuan"], "term": term}


def _term(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaseError([f"{label}的格式不正确。"])
    unknown = sorted(set(raw) - TERM_KEYS)
    if unknown:
        raise CaseError([f"{label}有不能识别的字段。"])
    status = raw.get("status")
    if status not in ("unknown", "confirmed", "stated_pending"):
        raise CaseError([f"请重新选择{label}。"])
    lifelong = raw.get("lifelong", False)
    if not isinstance(lifelong, bool):
        raise CaseError([f"{label}的期限标记不正确。"])
    if status == "unknown":
        if lifelong or "value" in raw:
            raise CaseError([f"{label}是未知时不要同时填写止期。"])
        return {"status": "unknown", "lifelong": False, "end_age": None}
    if lifelong:
        if "value" in raw:
            raise CaseError([f"{label}请只保留一种期限。"])
        return {"status": status, "lifelong": True, "end_age": None}
    if "value" not in raw:
        raise CaseError([f"{label}需要填写止期年龄。"])
    return {"status": status, "lifelong": False, "end_age": _whole(raw["value"], label, 0, 110)}


def _checklist(raw: Any, items: tuple, label: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise CaseError([f"{label}的格式不正确。"])
    expected = {key for key, _title in items}
    if set(raw) != expected:
        raise CaseError([f"{label}的项目不完整。"])
    out = {}
    for key, title in items:
        status = raw[key]
        if status not in STATUSES:
            raise CaseError([f"请重新选择{label}里的{title}。"])
        out[key] = status
    return out


def _tri(value: Any, label: str) -> str:
    if value not in TRI:
        raise CaseError([f"{label}请选择未知、是或否。"])
    return value


def _optional_age(value: Any, label: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        if value.get("status") == "unknown" or "value" not in value:
            return None
        value = value.get("value")
    return _whole(value, label, 0, 100)


def _whole(value: Any, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or isinstance(value, float):
        raise CaseError([f"{label}需要填写整数。"])
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        raise CaseError([f"{label}需要填写整数。"])
    if value < low or value > high:
        raise CaseError([f"{label}超出可填写范围。"])
    return value


def _decimal(value: Any, label: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise CaseError([f"{label}不是有效金额。"])
    if isinstance(value, float):
        value = format(value, "f")
    try:
        amount = Decimal(str(value).strip())
    except Exception:
        raise CaseError([f"{label}不是有效金额。"]) from None
    if not amount.is_finite():
        raise CaseError([f"{label}不是有效金额。"])
    return amount


def _priorities(raw: Any, member_ids: set[str]) -> list[dict[str, Any]]:
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise CaseError(["优先事项必须是列表。"])
    if len(raw) > 12:
        raise CaseError(["优先事项最多 12 条。"])
    seen = set()
    items = []
    for index, item in enumerate(raw):
        where = f"第 {index + 1} 条优先事项"
        if not isinstance(item, dict):
            raise CaseError([f"{where}的格式不正确。"])
        allowed = {"id", "title", "client_note", "type", "members", "importance", "urgency", "status", "linked_scenarios", "visit_log"}
        unknown = sorted(set(item) - allowed)
        if unknown:
            raise CaseError([f"{where}有不能识别的字段。"])
        pid = item.get("id")
        if not isinstance(pid, str) or not _member_id(pid) or pid in seen:
            raise CaseError([f"{where}的编号不正确或重复。"])
        seen.add(pid)
        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 40 or _controls(title):
            raise CaseError([f"{where}需要 40 字以内的标题。"])
        note = item.get("client_note", "")
        if not isinstance(note, str) or len(note) > 200 or _controls(note):
            raise CaseError([f"{where}的客户说明过长或格式不正确。"])
        kind = item.get("type")
        if kind not in PRIORITY_TYPES:
            raise CaseError([f"{where}的类型不正确。"])
        members = item.get("members", [])
        if not isinstance(members, list) or any(not isinstance(mid, str) or mid not in member_ids for mid in members):
            raise CaseError([f"{where}关联了不存在的成员。"])
        importance = item.get("importance", "未设定")
        urgency = item.get("urgency", "未设定")
        status = item.get("status", "待讨论")
        if importance not in IMPORTANCE or urgency not in URGENCY or status not in PRIORITY_STATUS:
            raise CaseError([f"请重新选择{where}的重要性和时间。"])
        links = item.get("linked_scenarios", [])
        if not isinstance(links, list) or any(link not in SCENARIO_LINKS for link in links):
            raise CaseError([f"{where}关联的测算不正确。"])
        visits = _visits(item.get("visit_log", []), where)
        items.append({
            "id": pid,
            "title": title.strip(),
            "client_note": note.strip(),
            "type": kind,
            "members": list(members),
            "importance": importance,
            "urgency": urgency,
            "status": status,
            "linked_scenarios": list(links),
            "visit_log": visits,
        })
    return items


def _visits(raw: Any, where: str) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise CaseError([f"{where}的复盘记录格式不正确。"])
    if len(raw) > 20:
        raise CaseError([f"{where}的复盘记录过多。"])
    out = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise CaseError([f"{where}的复盘记录格式不正确。"])
        date = entry.get("date", "")
        conclusion = entry.get("conclusion", "")
        change = entry.get("change", "")
        if not isinstance(date, str) or not isinstance(conclusion, str) or not isinstance(change, str):
            raise CaseError([f"{where}的复盘记录格式不正确。"])
        if len(date) > 10 or len(conclusion) > 80 or len(change) > 80 or _controls(date + conclusion + change):
            raise CaseError([f"{where}的复盘记录过长。"])
        out.append({"date": date, "conclusion": conclusion, "change": change})
    return out


def _assumptions(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise CaseError(["假设的格式不正确。"])
    unknown = sorted(set(raw) - ASSUMPTION_KEYS)
    if unknown:
        raise CaseError([f"假设有不能识别的字段：{'、'.join(unknown)}。"])
    merged = dict(DEFAULT_ASSUMPTIONS)
    for key, value in raw.items():
        merged[key] = value
    years = _whole(merged["living_years"], "家庭支出保障年数", 1, 40)
    ratio = _decimal(merged["consumption_ratio"], "身故成员消费占比")
    if ratio < 0 or ratio > Decimal("0.80") or ratio != ratio.quantize(Decimal("0.0001")):
        raise CaseError(["身故成员消费占比需在 0 到 0.80 之间，最多四位小数。"])
    education_end = _whole(merged["education_end_age"], "教育准备到的年龄", 16, 30)
    ci_years = _whole(merged["ci_income_years"], "重疾收入补偿年数", 1, 20)
    treatment = fen(_decimal(merged["ci_treatment_reserve_yuan"], "重疾治疗储备"))
    final_expense = fen(_decimal(merged["final_expense_yuan"], "身故一次性费用"))
    if treatment < 0 or final_expense < 0 or treatment > Decimal("100000000") or final_expense > Decimal("100000000"):
        raise CaseError(["演示储备金额超出可填写范围。"])
    return {
        "living_years": years,
        "consumption_ratio": ratio,
        "education_end_age": education_end,
        "ci_income_years": ci_years,
        "ci_treatment_reserve_yuan": treatment,
        "final_expense_yuan": final_expense,
        "used_defaults": sorted(ASSUMPTION_KEYS - set(raw)),
    }


def family_title(members: list[dict[str, Any]]) -> str:
    """用年龄和家庭结构写成一句标题。信息不够时用未命名家庭案例。"""
    if not members:
        return "未命名家庭案例"
    self_member = next((item for item in members if item.get("role") == "self"), members[0])
    age = self_member.get("age")
    age_text = f"{age}岁" if isinstance(age, int) else ""
    has_spouse = any(item.get("role") == "spouse" for item in members)
    children = [item for item in members if item.get("role") == "child" or (isinstance(item.get("age"), int) and item.get("age") < 18 and item.get("role") not in ("self", "spouse"))]
    who = _title_person(self_member)
    child_count = len(children)
    if has_spouse and child_count == 1 and age_text and who:
        return f"{age_text}{who}一家三口保障测算"
    if has_spouse and child_count == 2 and age_text:
        return f"{age_text}夫妻与两个孩子的家庭保障测算"
    if has_spouse and child_count > 2 and age_text:
        return f"{age_text}夫妻与{child_count}个孩子的家庭保障测算"
    if has_spouse and child_count == 1 and age_text:
        return f"{age_text}夫妻与一个孩子的家庭保障测算"
    if has_spouse and child_count == 0 and age_text:
        return f"{age_text}夫妻的家庭保障测算"
    if not has_spouse and child_count == 1 and age_text:
        kid = "女儿" if "女" in str(children[0].get("label") or "") else "孩子"
        person = who or "家人"
        return f"{age_text}{person}与{kid}的家庭保障测算"
    if age_text and who and child_count == 0 and not has_spouse:
        return f"{age_text}{who}的家庭保障测算"
    if age_text:
        return f"{age_text}家庭保障测算"
    return "未命名家庭案例"


def _title_person(member: dict[str, Any]) -> str:
    label = str(member.get("label") or "")
    if any(word in label for word in ("女", "太太", "老婆", "妈", "妻")):
        return "女士"
    if any(word in label for word in ("男", "先生", "老公", "丈夫")):
        return "男士"
    return ""


def _canonical(norm: dict[str, Any]) -> dict[str, Any]:
    def money(field: dict[str, Any]) -> dict[str, Any]:
        if field["yuan"] is None:
            return {"status": field["status"]}
        return {"status": field["status"], "yuan": yuan_str(field["yuan"])}

    def cover(field: dict[str, Any]) -> dict[str, Any]:
        out = money(field)
        term = field["term"]
        if field["status"] in ("unknown", "confirmed_absent"):
            return out
        if term["lifelong"]:
            out["term"] = {"status": term["status"], "lifelong": True}
        elif term["end_age"] is None:
            out["term"] = {"status": term["status"]}
        else:
            out["term"] = {"status": term["status"], "end_age": term["end_age"]}
        return out

    assumptions = norm["assumptions"]
    return {
        "schema": SCHEMA,
        "rule_version": RULE_VERSION,
        "assumption_version": ASSUMPTION_VERSION,
        "title": norm["title"],
        "fictional": norm["fictional"] is True,
        "household": {
            "living_expense": money(norm["household"]["living_expense"]),
            "living_includes_education": norm["household"]["living_includes_education"],
            "living_includes_mortgage_payment": norm["household"]["living_includes_mortgage_payment"],
            "mortgage_balance": money(norm["household"]["mortgage_balance"]),
            "mortgage_payment_monthly": money(norm["household"]["mortgage_payment_monthly"]),
            "other_debt": money(norm["household"]["other_debt"]),
            "liquid_assets": money(norm["household"]["liquid_assets"]),
            "liquid_earmarked": money(norm["household"]["liquid_earmarked"]),
        },
        "members": [
            {
                "id": item["id"],
                "role": item["role"],
                "label": item["label"],
                "age": item["age"],
                "annual_income": money(item["annual_income"]),
                "life": cover(item["life"]),
                "critical": cover(item["critical"]),
                "education_annual": money(item["education_annual"]),
                "medical": item["medical"],
                "accident": item["accident"],
            }
            for item in norm["members"]
        ],
        "assumptions": {
            "living_years": assumptions["living_years"],
            "consumption_ratio": f"{assumptions['consumption_ratio']:.4f}",
            "education_end_age": assumptions["education_end_age"],
            "ci_income_years": assumptions["ci_income_years"],
            "ci_treatment_reserve_yuan": yuan_str(assumptions["ci_treatment_reserve_yuan"]),
            "final_expense_yuan": yuan_str(assumptions["final_expense_yuan"]),
        },
        "priorities": norm["priorities"],
    }
