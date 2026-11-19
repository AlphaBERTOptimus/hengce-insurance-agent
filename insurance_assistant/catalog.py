"""Fictional product catalog. All filtering happens here, not in the model."""

from __future__ import annotations

import csv
import io
import json
from functools import lru_cache
from statistics import median

from .paths import products_path

CATEGORIES = ("重疾险", "医疗险", "寿险", "意外险", "年金险")

INSURER_ALIASES = {
    "澄安": "澄安人寿",
    "澜桥": "澜桥保险",
    "青禾": "青禾健康险",
    "锦川": "锦川人寿",
    "望舒": "望舒寿险",
    "北辰": "北辰养老",
    "拾光": "拾光保险",
    "衡石": "衡石财险",
}


@lru_cache(maxsize=1)
def load_catalog() -> dict:
    document = json.loads(products_path().read_text(encoding="utf-8"))
    if document.get("dataset") != "sample":
        raise ValueError("产品库缺少 sample 标记，拒绝当作演示数据加载。")
    return document


def products() -> list[dict]:
    return load_catalog()["products"]


def reload_catalog() -> dict:
    load_catalog.cache_clear()
    return load_catalog()


def mentioned_products(text: str) -> list[dict]:
    hits: list[dict] = []
    seen: set[str] = set()
    for product in products():
        names = [product["name"], *product.get("aliases", [])]
        if any(name and name in text for name in names):
            if product["id"] not in seen:
                hits.append(product)
                seen.add(product["id"])
    return hits


def mentioned_insurers(text: str) -> list[str]:
    found: list[str] = []
    for alias, official in INSURER_ALIASES.items():
        if alias in text and official not in found:
            found.append(official)
    return found


def _card(product: dict, detail: bool = False) -> dict:
    card = {
        "id": product["id"],
        "name": product["name"],
        "insurer": product["insurer"],
        "category": product["category"],
        "annual_premium": product["annual_premium"],
        "premium_mode": product["premium_mode"],
        "premium_basis": product["premium_basis"],
        "coverage_amount_wan": product["coverage_amount_wan"],
        "coverage_period": product["coverage_period"],
        "pay_period": product["pay_period"],
        "waiting_days": product["waiting_days"],
        "waiver": product["waiver"],
        "min_issue_age": product["min_issue_age"],
        "max_issue_age": product["max_issue_age"],
        "highlights": product["highlights"][:3],
        "suitable_for": product["suitable_for"],
        "sample": True,
    }
    if detail:
        card.update(
            {
                "coverage_summary": product["coverage_summary"],
                "exclusions": product["exclusions"],
                "sales_cautions": product["sales_cautions"],
                "reference_profile": product["reference_profile"],
                "highlights": product["highlights"],
            }
        )
    return card


def _sort_value(product: dict, sort_by: str, descending: bool):
    field = {
        "annual_premium": "annual_premium",
        "coverage_amount": "coverage_amount_wan",
        "waiting_days": "waiting_days",
    }.get(sort_by, "annual_premium")
    value = product.get(field)
    if value is None:
        return (1, 0)
    number = float(value)
    return (0, -number if descending else number)


def screen_products(
    *,
    categories: list[str] | None = None,
    insurer: str | None = None,
    min_annual_premium: float | None = None,
    max_annual_premium: float | None = None,
    include_single_pay: bool = False,
    min_coverage_wan: float | None = None,
    max_coverage_wan: float | None = None,
    age: int | None = None,
    max_waiting_days: int | None = None,
    waiver: bool | None = None,
    coverage_period: str | None = None,
    exclude_coverage_periods: list[str] | None = None,
    keyword: str | None = None,
    sort_by: str = "annual_premium",
    sort_order: str = "asc",
    limit: int = 8,
) -> dict:
    """Filter the sample catalog. Returns a JSON-ready dict, never prose."""
    notes: list[str] = []
    unknown = [item for item in (categories or []) if item not in CATEGORIES]
    if unknown:
        return {
            "ok": False,
            "type": "screen",
            "error": f"无法识别的险种：{'、'.join(unknown)}。可选：{'、'.join(CATEGORIES)}。",
        }

    premium_filter = min_annual_premium is not None or max_annual_premium is not None
    if premium_filter and not include_single_pay:
        skipped = [
            item["name"]
            for item in products()
            if item["premium_mode"] == "single"
            and (not categories or item["category"] in categories)
            and (min_annual_premium is None or item["annual_premium"] >= min_annual_premium)
            and (max_annual_premium is None or item["annual_premium"] <= max_annual_premium)
        ]
        if skipped:
            notes.append("年缴保费条件已排除趸交产品：" + "、".join(skipped) + "。")

    matched: list[dict] = []
    for product in products():
        if categories and product["category"] not in categories:
            continue
        if insurer and insurer not in product["insurer"] and product["insurer"] not in insurer:
            continue
        if premium_filter and product["premium_mode"] == "single" and not include_single_pay:
            continue
        premium = product["annual_premium"]
        if min_annual_premium is not None and premium < min_annual_premium:
            continue
        if max_annual_premium is not None and premium > max_annual_premium:
            continue
        coverage = product["coverage_amount_wan"]
        if min_coverage_wan is not None and (coverage is None or coverage < min_coverage_wan):
            continue
        if max_coverage_wan is not None and (coverage is None or coverage > max_coverage_wan):
            continue
        if age is not None and not (product["min_issue_age"] <= age <= product["max_issue_age"]):
            continue
        if max_waiting_days is not None and product["waiting_days"] > max_waiting_days:
            continue
        if waiver is not None and product["waiver"] is not waiver:
            continue
        if coverage_period and coverage_period not in product["coverage_period"]:
            continue
        if exclude_coverage_periods and product["coverage_period"] in exclude_coverage_periods:
            continue
        if keyword:
            blob = " ".join(
                [
                    product["name"],
                    product["insurer"],
                    product["coverage_summary"],
                    " ".join(product["highlights"]),
                ]
            )
            if keyword not in blob:
                continue
        matched.append(product)

    descending = sort_order == "desc"
    matched.sort(key=lambda item: _sort_value(item, sort_by, descending))
    limit = max(1, min(int(limit or 8), 20))
    returned = matched[:limit]
    filters = {
        key: value
        for key, value in {
            "categories": categories,
            "insurer": insurer,
            "min_annual_premium": min_annual_premium,
            "max_annual_premium": max_annual_premium,
            "include_single_pay": include_single_pay if premium_filter else None,
            "min_coverage_wan": min_coverage_wan,
            "max_coverage_wan": max_coverage_wan,
            "age": age,
            "max_waiting_days": max_waiting_days,
            "waiver": waiver,
            "coverage_period": coverage_period,
            "exclude_coverage_periods": exclude_coverage_periods,
            "keyword": keyword,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "limit": limit,
        }.items()
        if value is not None and value != []
    }
    return {
        "ok": True,
        "type": "screen",
        "filters": filters,
        "matched": len(matched),
        "returned": len(returned),
        "omitted": max(0, len(matched) - len(returned)),
        "products": [_card(item) for item in returned],
        "notes": notes,
        "sample": True,
    }


