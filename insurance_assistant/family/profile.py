"""Collect a family portrait from free text. Missing fields stay missing."""

from __future__ import annotations

import copy
import re

CHILD_ROLES = {"子女", "儿子", "女儿", "孩子"}
_ROLE_ORDER = ["本人", "丈夫", "妻子", "儿子", "女儿", "孩子", "子女"]
_COVER_RE = re.compile(
    r"百万医疗险|百万医疗|医疗险|医疗|定期寿险|定期寿|定寿|重疾险|重疾|大病险|大病|意外险|意外|寿险"
)
_MEMBER_RE = re.compile(r"本人|(?<![帮给])我(?![们家])|丈夫|老公|先生|妻子|老婆|太太|儿子|女儿|孩子|子女")
_KIND_LABEL = {"medical": "医疗", "ci": "重疾", "life": "定寿", "accident": "意外"}
_KIND_FIELD = {"ci": "existing_ci", "life": "existing_life", "accident": "existing_accident"}


def is_child_member(member: dict) -> bool:
    if member.get("is_child"):
        return True
    role = str(member.get("role") or "")
    return role in CHILD_ROLES or role.startswith("子女")


def empty_profile() -> dict:
    return {
        "household_income": None,
        "household_source": None,
        "members": [],
        "mortgage": None,
        "other_debt": 0,
        "liquid_assets": 0,
        "debts_known": False,
        "existing_known": False,
        "social_security": None,
        "annual_budget": None,
        "notes": [],
        "stored_hits": [],
    }


def sample_family() -> dict:
    """Fictional three-person household. No real names."""
    return {
        "household_income": 400_000,
        "household_source": "stated",
        "members": [
            {
                "role": "丈夫",
                "age": 35,
                "gender": "男",
                "annual_income": 250_000,
                "existing_life": 0,
                "existing_ci": 0,
                "existing_accident": 0,
                "existing_medical": False,
            },
            {
                "role": "妻子",
                "age": 33,
                "gender": "女",
                "annual_income": 150_000,
                "existing_life": 0,
                "existing_ci": 0,
                "existing_accident": 0,
                "existing_medical": False,
            },
            {
                "role": "子女",
                "age": 8,
                "gender": "女",
                "annual_income": 0,
                "existing_life": 0,
                "existing_ci": 0,
                "existing_accident": 0,
                "existing_medical": False,
            },
        ],
        "mortgage": 1_500_000,
        "other_debt": 0,
        "liquid_assets": 200_000,
        "debts_known": True,
        "existing_known": True,
        "sample": True,
        "label": "虚构三口之家示例",
    }


def missing_question(profile: dict) -> str | None:
    """One sentence listing only the holes. Do not repeat fields already filled."""
    gaps: list[str] = []
    members = profile.get("members") or []
    if not members:
        gaps.append("至少一位成年人的年龄")
    else:
        for member in members:
            if member.get("age") is None:
                gaps.append(f"{member['role']}的年龄")
    if not profile.get("household_income"):
        gaps.append("家庭年收入或个人年收入")
    if not profile.get("debts_known"):
        gaps.append("房贷或其他负债（没有请说「没有负债」）")
    if not profile.get("existing_known"):
        gaps.append("已有的百万医疗、重疾、定寿和意外（没有请说「没有保障」）")
    for member in members:
        pending = member.get("coverage_pending") or {}
        for kind, label in _KIND_LABEL.items():
            if pending.get(kind):
                gaps.append(f"{member['role']}的{label}保额是多少万")
    if not gaps:
        return None
    return "还缺这些：" + "；".join(gaps) + "。"


