"""Clause summary and side-by-side comparison. Numbers come from the fictional catalogs."""

from __future__ import annotations

from .catalog import mentioned_products, products
from .family.hk import hk_products
from .family.money import convert_amount

CN_ROWS = (
    ("scope", "保障范围"),
    ("duty", "核心责任"),
    ("exclusion", "常见免责"),
    ("waiting", "等待期"),
    ("premium", "示例年缴"),
    ("period", "保障期限"),
    ("pay", "交费期间"),
    ("waiver", "豁免"),
)
HK_ROWS = (
    ("scope", "保障範圍"),
    ("duty", "核心責任"),
    ("exclusion", "常見不保事項"),
    ("waiting", "等候期"),
    ("premium", "示例年繳"),
    ("period", "保障年期"),
    ("pay", "供款年期"),
    ("waiver", "豁免"),
)

HK_NOTES = {
    "HCI-01": {
        "scope": "終身危疾多次賠付演示，不是真實條款。",
        "duty": "最多 3 次賠付示範",
        "exclusion": "投保前已確診的危疾；故意行為（演示表述）",
        "waiting": "90 日",
        "waiver": "不含",
    },
    "HCI-03": {
        "scope": "至 70 歲一次賠付危疾演示。",
        "duty": "1 次賠付示範",
        "exclusion": "投保前已確診的危疾；酒後駕駛（演示表述）",
        "waiting": "90 日",
        "waiver": "不含",
    },
    "HCI-04": {
        "scope": "至 80 歲兩次賠付危疾演示。",
        "duty": "2 次賠付示範",
        "exclusion": "投保前已確診的危疾；遺傳性疾病（演示表述）",
        "waiting": "180 日",
        "waiver": "含",
    },
}


def compare_clauses(query: str, *, market: str = "cn", currency: str = "CNY") -> dict:
    use_hk = market == "hk" or any(token in query for token in ("條款", "等候期", "危疾"))
    if use_hk and market != "cn":
        use_hk = True
    if market == "cn" and "條款" not in query and "危疾" not in query:
        use_hk = False
    columns = _hk_columns(query) if use_hk else _cn_columns(query)
    if use_hk and currency == "USD":
        columns = [_convert_column(item) for item in columns]
    rows = _rows(HK_ROWS if use_hk else CN_ROWS, columns)
    lead = (
        f"已按虛構產品庫並列 {len(columns)} 款。標了底色的行是這幾款之間不一樣的地方，示例年繳不是報價。"
        if use_hk
        else f"已按虚构产品库并列 {len(columns)} 款。标了底色的行是这几款之间不一样的地方，示例年缴不是报价。"
    )
    if len(columns) == 1:
        lead = (
            "已抽出這一款的條款摘要。數字來自演示庫，不是正式條款。"
            if use_hk
            else "已抽出这一款的条款摘要。数字来自演示库，不是正式条款。"
        )
    return {
        "market": "hk" if use_hk else "cn",
        "currency": "USD" if use_hk and currency == "USD" else ("HKD" if use_hk else "CNY"),
        "lead": lead,
        "columns": [{"name": item["name"], "company": item["company"], "category": item["category"]} for item in columns],
        "rows": rows,
    }


def _cn_columns(query: str) -> list[dict]:
    picked = mentioned_products(query)[:3]
    if not picked:
        wanted = ("澄安守护终身重疾险", "锦川多次赔终身重疾险", "望舒优选定期重疾险")
        by_name = {item["name"]: item for item in products()}
        picked = [by_name[name] for name in wanted]
    return [_cn_column(item) for item in picked]


def _cn_column(product: dict) -> dict:
    return {
        "name": product["name"],
        "company": product["insurer"],
        "category": product["category"],
        "scope": product["coverage_summary"],
        "duty": "；".join(product["highlights"]),
        "exclusion": "；".join(product["exclusions"]),
        "waiting": f"{product['waiting_days']} 天",
        "premium": f"{product['annual_premium']:,} 元",
        "period": product["coverage_period"],
        "pay": product["pay_period"],
        "waiver": "含" if product["waiver"] else "不含",
    }


def _hk_columns(query: str) -> list[dict]:
    picked = []
    for product in hk_products():
        if product["name"] in query or product["id"] in query:
            picked.append(product)
    if not picked:
        wanted = {"HCI-03", "HCI-04", "HCI-01"}
        picked = [item for item in hk_products() if item["id"] in wanted]
        picked.sort(key=lambda item: item["id"])
    return [_hk_column(item) for item in picked[:3]]


def _hk_column(product: dict) -> dict:
    note = HK_NOTES.get(product["id"], {})
    rate = int(product["rates"]["男"]["36"])
    if product["pricing"] == "per_10wan":
        premium = rate * 30
        premium_text = f"HK${premium:,}"
    else:
        premium_text = f"HK${rate:,}"
    return {
        "name": product["name"],
        "company": product["company"],
        "category": product["category"],
        "scope": note.get("scope") or product.get("summary") or product["coverage_period"],
        "duty": note.get("duty") or "；".join(product.get("highlights") or []),
        "exclusion": note.get("exclusion") or "演示不保事項，不是正式條款。",
        "waiting": note.get("waiting") or "90 日",
        "premium": premium_text,
        "period": product["coverage_period"],
        "pay": product["pay_period"],
        "waiver": note.get("waiver") or "不含",
        "_premium": premium if product["pricing"] == "per_10wan" else rate,
    }


def _convert_column(column: dict) -> dict:
    amount = int(column.get("_premium") or 0)
    shown = convert_amount(amount, "HKD", "USD")
    copied = {key: value for key, value in column.items() if key != "_premium"}
    copied["premium"] = f"US${shown:,}"
    return copied


def _rows(labels: tuple[tuple[str, str], ...], columns: list[dict]) -> list[dict]:
    rows = []
    for key, label in labels:
        cells = [item[key] for item in columns]
        rows.append({"key": key, "label": label, "diff": len(set(cells)) > 1, "cells": cells})
    return rows
