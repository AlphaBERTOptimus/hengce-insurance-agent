"""Rate-table lookup for the family-protection catalog.

Matching is a structured filter, the same idea as 指标筛选: age, gender,
category and target sum are inputs; the lowest example premium wins.
"""

from __future__ import annotations

import json
from functools import lru_cache

from ..paths import repo_root

CATEGORIES = ("定期寿险", "重疾险", "医疗险", "意外险")


@lru_cache(maxsize=1)
def load_family_catalog() -> dict:
    path = repo_root() / "data" / "family" / "products.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("dataset") != "sample":
        raise ValueError("家庭保障产品库缺少 sample 标记。")
    return document


def products() -> list[dict]:
    return load_family_catalog()["products"]


def nearest_age(table: dict, age: int) -> str:
    ages = sorted(int(key) for key in table)
    if not ages:
        raise KeyError("费率表为空")
    chosen = min(ages, key=lambda item: (abs(item - age), item))
    return str(chosen)


def annual_premium(product: dict, age: int, gender: str, coverage_yuan: int) -> dict:
    gender_table = product["rates"][gender]
    band = nearest_age(gender_table, age)
    rate = int(gender_table[band])
    if product["pricing"] == "annual_fixed":
        premium = rate
        coverage = int(product["fixed_coverage_wan"]) * 10_000
    else:
        units = coverage_yuan / 100_000
        premium = int(round(rate * units))
        coverage = coverage_yuan
    return {
        "premium": premium,
        "coverage": coverage,
        "rate": rate,
        "age_band": int(band),
        "rate_note": product["rate_note"],
    }


def screen_rates(
    *,
    category: str,
    age: int,
    gender: str,
    target_coverage: int,
) -> list[dict]:
    """Return eligible products sorted by example annual premium ascending."""
    if category not in CATEGORIES:
        return []
    found = []
    for product in products():
        if product["category"] != category:
            continue
        if not (product["min_age"] <= age <= product["max_age"]):
            continue
        if gender not in product["rates"]:
            continue
        if product["pricing"] == "annual_fixed":
            coverage = int(product["fixed_coverage_wan"]) * 10_000
        else:
            min_cover = int(product["min_coverage_wan"]) * 10_000
            max_cover = int(product["max_coverage_wan"]) * 10_000
            if target_coverage <= 0:
                continue
            coverage = min(max(target_coverage, min_cover), max_cover)
        quote = annual_premium(product, age, gender, coverage)
        found.append(
            {
                "id": product["id"],
                "name": product["name"],
                "company": product["company"],
                "category": category,
                "age": age,
                "gender": gender,
                "coverage": quote["coverage"],
                "premium": quote["premium"],
                "rate": quote["rate"],
                "age_band": quote["age_band"],
                "rate_note": quote["rate_note"],
                "coverage_period": product["coverage_period"],
                "pay_period": product["pay_period"],
                "sample": True,
            }
        )
    found.sort(key=lambda item: (item["premium"], item["id"]))
    return found


def match_member(member_gap: dict) -> list[dict]:
    """Pick the lowest example premium that meets each recommended sum."""
    chosen = []
    for category, key in (
        ("定期寿险", "term_life"),
        ("重疾险", "critical"),
        ("医疗险", "medical"),
        ("意外险", "accident"),
    ):
        target = int(member_gap["recommended"][key])
        if target <= 0:
            continue
        options = screen_rates(
            category=category,
            age=int(member_gap["age"]),
            gender=member_gap["gender"],
            target_coverage=target,
        )
        if not options:
            chosen.append(
                {
                    "role": member_gap["role"],
                    "category": category,
                    "status": "no_product",
                    "target": target,
                }
            )
            continue
        best = options[0]
        best["role"] = member_gap["role"]
        best["target"] = target
        best["status"] = "matched"
        best["shortfall"] = max(0, target - best["coverage"])
        best["highlights"] = _highlights(category, best)
        best["reason"] = f"在 {len(options)} 款可投保的{category}里，按示例年缴从低到高取第一款。"
        best["alternatives"] = [
            {
                "id": item["id"],
                "name": item["name"],
                "company": item["company"],
                "premium": item["premium"],
                "coverage": item["coverage"],
            }
            for item in options[1:3]
        ]
        chosen.append(best)
    return chosen


def _highlights(category: str, product: dict) -> list[str]:
    phrase = {
        "定期寿险": "身故按保额给付",
        "重疾险": "确诊按保额给付",
        "医疗险": "住院医疗报销",
        "意外险": "意外身故与伤残",
    }[category]
    return [product["coverage_period"], product["pay_period"], phrase]


def allocate_budget(matches: list[dict], budget: int) -> dict:
    """Keep medical first, then term life, critical illness, accident."""
    priority = {"医疗险": 0, "定期寿险": 1, "重疾险": 2, "意外险": 3}
    ordered = sorted(
        [item for item in matches if item.get("status") == "matched"],
        key=lambda item: (priority[item["category"]], -int(item.get("coverage") or 0)),
    )
    kept = []
    deferred = []
    remaining = budget
    for item in ordered:
        premium = int(item["premium"])
        if premium <= remaining:
            kept.append({**item, "kept": True})
            remaining -= premium
        else:
            deferred.append({**item, "kept": False, "reason": "超出年度保费预算"})
    return {
        "budget": budget,
        "spent": budget - remaining,
        "remaining": remaining,
        "kept": kept,
        "deferred": deferred,
    }