def merge_utterance(profile: dict, text: str) -> dict:
    """Fill only the fields the utterance actually states. Never invent amounts."""
    updated = copy.deepcopy(profile or empty_profile())
    if not (text or "").strip():
        return updated
    updated.setdefault("stored_hits", [])
    updated.setdefault("members", [])

    mentions = _parse_member_mentions(text)
    if mentions:
        updated["members"] = _merge_members(updated.get("members") or [], mentions)

    household = _find_money(text, ("家庭年收入", "家庭税前年收入"))
    if household is not None:
        updated["household_income"] = household
        updated["household_source"] = "stated"

    if re.search(r"没有负债|无负债|负债为0|房贷0|没有房贷|房贷已还清|房贷还清", text):
        updated["mortgage"] = 0
        updated["other_debt"] = 0
        updated["debts_known"] = True
    mortgage = _find_money(text, ("房贷余额", "房贷"))
    if mortgage is not None:
        updated["mortgage"] = mortgage
        updated["debts_known"] = True
    other = _find_money(text, ("其他负债", "其它负债", "消费贷", "信用贷", "负债"))
    if other is not None and not re.search(r"没有负债|无负债", text):
        updated["other_debt"] = other
        updated["debts_known"] = True
    assets = _find_money(text, ("存款", "可变现", "流动资产"))
    if assets is not None:
        updated["liquid_assets"] = assets

    budget = _find_budget(text)
    if budget is not None:
        updated["annual_budget"] = budget
    if re.search(r"没有社保|无社保|没社保", text):
        updated["social_security"] = False
    elif re.search(r"有社保|有医保|职工医保|城乡医保", text):
        updated["social_security"] = True

    if re.search(r"没有保障|无保障|都没有保险|没有任何保险|都没有买|什么都没买", text):
        _zero_coverage(updated)
        updated["existing_known"] = True
        updated["stored_hits"] = []
    hits = _parse_coverage_hits(text, mentions)
    if hits:
        updated["existing_known"] = True
        _store_or_apply(updated, hits)
    elif updated.get("stored_hits") and updated.get("members"):
        _store_or_apply(updated, [])

    _default_missing_genders(updated)
    _settle_income(updated)
    _refresh_notes(updated)
    return updated


def _zero_coverage(profile: dict) -> None:
    for member in profile.get("members") or []:
        _ensure_coverage_slots(member)
        member["existing_life"] = 0
        member["existing_ci"] = 0
        member["existing_accident"] = 0
        member["existing_medical"] = False
        for kind in member["coverage_stated"]:
            member["coverage_stated"][kind] = True
            member["coverage_pending"][kind] = False


def _parse_member_mentions(text: str) -> list[dict]:
    found = list(_MEMBER_RE.finditer(text))
    mentions = []
    for index, match in enumerate(found):
        token = match.group(0)
        end = found[index + 1].start() if index + 1 < len(found) else len(text)
        body = text[match.end() : end]
        role, is_child, implied = _role_of(token)
        age_match = re.search(r"(\d+)\s*岁", body)
        gender_match = re.search(r"[男女]", body)
        income = _personal_income(body)
        item = {
            "role": role,
            "is_child": is_child,
            "implied_gender": implied,
            "token_at": match.start(),
        }
        if age_match:
            item["age"] = int(age_match.group(1))
        if gender_match:
            item["gender"] = gender_match.group(0)
        if income is not None:
            item["annual_income"] = income
            item["income_stated"] = True
        mentions.append(item)
    return mentions


def _role_of(token: str) -> tuple[str, bool, str | None]:
    if token in {"我", "本人"}:
        return "本人", False, None
    if token in {"丈夫", "老公", "先生"}:
        return "丈夫", False, "男"
    if token in {"妻子", "老婆", "太太"}:
        return "妻子", False, "女"
    if token == "儿子":
        return "儿子", True, "男"
    if token == "女儿":
        return "女儿", True, "女"
    return "孩子" if token == "孩子" else "子女", True, None


def _personal_income(body: str) -> int | None:
    masked = re.sub(r"家庭(?:税前)?年收入", "家庭总额", body)
    match = re.search(r"(?:年收入|收入)\s*(\d+(?:\.\d+)?)\s*万", masked)
    if not match:
        return None
    return Decimal_wan(match.group(1))


def _merge_members(old: list[dict], mentions: list[dict]) -> list[dict]:
    by_role = {item["role"]: item for item in old}
    for item in mentions:
        role = item["role"]
        current = by_role.get(role)
        if current is None:
            current = _blank_member(role, item["is_child"], item.get("implied_gender"))
            by_role[role] = current
        current["is_child"] = item["is_child"]
        if item.get("implied_gender"):
            current["implied_gender"] = item["implied_gender"]
        if "age" in item:
            current["age"] = item["age"]
        if "gender" in item:
            current["gender"] = item["gender"]
            current["gender_assumed"] = False
        if item.get("income_stated"):
            current["annual_income"] = item["annual_income"]
            current["income_stated"] = True
            current["income_apportioned"] = False
    return _ordered(list(by_role.values()))


