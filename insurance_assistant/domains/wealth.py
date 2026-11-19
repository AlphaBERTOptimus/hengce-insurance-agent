"""Fictional bank wealth-management catalog."""

from __future__ import annotations

import json
import re
from functools import lru_cache

from ..paths import repo_root
from ..rag import search_directory

RISK_GRADES = ("R1", "R2", "R3", "R4", "R5")

_BOOSTS = (
    (("怎么买", "购买", "签约", "认购", "申购"), "01-"),
    (("资管新规", "净值化", "保本", "刚性兑付"), "02-"),
    (("双录", "录音录像"), "03-"),
    (("风险匹配", "风险等级", "适当性", "R1", "R2", "R3"), "04-"),
    (("承诺", "业绩比较基准", "误导", "收益"), "05-"),
)


@lru_cache(maxsize=1)
def load_wealth() -> dict:
    path = repo_root() / "data" / "wealth" / "products.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("dataset") != "sample":
        raise ValueError("理财库缺少 sample 标记。")
    return document


def products() -> list[dict]:
    return load_wealth()["products"]


def mentioned(text: str) -> list[dict]:
    hits = []
    seen = set()
    for product in products():
        names = [product["name"], *product.get("aliases", [])]
        if any(name and name in text for name in names):
            if product["id"] not in seen:
                hits.append(product)
                seen.add(product["id"])
    return hits


def exclusive(text: str) -> bool:
    if mentioned(text):
        return True
    if "基金" in text and "理财" not in text:
        return False
    if re.search(r"R[1-5]", text) and ("理财" in text or "风险等级" in text):
        return True
    keys = ("理财", "资管新规", "业绩比较基准", "现金管理", "封闭式", "开放式")
    return any(key in text for key in keys)


def intents_for(text: str) -> list[str]:
    names = mentioned(text)
    insight_text = text.replace("业绩比较基准", "")
    insight = bool(names) or any(
        word in insight_text for word in ("对比", "比较", "什么水平", "多少款", "市场", "哪家", "定位", "基准大概")
    )
    wealthish = bool(
        re.search(r"(期限|基准|金额|起投|天数).{0,8}(低于|不超过|高于|超过|不少于)", text)
        or "及以下" in text
    )
    listed = "有哪些" in text and bool(re.search(r"R[1-5]|封闭|开放|现金管理", text))
    graded = bool(re.search(r"R[1-5]", text) and re.search(r"封闭|开放|期限|现金管理", text))
    screen = (wealthish or listed or graded) and ("理财" in text or bool(names))
    if names and screen and not bounded and "有哪些" not in text:
        screen = False
    process = any(
        word in text
        for word in (
            "怎么买",
            "购买",
            "签约",
            "资管新规",
            "双录",
            "风险匹配",
            "怎么配",
            "适当性",
            "承诺",
            "不能说",
            "不能讲",
            "误导",
            "保本",
            "刚性兑付",
            "说成",
            "兑付",
            "存款",
            "匹配",
            "继续推荐",
        )
    )
    intents = []
    if insight:
        intents.append("product_insight")
    if screen:
        intents.append("product_screen")
    if process:
        intents.append("sales_process")
    return intents


def extract_slots(query: str) -> dict:
    args: dict = {"sort_by": "benchmark_low", "sort_order": "desc", "limit": 8}
    grades = re.findall(r"R[1-5]", query)
    if "及以下" in query and grades:
        top = int(grades[0][1])
        args["risk_grades"] = [f"R{level}" for level in range(1, top + 1)]
    elif grades:
        args["risk_grades"] = list(dict.fromkeys(grades))
    term = re.search(r"期限.{0,6}?(不超过|少于|低于|以内|高于|超过|不少于)\s*(\d+)\s*天", query)
    if term:
        days = int(term.group(2))
        if term.group(1) in {"不超过", "少于", "低于", "以内"}:
            args["max_term_days"] = days if term.group(1) != "少于" else days - 1
        else:
            args["min_term_days"] = days
    amount = re.search(r"(?:起投|起点|金额|万起).{0,6}?(\d+(?:\.\d+)?)\s*万", query)
    if amount and re.search(r"不超过|以内|低于|最多", query):
        args["max_min_amount"] = float(amount.group(1)) * 10000
    elif re.search(r"1万起|一万起", query):
        args["max_min_amount"] = 10000
    bench = re.search(r"业绩比较基准.{0,8}?(高于|超过|不低于|低于|不超过)\s*(\d+(?:\.\d+)?)\s*%?", query)
    if bench:
        value = float(bench.group(2))
        if bench.group(1) in {"高于", "超过", "不低于"}:
            args["min_benchmark"] = value
        else:
            args["max_benchmark"] = value
    if "封闭" in query:
        args["open_type"] = "封闭式"
    elif "开放" in query:
        args["open_type"] = "开放式"
    return args


