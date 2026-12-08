"""Hong Kong family-plan catalog, sample household, and illustration rules.

Numbers are produced here. The chat layer only renders them.
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache

from ..paths import repo_root
from .catalog import nearest_age
from .money import FX_NOTE

HK_EDUCATION_PER_YEAR = 80_000
HK_CHILD_CI = 800_000
HK_CHILD_ACCIDENT = 500_000
HK_MEDICAL_SUM = 4_000_000
HK_CI_TREATMENT = 800_000
DEMO_RATE = Decimal("0.02")
CATEGORIES = ("定期人壽", "危疾保險", "高端醫療", "意外保障", "多元貨幣儲蓄")
PROTECTION = (
    ("定期人壽", "term_life"),
    ("危疾保險", "critical"),
    ("高端醫療", "medical"),
    ("意外保障", "accident"),
)
REAL_NAMES = (
    "友邦",
    "保誠",
    "宏利",
    "安盛",
    "富衛",
    "中銀人壽",
    "匯豐",
    "永明",
    "中國人壽",
    "中國平安",
    "太平洋保險",
    "AIA",
    "Prudential",
    "Manulife",
)

HK_ASSUMPTIONS = [
    "雙十原則：有收入成員的定期人壽建議保額 = 個人年收入 × 10；全家保費預算上限 = 家庭年收入 × 10%。危疾按個人年收入 × 5，意外按個人年收入 × 5。這是演示規則，不是監管公式。",
    "生命價值法：有收入成員按稅前個人年收入的 70% 作為可替代收入，折現到 60 歲，折現率 3%。危疾取生命價值的 30% 與「5 年收入」中的較低者。意外取生命價值的 50%。子女沒有個人收入，生命價值記為 0。",
    "遺屬需求法：缺口 = 按揭及其他負債 + 子女教育金（每年 8 萬港元儲備至 22 歲，不折現）+ 家庭生活費現值（家庭年收入的 70%，一直準備到最小子女 22 歲；沒有子女則按 10 年）− 流動資產 − 已有定期人壽。結果按收入佔比分到有收入的成員。危疾另計治療儲備 80 萬港元 + 3 年個人收入。",
    "高端醫療不按收入倍數估算。三種口徑都使用同一條演示規則：沒有住院醫療的成員，建議高端醫療保額 400 萬港元。",
    "子女不配置定期人壽。危疾演示保額 80 萬港元，意外演示保額 50 萬港元。",
    "建議保額取三種口徑的中位數，再向上取整到 10 萬港元。已有保額從建議值中扣除，不為負。",
    FX_NOTE,
    "多元貨幣儲蓄的示例現金價值按固定公式生成：已繳保費 ×（1 + 假設利率）^ 年期 ×（1 − 示例費用）。假設利率只列 0% 與 2%。這不是保證回報，也不是官方保單利益說明書（Benefit Illustration）。",
]


def sample_hk_family() -> dict:
    """Fictional cross-border household. Amounts are Hong Kong dollars."""
    return {
        "household_income": 1_200_000,
        "members": [
            _member("丈夫", 36, "男", 720_000),
            _member("妻子", 34, "女", 480_000),
            _member("子女", 6, "女", 0),
        ],
        "mortgage": 4_500_000,
        "other_debt": 0,
        "liquid_assets": 800_000,
        "debts_known": True,
        "existing_known": True,
        "sample": True,
        "market": "hk",
        "label": "虛構跨境三口之家示例",
    }


def _member(role: str, age: int, gender: str, income: int) -> dict:
    return {
        "role": role,
        "age": age,
        "gender": gender,
        "annual_income": income,
        "existing_life": 0,
        "existing_ci": 0,
        "existing_accident": 0,
        "existing_medical": False,
    }


@lru_cache(maxsize=1)
def load_hk_catalog() -> dict:
    path = repo_root() / "data" / "family" / "hk_products.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("dataset") != "sample" or document.get("market") != "hk":
        raise ValueError("香港產品庫缺少 sample / hk 標記。")
    return document


def hk_products() -> list[dict]:
    return load_hk_catalog()["products"]


def illustration_rows(annual_premium: int, pay_years: int) -> list[dict]:
    """Example cash values from a fixed formula. Not a promised return."""
    rows = []
    for year in (10, 20, 30):
        paid = int(annual_premium) * min(year, int(pay_years))
        charge = max(Decimal(0), Decimal("0.08") - Decimal(year) * Decimal("0.004"))
        rows.append(
            {
                "year": year,
                "premiums_paid": paid,
                "zero_rate_cash_value": _cash_value(paid, year, Decimal(0), charge),
                "illustrated_cash_value": _cash_value(paid, year, DEMO_RATE, charge),
                "demo_rate": "0.02",
                "assumption": "假設演示利率 2%，並另列 0% 對照。並非保證回報，亦非官方保單利益說明書。",
            }
        )
    return rows


def _cash_value(paid: int, year: int, rate: Decimal, charge: Decimal) -> int:
    factor = (Decimal(1) + rate) ** Decimal(year)
    return int((Decimal(paid) * factor * (Decimal(1) - charge)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def screen_hk(*, category: str, age: int, gender: str, target_coverage: int) -> list[dict]:
    if category not in CATEGORIES:
        return []
    found = []
    for product in hk_products():
        if product["category"] != category:
            continue
        if not (product["min_age"] <= age <= product["max_age"]):
            continue
        if gender not in product["rates"]:
            continue
        if product["pricing"] == "annual_fixed":
            coverage = int(product["fixed_coverage_wan"] or 0) * 10_000
        else:
            min_cover = int(product["min_coverage_wan"]) * 10_000
            max_cover = int(product["max_coverage_wan"]) * 10_000
            if target_coverage <= 0:
                continue
            coverage = min(max(target_coverage, min_cover), max_cover)
        quote = _premium(product, age, gender, coverage)
        item = {
            "id": product["id"],
            "name": product["name"],
            "company": product["company"],
            "category": category,
            "age": age,
            "gender": gender,
            "coverage": quote["coverage"] or coverage,
            "premium": quote["premium"],
            "rate": quote["rate"],
            "age_band": quote["age_band"],
            "rate_note": product["rate_note"],
            "coverage_period": product["coverage_period"],
            "pay_period": product["pay_period"],
            "policy_currencies": product.get("policy_currencies") or [],
            "pay_years": product.get("pay_years"),
            "payouts": product.get("payouts"),
            "sample": True,
            "fictional": True,
        }
        if category == "多元貨幣儲蓄":
            item["illustration"] = illustration_rows(item["premium"], int(product["pay_years"]))
            item["coverage"] = item["illustration"][-1]["premiums_paid"]
        found.append(item)
    found.sort(key=lambda item: (item["premium"], item["id"]))
    return found


def _premium(product: dict, age: int, gender: str, coverage: int) -> dict:
    table = product["rates"][gender]
    band = nearest_age(table, age)
    rate = int(table[band])
    if product["pricing"] == "annual_fixed":
        return {"premium": rate, "coverage": int(product.get("fixed_coverage_wan") or 0) * 10_000, "rate": rate, "age_band": int(band)}
    units = coverage / 100_000
    return {"premium": int(round(rate * units)), "coverage": coverage, "rate": rate, "age_band": int(band)}


def match_hk_member(member_gap: dict) -> list[dict]:
    chosen = []
    for category, key in PROTECTION:
        target = int(member_gap["recommended"][key])
        if target <= 0:
            continue
        options = screen_hk(category=category, age=int(member_gap["age"]), gender=member_gap["gender"], target_coverage=target)
        if not options:
            chosen.append({"role": member_gap["role"], "category": category, "status": "no_product", "target": target})
            continue
        best = options[0]
        best["role"] = member_gap["role"]
        best["target"] = target
        best["status"] = "matched"
        best["shortfall"] = max(0, target - int(best["coverage"] or 0))
        best["highlights"] = _highlights(category, best)
        best["reason"] = f"在 {len(options)} 款可投保的{category}裡，按示例年繳從低到高取第一款。"
        best["alternatives"] = [
            {"id": item["id"], "name": item["name"], "company": item["company"], "premium": item["premium"], "coverage": item["coverage"]}
            for item in options[1:3]
        ]
        chosen.append(best)
    return chosen


def _highlights(category: str, product: dict) -> list[str]:
    phrase = {
        "定期人壽": "身故按保額給付",
        "危疾保險": f"{product.get('payouts') or 1} 次賠付示範",
        "高端醫療": "住院及手術報銷",
        "意外保障": "意外身故與傷殘",
        "多元貨幣儲蓄": "保單貨幣 HKD / USD",
    }[category]
    tags = [product["coverage_period"], product["pay_period"], phrase]
    if category == "多元貨幣儲蓄":
        tags = ["保單貨幣 HKD / USD", product["pay_period"], "假設演示，非保證"]
    return tags


def allocate_hk(matches: list[dict], budget: int) -> dict:
    priority = {"高端醫療": 0, "定期人壽": 1, "危疾保險": 2, "意外保障": 3}
    ordered = sorted(
        [item for item in matches if item.get("status") == "matched"],
        key=lambda item: (priority[item["category"]], -int(item.get("coverage") or 0)),
    )
    kept, deferred, remaining = [], [], budget
    for item in ordered:
        premium = int(item["premium"])
        if premium <= remaining:
            kept.append({**item, "kept": True})
            remaining -= premium
        else:
            deferred.append({**item, "kept": False, "reason": "超出保費預算"})
    return {"budget": budget, "spent": budget - remaining, "remaining": remaining, "kept": kept, "deferred": deferred}


def savings_for(member: dict, limit: int = 3) -> list[dict]:
    options = screen_hk(category="多元貨幣儲蓄", age=int(member["age"]), gender=member["gender"], target_coverage=0)
    chosen = []
    for item in options[:limit]:
        item = {**item, "role": member["role"], "status": "illustration", "kept": False}
        item["highlights"] = _highlights("多元貨幣儲蓄", item)
        item["reason"] = "獨立演示，不計入保障保費預算。示例現金價值不是保證回報。"
        chosen.append(item)
    return chosen


def comparisons_for(gap: dict) -> dict:
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    critical = screen_hk(
        category="危疾保險",
        age=int(husband["age"]),
        gender=husband["gender"],
        target_coverage=int(husband["recommended"]["critical"]),
    )[:3]
    for item in critical:
        item["role"] = "丈夫"
        item["highlights"] = _highlights("危疾保險", item)
    profile_member = {"age": husband["age"], "gender": husband["gender"], "role": "丈夫"}
    return {"critical": critical, "savings": savings_for(profile_member, 3)}