def _blank_member(role: str, is_child: bool, implied: str | None) -> dict:
    return {
        "role": role,
        "is_child": is_child,
        "implied_gender": implied,
        "age": None,
        "gender": None,
        "gender_assumed": False,
        "annual_income": 0,
        "income_stated": False,
        "income_apportioned": False,
        "existing_life": 0,
        "existing_ci": 0,
        "existing_accident": 0,
        "existing_medical": False,
        "coverage_stated": {kind: False for kind in _KIND_LABEL},
        "coverage_pending": {kind: False for kind in _KIND_LABEL},
    }


def _ensure_coverage_slots(member: dict) -> None:
    member.setdefault("coverage_stated", {kind: False for kind in _KIND_LABEL})
    member.setdefault("coverage_pending", {kind: False for kind in _KIND_LABEL})
    for kind in _KIND_LABEL:
        member["coverage_stated"].setdefault(kind, False)
        member["coverage_pending"].setdefault(kind, False)


def _ordered(members: list[dict]) -> list[dict]:
    def key(member: dict) -> tuple[int, str]:
        role = member["role"]
        if role in _ROLE_ORDER:
            return (_ROLE_ORDER.index(role), role)
        return (len(_ROLE_ORDER), role)

    return sorted(members, key=key)


def _parse_coverage_hits(text: str, mentions: list[dict]) -> list[dict]:
    hits = []
    for match in _COVER_RE.finditer(text):
        clause_start, clause_end = _clause_bounds(text, match.start())
        clause = text[clause_start:clause_end]
        local = match.start() - clause_start
        amount = _amount_near(text, match.end(), match.start())
        hits.append(
            {
                "kind": _cover_kind(match.group(0)),
                "amount": amount,
                "negative": _is_negative(clause, local),
                "target": _target_role(clause, clause_start, mentions),
            }
        )
    return hits


def _cover_kind(token: str) -> str:
    if "医疗" in token:
        return "medical"
    if "重疾" in token or "大病" in token:
        return "ci"
    if "意外" in token:
        return "accident"
    return "life"


def _amount_near(text: str, end: int, start: int) -> int | None:
    after = re.search(r"(?:保额)?\s*(\d+(?:\.\d+)?)\s*万", text[end : end + 12])
    if after:
        return Decimal_wan(after.group(1))
    before = re.search(r"(\d+(?:\.\d+)?)\s*万\s*$", text[max(0, start - 8) : start])
    if before:
        return Decimal_wan(before.group(1))
    return None


def _clause_bounds(text: str, index: int) -> tuple[int, int]:
    prev = max(text.rfind(char, 0, index) for char in "，。；;\n")
    start = 0 if prev < 0 else prev + 1
    nxt = [text.find(char, index) for char in "，。；;\n"]
    nxt = [pos for pos in nxt if pos >= 0]
    end = min(nxt) if nxt else len(text)
    return start, end


def _is_negative(clause: str, local: int) -> bool:
    prefix = clause[:local]
    if re.search(r"(没有|没买|未买|未配置|无|不买|不想|还没)\s*$", prefix):
        return True
    if re.search(r"已经|已有|买了|配置了", clause):
        return False
    negation = re.search(r"没有|没买|未买|无", clause)
    if not negation or negation.start() >= local:
        return False
    between = clause[negation.end() : local]
    allowed = r"(?:[\s和与、及还有的]|百万医疗险|百万医疗|医疗险|医疗|定期寿险|定期寿|定寿|寿险|重疾险|重疾|大病险|大病|意外险|意外)*"
    return re.fullmatch(allowed, between) is not None


