"""Collect a family portrait. Missing fields stay missing until the user answers."""

from __future__ import annotations

import copy
import re

REQUIRED_QUESTIONS = [
    (
        "household_income",
        "家庭税前年收入是多少？请用一个数字，例如「家庭年收入40万」。",
    ),
    (
        "members",
        "请列出家庭成员的角色、年龄、性别和个人年收入。例如：丈夫35岁男，年收入25万；妻子33岁女，年收入15万；女儿8岁。",
    ),
    (
        "debts",
        "房贷和其他负债还剩多少？可变现存款也可以一起说。没有负债请回复「没有负债」。",
    ),
    (
        "existing",
        "现在已有的定期寿险、重疾险、百万医疗、意外险各是多少？没有请回复「没有保障」。",
    ),
]


def empty_profile() -> dict:
    return {
        "household_income": None,
        "members": [],
        "mortgage": None,
        "other_debt": 0,
        "liquid_assets": 0,
        "debts_known": False,
        "existing_known": False,
    }


def sample_family() -> dict:
    """Fictional three-person household. No real names."""
    return {
        "household_income": 400_000,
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
    if not profile.get("household_income"):
        return REQUIRED_QUESTIONS[0][1]
    if not _members_ready(profile.get("members") or []):
        return REQUIRED_QUESTIONS[1][1]
    if not profile.get("debts_known"):
        return REQUIRED_QUESTIONS[2][1]
    if not profile.get("existing_known"):
        return REQUIRED_QUESTIONS[3][1]
    return None


def _members_ready(members: list[dict]) -> bool:
    adults = [
        item
        for item in members
        if item.get("role") != "子女" and item.get("age") is not None and item.get("gender") in {"男", "女"}
    ]
    return len(adults) >= 1


def merge_utterance(profile: dict, text: str) -> dict:
    """Fill only the fields the utterance actually states. Never invent numbers."""
    updated = copy.deepcopy(profile)
    income = _find_money(text, ("家庭年收入", "家庭税前年收入", "年收入", "收入"))
    if income and "家庭" in text or (income and updated.get("household_income") is None and "年收入" in text and "个人" not in text):
        if "家庭" in text or text.strip().startswith("年收入") or "家庭年收入" in text:
            updated["household_income"] = income

    members = _parse_members(text)
    if members:
        updated["members"] = _merge_members(updated.get("members") or [], members)
        incomes = [int(item.get("annual_income") or 0) for item in updated["members"]]
        if updated.get("household_income") is None and sum(incomes) > 0:
            updated["household_income"] = sum(incomes)

    if re.search(r"没有负债|无负债|负债为0|房贷0|没有房贷", text):
        updated["mortgage"] = 0
        updated["other_debt"] = 0
        updated["debts_known"] = True
    mortgage = _find_money(text, ("房贷", "房贷余额", "贷款余额"))
    if mortgage is not None:
        updated["mortgage"] = mortgage
        updated["debts_known"] = True
    assets = _find_money(text, ("存款", "可变现", "流动资产"))
    if assets is not None:
        updated["liquid_assets"] = assets
        updated["debts_known"] = True

    if re.search(r"没有保障|无保障|都没有保险|没有任何保险|都没有买", text):
        for member in updated.get("members") or []:
            member["existing_life"] = 0
            member["existing_ci"] = 0
            member["existing_accident"] = 0
            member["existing_medical"] = False
        updated["existing_known"] = True
    if re.search(r"已有|买了|配置了", text) and re.search(r"寿险|重疾|医疗|意外", text):
        updated["existing_known"] = True
        _apply_existing(updated, text)
    return updated


def _merge_members(old: list[dict], new: list[dict]) -> list[dict]:
    by_role = {item["role"]: item for item in old}
    for item in new:
        current = by_role.get(item["role"], {})
        current.update({key: value for key, value in item.items() if value is not None})
        by_role[item["role"]] = current
    order = ["丈夫", "妻子", "子女"]
    return [by_role[role] for role in order if role in by_role]


def _parse_members(text: str) -> list[dict]:
    found = []
    patterns = [
        ("丈夫", r"丈夫\s*(\d+)\s*岁\s*(男|女)(?:[^，。；]{0,12}?收入\s*(\d+(?:\.\d+)?)\s*万)?"),
        ("妻子", r"妻子\s*(\d+)\s*岁\s*(男|女)(?:[^，。；]{0,12}?收入\s*(\d+(?:\.\d+)?)\s*万)?"),
        ("子女", r"(?:女儿|儿子|孩子|子女)\s*(\d+)\s*岁\s*(男|女)?"),
    ]
    for role, pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        gender = match.group(2) if role != "子女" else (match.group(2) or "女")
        income = 0
        if role != "子女" and match.group(3):
            income = int(Decimal_wan(match.group(3)))
        found.append(
            {
                "role": role,
                "age": int(match.group(1)),
                "gender": gender,
                "annual_income": income,
            }
        )
    return found


def _apply_existing(profile: dict, text: str) -> None:
    life = _find_money(text, ("定期寿险", "寿险保额", "寿险"))
    critical = _find_money(text, ("重疾险", "重疾保额", "重疾"))
    accident = _find_money(text, ("意外险", "意外保额", "意外"))
    medical = bool(re.search(r"有医疗|有百万医疗|已有医疗", text))
    for member in profile.get("members") or []:
        if member["role"] == "子女":
            continue
        if life is not None and member["role"] == "丈夫":
            member["existing_life"] = life
        if critical is not None and member["role"] == "丈夫":
            member["existing_ci"] = critical
        if accident is not None and member["role"] == "丈夫":
            member["existing_accident"] = accident
        if medical:
            member["existing_medical"] = True


def _find_money(text: str, labels: tuple[str, ...]) -> int | None:
    for label in labels:
        match = re.search(rf"{label}\s*(\d+(?:\.\d+)?)\s*万", text)
        if match:
            return int(Decimal_wan(match.group(1)))
    return None


def Decimal_wan(number: str) -> int:
    from decimal import Decimal, ROUND_HALF_UP

    return int((Decimal(number) * Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
