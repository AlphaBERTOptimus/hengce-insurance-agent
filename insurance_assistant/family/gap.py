"""Deterministic protection-gap rules.

Every figure in a plan comes from this module. Dialogue code may only
render these integers and the assumption text stored next to them.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from .profile import is_child_member

DISCOUNT_RATE = Decimal("0.03")
INCOME_REPLACEMENT = Decimal("0.70")
RETIRE_AGE = 60
EDUCATION_AGE = 22
EDUCATION_PER_YEAR = 20_000
LIVING_YEARS_WITHOUT_CHILD = 10
CI_INCOME_YEARS = 5
CI_TREATMENT_RESERVE = 300_000
CHILD_CI = 300_000
CHILD_ACCIDENT = 200_000
MEDICAL_SUM = 2_000_000

ASSUMPTIONS = [
    "双十原则：有收入成员的定期寿险建议保额 = 个人年收入 × 10；全家年度保费预算上限 = 家庭年收入 × 10%。重疾按个人年收入 × 5，意外按个人年收入 × 5。这是演示规则，不是监管公式。",
    "生命价值法：有收入成员按税前个人年收入的 70% 作为可替代收入，折现到 60 岁，折现率 3%。重疾取生命价值的 30% 与「5 年收入」中的较低者。意外取生命价值的 50%。子女没有个人收入，生命价值记为 0。",
    "遗属需求法：缺口 = 房贷及其他负债 + 子女教育金（每年 2 万元储备至 22 岁，不折现）+ 家庭生活费现值（家庭年收入的 70%，一直准备到最小子女 22 岁；没有子女则按 10 年）− 可变现资产 − 已有定期寿险。结果按收入占比分到有收入的成员。重疾另计治疗储备 30 万元 + 3 年个人收入。",
    "医疗险不按收入倍数估算。三种口径都使用同一条演示规则：没有百万医疗的成员，建议一年期医疗保额 200 万元。",
    "子女不配置定期寿险。重疾演示保额 30 万元，意外演示保额 20 万元。",
    "建议保额取三种口径的中位数，再向上取整到 10 万元。已有保额从建议值中扣除，不为负。",
    "示例费率按年龄和性别查表，标注为示例费率，不是报价。测算结果只给持牌中介顾问核对，不向客户收费，也不计算佣金。",
]


def yuan(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def annuity_factor(years: int, rate: Decimal = DISCOUNT_RATE) -> Decimal:
    if years <= 0:
        return Decimal(0)
    return (Decimal(1) - (Decimal(1) + rate) ** Decimal(-years)) / rate


def round_up_100k(amount: int) -> int:
    """向上取整到 10 万。小于等于 0 返回 0。与 local-test 侧同一公式。"""
    if amount <= 0:
        return 0
    return -(-int(amount) // 100_000) * 100_000


def _round_coverage(amount: int) -> int:
    return round_up_100k(amount)


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def calculate_gap(profile: dict, *, market: str = "cn") -> dict:
    """Return integer-only gaps. `profile` is the normalized family portrait.

    `market="cn"` keeps the original constants. Hong Kong uses a separate
    parameter set and does not change the mainland figures.
    """
    if market == "hk":
        from .hk import HK_ASSUMPTIONS, HK_CHILD_ACCIDENT, HK_CHILD_CI, HK_CI_TREATMENT, HK_EDUCATION_PER_YEAR, HK_MEDICAL_SUM

        education_per_year = HK_EDUCATION_PER_YEAR
        child_ci = HK_CHILD_CI
        child_accident = HK_CHILD_ACCIDENT
        medical_sum = HK_MEDICAL_SUM
        ci_treatment = HK_CI_TREATMENT
        assumptions = HK_ASSUMPTIONS
    else:
        education_per_year = EDUCATION_PER_YEAR
        child_ci = CHILD_CI
        child_accident = CHILD_ACCIDENT
        medical_sum = MEDICAL_SUM
        ci_treatment = CI_TREATMENT_RESERVE
        assumptions = ASSUMPTIONS
    members = profile["members"]
    household_income = int(profile["household_income"])
    mortgage = int(profile.get("mortgage") or 0)
    other_debt = int(profile.get("other_debt") or 0)
    liquid_assets = int(profile.get("liquid_assets") or 0)
    children = [item for item in members if is_child_member(item)]
    earners = [
        item
        for item in members
        if int(item.get("annual_income") or 0) > 0 and not is_child_member(item)
    ]
    if not earners:
        earners = [item for item in members if not is_child_member(item)] or members[:1]
    income_total = sum(int(item.get("annual_income") or 0) for item in earners) or household_income

    youngest = min((int(item["age"]) for item in children), default=None)
    living_years = (
        max(0, EDUCATION_AGE - youngest) if youngest is not None else LIVING_YEARS_WITHOUT_CHILD
    )
    education = sum(
        education_per_year * max(0, EDUCATION_AGE - int(child["age"])) for child in children
    )
    living_pv = yuan(Decimal(household_income) * INCOME_REPLACEMENT * annuity_factor(living_years))
    existing_life_total = sum(int(item.get("existing_life") or 0) for item in members)
    survivor_pool = max(
        0,
        mortgage + other_debt + education + living_pv - liquid_assets - existing_life_total,
    )

    raw_shares = []
    for member in earners:
        income = int(member.get("annual_income") or 0)
        share = Decimal(income) / Decimal(income_total) if income and income_total else Decimal(0)
        raw_shares.append(yuan(Decimal(survivor_pool) * share))
    if raw_shares:
        raw_shares[0] += survivor_pool - sum(raw_shares)
    share_by_role = {member["role"]: amount for member, amount in zip(earners, raw_shares)}

    people = []
    for member in members:
        income = int(member.get("annual_income") or 0)
        age = int(member["age"])
        years = max(0, RETIRE_AGE - age) if income else 0
        hlv = yuan(Decimal(income) * INCOME_REPLACEMENT * annuity_factor(years)) if income else 0
        share = Decimal(income) / Decimal(income_total) if income and income_total else Decimal(0)
        survivor_life = share_by_role.get(member["role"], 0)
        existing_life = int(member.get("existing_life") or 0)
        existing_ci = int(member.get("existing_ci") or 0)
        existing_accident = int(member.get("existing_accident") or 0)
        has_medical = bool(member.get("existing_medical"))
        if is_child_member(member):
            methods = {
                "double_ten": {
                    "term_life": 0,
                    "critical": _gap(child_ci, existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(child_accident, existing_accident),
                },
                "human_life": {
                    "term_life": 0,
                    "critical": _gap(child_ci, existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(child_accident, existing_accident),
                },
                "survivor": {
                    "term_life": 0,
                    "critical": _gap(child_ci, existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(child_accident, existing_accident),
                },
            }
        else:
            methods = {
                "double_ten": {
                    "term_life": _gap(income * 10, existing_life),
                    "critical": _gap(income * CI_INCOME_YEARS, existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(income * CI_INCOME_YEARS, existing_accident),
                },
                "human_life": {
                    "term_life": _gap(hlv, existing_life),
                    "critical": _gap(min(yuan(Decimal(hlv) * Decimal("0.3")), income * CI_INCOME_YEARS), existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(yuan(Decimal(hlv) * Decimal("0.5")), existing_accident),
                },
                "survivor": {
                    "term_life": _gap(survivor_life, 0),
                    "critical": _gap(ci_treatment + income * 3, existing_ci),
                    "medical": 0 if has_medical else medical_sum,
                    "accident": _gap(max(yuan(Decimal(mortgage + other_debt) * share * Decimal("0.5")), income * CI_INCOME_YEARS), existing_accident),
                },
            }
        recommended = {}
        for kind in ("term_life", "critical", "medical", "accident"):
            recommended[kind] = _round_coverage(
                _median([methods[name][kind] for name in ("double_ten", "human_life", "survivor")])
            )
            if kind == "medical":
                recommended[kind] = 0 if has_medical else medical_sum
        people.append(
            {
                "role": member["role"],
                "age": age,
                "gender": member["gender"],
                "annual_income": income,
                "human_life_value": hlv,
                "survivor_share": survivor_life,
                "methods": methods,
                "recommended": recommended,
            }
        )

    def _sum(method: str, kind: str) -> int:
        return sum(person["methods"][method][kind] for person in people)

    household = {
        method: {kind: _sum(method, kind) for kind in ("term_life", "critical", "medical", "accident")}
        for method in ("double_ten", "human_life", "survivor")
    }
    return {
        "assumptions": assumptions,
        "market": market,
        "inputs": {
            "household_income": household_income,
            "mortgage": mortgage,
            "other_debt": other_debt,
            "liquid_assets": liquid_assets,
            "education_reserve": education,
            "living_years": living_years,
            "living_pv": living_pv,
            "survivor_pool": survivor_pool,
        },
        "premium_budget": household_income // 10,
        "members": people,
        "household": household,
        "sample": True,
    }


def _gap(recommended: int, existing: int) -> int:
    return max(0, int(recommended) - int(existing))