def _target_role(clause: str, clause_start: int, mentions: list[dict]) -> str | None:
    if re.search(r"我们|全家|家里人|都买了|都有|均已", clause):
        return "all"
    inside = [item for item in mentions if clause_start <= item["token_at"] < clause_start + len(clause)]
    if inside:
        return inside[-1]["role"]
    # 「没有医疗和意外」一类整句否定，不挂到上一句的某一个人。
    if re.search(r"没有|没买|未买", clause) and not re.search(r"\d", clause):
        return "all"
    prior = [item for item in mentions if item["token_at"] < clause_start]
    if prior:
        return prior[-1]["role"]
    return None


def _store_or_apply(profile: dict, hits: list[dict]) -> None:
    pending = list(profile.get("stored_hits") or [])
    pending.extend(hits)
    still = []
    members = profile.get("members") or []
    for hit in pending:
        applied = _apply_hit(profile, hit)
        if not applied:
            still.append(hit)
    profile["stored_hits"] = still if not members else []
    if members and still:
        primary = _primary_adult(members)
        if primary is not None:
            for hit in still:
                forced = dict(hit)
                forced["target"] = primary["role"] if hit.get("target") in (None, "all") else hit["target"]
                if forced["target"] == "all":
                    for member in members:
                        _write_hit(profile, member, forced)
                elif any(member["role"] == forced["target"] for member in members):
                    _apply_hit(profile, forced)
            profile["stored_hits"] = []


def _apply_hit(profile: dict, hit: dict) -> bool:
    members = profile.get("members") or []
    if not members:
        return False
    if hit.get("target") == "all":
        for member in members:
            _write_hit(profile, member, hit)
        return True
    if hit.get("target") is None:
        return False
    member = next((item for item in members if item["role"] == hit["target"]), None)
    if member is None:
        return False
    _write_hit(profile, member, hit)
    return True


def _write_hit(profile: dict, member: dict, hit: dict) -> None:
    _ensure_coverage_slots(member)
    kind = hit["kind"]
    if kind == "medical":
        member["existing_medical"] = not hit["negative"]
        member["coverage_stated"]["medical"] = True
        member["coverage_pending"]["medical"] = False
        return
    field = _KIND_FIELD[kind]
    if hit["negative"]:
        member[field] = 0
        member["coverage_stated"][kind] = True
        member["coverage_pending"][kind] = False
        return
    if hit["amount"] is None:
        member["coverage_pending"][kind] = True
        member["coverage_stated"][kind] = False
        return
    member[field] = hit["amount"]
    member["coverage_stated"][kind] = True
    member["coverage_pending"][kind] = False


def _primary_adult(members: list[dict]) -> dict | None:
    adults = [item for item in members if not is_child_member(item)]
    for role in ("本人", "丈夫", "妻子"):
        for member in adults:
            if member["role"] == role:
                return member
    return adults[0] if adults else (members[0] if members else None)


def _default_missing_genders(profile: dict) -> None:
    for member in profile.get("members") or []:
        if member.get("age") is None:
            continue
        if member.get("gender") in {"男", "女"} and not member.get("gender_assumed"):
            continue
        if member.get("gender") in {"男", "女"} and member.get("gender_assumed"):
            continue
        implied = member.get("implied_gender")
        if implied in {"男", "女"}:
            member["gender"] = implied
            member["gender_assumed"] = False
            continue
        member["gender"] = "女"
        member["gender_assumed"] = True