def lookup_products(query: str = "", product_names: str = "") -> dict:
    text = "、".join(part for part in (product_names, query) if part)
    hits = mentioned_products(text)
    if not hits and product_names:
        hits = mentioned_products(product_names)
    if not hits:
        insurers = mentioned_insurers(text)
        if insurers:
            return {
                "ok": False,
                "type": "lookup",
                "error": "只提到了公司，没有唯一产品名。",
                "insurers": insurers,
                "candidates": [
                    _card(item)
                    for item in products()
                    if item["insurer"] in insurers
                ][:8],
            }
        return {
            "ok": False,
            "type": "lookup",
            "error": "演示库里没有对上产品名称。",
            "candidates": [],
        }
    return {
        "ok": True,
        "type": "lookup",
        "matched": len(hits),
        "products": [_card(item, detail=True) for item in hits],
        "sample": True,
    }


def compare_market(category: str | None = None, aspect: str | None = None) -> dict:
    if category and category not in CATEGORIES:
        return {"ok": False, "type": "market", "error": f"无法识别的险种：{category}"}
    pool = [item for item in products() if not category or item["category"] == category]
    annual = [item["annual_premium"] for item in pool if item["premium_mode"] == "annual"]
    annual_sorted = sorted(annual)

    def premium_span(rows: list[dict]) -> dict:
        values = [row["annual_premium"] for row in rows if row["premium_mode"] == "annual"]
        if not values:
            return {"min": None, "median": None, "max": None}
        return {
            "min": min(values),
            "median": int(median(values)),
            "max": max(values),
        }

    by_category = []
    for name in CATEGORIES:
        rows = [item for item in products() if item["category"] == name]
        if category and name != category:
            continue
        by_category.append(
            {
                "category": name,
                "count": len(rows),
                "premium": premium_span(rows),
                "waiver_count": sum(1 for row in rows if row["waiver"]),
                "waiting_days_min": min(row["waiting_days"] for row in rows),
                "waiting_days_max": max(row["waiting_days"] for row in rows),
            }
        )
    return {
        "ok": True,
        "type": "market",
        "category": category or "全部",
        "aspect": aspect or "",
        "count": len(pool),
        "premium": {
            "min": min(annual_sorted) if annual_sorted else None,
            "median": int(median(annual_sorted)) if annual_sorted else None,
            "max": max(annual_sorted) if annual_sorted else None,
        },
        "waiting_days": sorted({item["waiting_days"] for item in pool}),
        "waiver_count": sum(1 for item in pool if item["waiver"]),
        "by_category": by_category,
        "products": [_card(item) for item in pool],
        "sample": True,
        "note": "统计只覆盖演示样本库，不是市场份额。",
    }


def category_counts() -> dict[str, int]:
    counts = {name: 0 for name in CATEGORIES}
    for product in products():
        counts[product["category"]] += 1
    return counts


def to_csv() -> str:
    buffer = io.StringIO()
    fields = [
        "id",
        "name",
        "insurer",
        "category",
        "annual_premium",
        "premium_mode",
        "premium_basis",
        "coverage_amount_wan",
        "coverage_period",
        "pay_period",
        "waiting_days",
        "waiver",
        "min_issue_age",
        "max_issue_age",
        "highlights",
    ]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for product in products():
        row = {key: product.get(key, "") for key in fields}
        row["highlights"] = " | ".join(product["highlights"])
        writer.writerow(row)
    return buffer.getvalue()