def screen_wealth(**filters) -> dict:
    matched = []
    for product in products():
        grades = filters.get("risk_grades")
        if grades and product["risk_grade"] not in grades:
            continue
        if filters.get("max_term_days") is not None and product["term_days"] > filters["max_term_days"]:
            continue
        if filters.get("min_term_days") is not None and product["term_days"] < filters["min_term_days"]:
            continue
        if filters.get("max_min_amount") is not None and product["min_amount"] > filters["max_min_amount"]:
            continue
        if filters.get("min_benchmark") is not None and product["benchmark_low"] < filters["min_benchmark"]:
            continue
        if filters.get("max_benchmark") is not None and product["benchmark_low"] > filters["max_benchmark"]:
            continue
        if filters.get("open_type") and product["open_type"] != filters["open_type"]:
            continue
        matched.append(product)
    reverse = (filters.get("sort_order") or "desc") == "desc"
    sort_by = filters.get("sort_by") or "benchmark_low"
    matched.sort(key=lambda item: item.get(sort_by) or 0, reverse=reverse)
    limit = max(1, min(int(filters.get("limit") or 8), 20))
    returned = matched[:limit]
    echo = {key: value for key, value in filters.items() if value not in (None, [], "")}
    return {
        "ok": True,
        "type": "wealth_screen",
        "domain": "wealth",
        "filters": echo,
        "matched": len(matched),
        "returned": len(returned),
        "products": [_card(item) for item in returned],
        "sample": True,
    }


def lookup_wealth(query: str = "", product_names: str = "") -> dict:
    hits = mentioned("、".join(part for part in (product_names, query) if part))
    if not hits:
        return {"ok": False, "type": "wealth_lookup", "domain": "wealth", "error": "演示理财库里没有对上名称。", "products": []}
    return {
        "ok": True,
        "type": "wealth_lookup",
        "domain": "wealth",
        "products": [_card(item, detail=True) for item in hits],
        "sample": True,
    }


def compare_wealth(risk_grade: str | None = None) -> dict:
    pool = [item for item in products() if not risk_grade or item["risk_grade"] == risk_grade]
    by_grade = []
    for grade in RISK_GRADES:
        rows = [item for item in products() if item["risk_grade"] == grade]
        if risk_grade and grade != risk_grade:
            continue
        if not rows:
            continue
        by_grade.append(
            {
                "risk_grade": grade,
                "count": len(rows),
                "benchmark_low_min": min(row["benchmark_low"] for row in rows),
                "benchmark_low_max": max(row["benchmark_low"] for row in rows),
            }
        )
    return {
        "ok": True,
        "type": "wealth_market",
        "domain": "wealth",
        "risk_grade": risk_grade or "全部",
        "count": len(pool),
        "by_grade": by_grade,
        "products": [_card(item) for item in pool],
        "sample": True,
        "note": "业绩比较基准是演示区间，不是承诺收益。样本不是在售理财。",
    }


def search_wealth_kb(query: str, top_k: int = 4) -> dict:
    return search_directory(query, repo_root() / "data" / "wealth" / "kb", _BOOSTS, top_k=top_k)


def execute(intent: str, query: str) -> dict:
    if intent == "product_insight":
        names = mentioned(query)
        if names:
            joined = "、".join(item["name"] for item in names)
            return {
                "name": "wealth_insight",
                "title": "理财洞见",
                "arguments": {"mode": "lookup", "product_names": joined},
                "result": lookup_wealth(product_names=joined, query=query),
            }
        grades = re.findall(r"R[1-5]", query)
        grade = grades[0] if len(grades) == 1 else None
        return {
            "name": "wealth_insight",
            "title": "理财洞见",
            "arguments": {"mode": "compare_market", "risk_grade": grade or ""},
            "result": compare_wealth(grade),
        }
    if intent == "product_screen":
        arguments = extract_slots(query)
        return {
            "name": "wealth_screen",
            "title": "理财筛选",
            "arguments": arguments,
            "result": screen_wealth(**arguments),
        }
    return {
        "name": "wealth_process",
        "title": "理财业务流程",
        "arguments": {"query": query, "top_k": 4},
        "result": search_wealth_kb(query),
    }


def _card(product: dict, detail: bool = False) -> dict:
    card = {
        "domain": "wealth",
        "id": product["id"],
        "name": product["name"],
        "insurer": product["issuer"],
        "issuer": product["issuer"],
        "category": product["risk_grade"],
        "risk_grade": product["risk_grade"],
        "term_days": product["term_days"],
        "benchmark_low": product["benchmark_low"],
        "benchmark_high": product["benchmark_high"],
        "min_amount": product["min_amount"],
        "open_type": product["open_type"],
        "product_type": product["product_type"],
        "sample": True,
        "premium_basis": (
            f"演示业绩比较基准 {product['benchmark_low']}%–{product['benchmark_high']}%，不是承诺收益"
        ),
    }
    if detail:
        card["summary"] = product["summary"]
        card["sales_cautions"] = product["sales_cautions"]
    return card