def _settle_income(profile: dict) -> None:
    adults = [item for item in profile.get("members") or [] if not is_child_member(item) and item.get("age") is not None]
    for member in adults:
        # Incomes already on the portrait (including the sample family) count as stated.
        if int(member.get("annual_income") or 0) > 0 and not member.get("income_apportioned"):
            member["income_stated"] = True
    stated = [item for item in adults if item.get("income_stated")]
    stated_total = sum(int(item.get("annual_income") or 0) for item in stated)
    source = profile.get("household_source")
    if source != "stated" and stated_total > 0:
        profile["household_income"] = stated_total
        profile["household_source"] = "sum"
        source = "sum"
    household = profile.get("household_income")
    note = ""
    if source == "sum" and stated:
        parts = "、".join(f"{item['role']}{_wan(int(item['annual_income']))}" for item in stated)
        note = f"没有单说家庭年收入，按{parts}相加，合计{_wan(int(household or 0))}。"
    elif source == "stated" and household and stated:
        remainder = int(household) - stated_total
        unstated = [item for item in adults if not item.get("income_stated")]
        if remainder > 0 and len(unstated) == 1:
            unstated[0]["annual_income"] = remainder
            unstated[0]["income_apportioned"] = True
            note = (
                f"家庭年收入{_wan(int(household))}，已说明的个人年收入合计{_wan(stated_total)}，"
                f"差额{_wan(remainder)}记在{unstated[0]['role']}名下。"
            )
        elif remainder > 0 and not unstated:
            note = (
                f"家庭年收入{_wan(int(household))}，已说明的个人年收入合计{_wan(stated_total)}，"
                f"差额{_wan(remainder)}没有对应到具体成员，不记入个人保额倍数。"
                "生活费和保费预算仍按家庭年收入。"
            )
        elif remainder < 0:
            note = "已说明的个人年收入合计高于家庭年收入。保额倍数按个人年收入，生活费按家庭年收入。"
        else:
            note = ""
    elif source == "stated" and household and adults and not stated:
        share = int(household) // len(adults)
        leftover = int(household) - share * len(adults)
        for index, member in enumerate(adults):
            member["annual_income"] = share + (leftover if index == 0 else 0)
            member["income_stated"] = False
            member["income_apportioned"] = True
        if len(adults) == 1:
            note = f"只给了家庭年收入，且只提到{adults[0]['role']}，全部{_wan(int(household))}记在{adults[0]['role']}名下。"
        else:
            note = f"只给了家庭年收入{_wan(int(household))}，没有个人年收入，按{len(adults)}位成年人平均分，并在这里说明。"
    profile["income_note"] = note
    if profile.get("existing_known"):
        unstated = []
        for member in profile.get("members") or []:
            _ensure_coverage_slots(member)
            for kind, label in _KIND_LABEL.items():
                if not member["coverage_stated"].get(kind) and not member["coverage_pending"].get(kind):
                    if label not in unstated:
                        unstated.append(label)
        profile["coverage_note"] = (
            "没有写到某人名下的险种，按这个人目前没有保额计算。" if unstated else ""
        )
    else:
        profile["coverage_note"] = ""


def _refresh_notes(profile: dict) -> None:
    notes: list[str] = []
    assumed = [item["role"] for item in profile.get("members") or [] if item.get("gender_assumed")]
    if assumed:
        names = "、".join(assumed)
        notes.append(f"{names}没有写性别，这次按女性费率测算。要改成男性，直接回复「本人男」或「孩子男」。")
    if profile.get("income_note"):
        notes.append(profile["income_note"])
    if profile.get("coverage_note"):
        notes.append(profile["coverage_note"])
    if profile.get("social_security") is True:
        notes.append("已记下有社保。演示规则仍只按有没有百万医疗判断医疗缺口，社保不抵扣保额。")
    elif profile.get("social_security") is False:
        notes.append("已记下没有社保。医疗缺口仍按有没有百万医疗计算。")
    if profile.get("annual_budget"):
        notes.append(f"年预算按口述的{_wan(int(profile['annual_budget']))}，不用家庭年收入的10%。")
    profile["notes"] = notes


def _find_budget(text: str) -> int | None:
    match = re.search(r"(?:每年预算|年预算|年度保费预算|保费预算)\s*(\d+(?:\.\d+)?)\s*(万元|万|元)?", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2) or ""
    if unit in {"万", "万元"}:
        return Decimal_wan(match.group(1))
    if unit == "元" or number >= 100:
        return int(round(number))
    return Decimal_wan(match.group(1))


def _find_money(text: str, labels: tuple[str, ...]) -> int | None:
    for label in labels:
        match = re.search(rf"{label}(?:余额|还剩|还有)?\s*(\d+(?:\.\d+)?)\s*万", text)
        if match:
            return Decimal_wan(match.group(1))
    return None


def _wan(amount: int) -> str:
    if amount % 10_000 == 0:
        return f"{amount // 10_000}万"
    if abs(amount) < 10_000:
        return f"{amount}元"
    return f"{amount / 10_000:.2f}万"


def Decimal_wan(number: str) -> int:
    from decimal import Decimal, ROUND_HALF_UP

    return int((Decimal(number) * Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
