"""Fictional fund catalog. Screening is structured; the model does not invent numbers."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from statistics import median

from ..paths import repo_root
from ..rag import search_directory

FUND_TYPES = ("股票型", "混合型", "债券型", "货币型", "指数型", "QDII")

_TYPE_ALIASES = (
    ("股票型", "股票型"),
    ("股基", "股票型"),
    ("股票基金", "股票型"),
    ("混合型", "混合型"),
    ("混合基金", "混合型"),
    ("债券型", "债券型"),
    ("债基", "债券型"),
    ("债券基金", "债券型"),
    ("货币型", "货币型"),
    ("货币基金", "货币型"),
    ("货基", "货币型"),
    ("指数型", "指数型"),
    ("指数基金", "指数型"),
    ("QDII", "QDII"),
    ("qdii", "QDII"),
)

_BOOSTS = (
    (("申购", "赎回", "怎么买", "购买", "确认日"), "01-"),
    (("风险评估", "风险测评", "风险问卷"), "02-"),
    (("适当性", "匹配"), "03-"),
    (("冷静期", "反悔"), "04-"),
    (("承诺", "收益", "误导", "保本", "稳赚"), "05-"),
)


@lru_cache(maxsize=1)
def load_funds() -> dict:
    path = repo_root() / "data" / "fund" / "products.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("dataset") != "sample":
        raise ValueError("基金库缺少 sample 标记。")
    return document


def funds() -> list[dict]:
    return load_funds()["products"]


def mentioned_funds(text: str) -> list[dict]:
    hits = []
    seen = set()
    for product in funds():
        names = [product["name"], *product.get("aliases", [])]
        if any(name and name in text for name in names):
            if product["id"] not in seen:
                hits.append(product)
                seen.add(product["id"])
    return hits


def fund_types_in(text: str) -> list[str]:
    found = []
    for alias, name in _TYPE_ALIASES:
        if alias in text and name not in found:
            found.append(name)
    return [item for item in FUND_TYPES if item in found]


def exclusive(text: str) -> bool:
    if mentioned_funds(text):
        return True
    if "理财" in text and "基金" not in text:
        return False
    keys = (
        "基金",
        "净值",
        "申购",
        "赎回",
        "夏普",
        "回撤",
        "基金经理",
        "管理费",
        "股票型",
        "债券型",
        "混合型",
        "货币基金",
        "货币型",
        "指数基金",
        "指数型",
        "QDII",
        "债基",
        "股基",
        "货基",
    )
    return any(key.lower() in text.lower() for key in keys)


def intents_for(text: str) -> list[str]:
    names = mentioned_funds(text)
    insight = bool(names) or any(
        word in text for word in ("对比", "比较", "水平", "什么位置", "多少只", "市场", "哪家", "定位")
    )
    screen = _has_screen(text) and bool(
        names or fund_types_in(text) or "基金" in text or any(
            word in text for word in ("收益", "回撤", "夏普", "规模", "管理费", "任职", "费率")
        )
    )
    if names and screen and not re.search(r"低于|不超过|高于|超过|不少于|以内|筛选|排序|最", text):
        screen = False
    process = any(
        word in text
        for word in (
            "申购",
            "赎回",
            "怎么买",
            "怎么赎回",
            "冷静期",
            "风险评估",
            "风险测评",
            "适当性",
            "承诺",
            "不能说",
            "不能讲",
            "误导",
            "保本",
            "能说",
            "以后还会",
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


def _has_screen(text: str) -> bool:
    metric = r"收益|回撤|夏普|管理费|规模|任职|费率"
    bound = r"高于|低于|超过|不超过|不少于|不低于|大于|小于|至少"
    if re.search(rf"({metric}).{{0,8}}({bound})", text) or re.search(rf"({bound}).{{0,8}}({metric})", text):
        return True
    return bool(re.search(r"R[1-5].{0,8}基金|基金.{0,8}R[1-5]", text))


def extract_slots(query: str) -> dict:
    text = query
    args: dict = {"sort_by": "return_1y", "sort_order": "desc", "limit": 8}
    types = fund_types_in(text)
    if types:
        args["fund_types"] = types
    risk = re.search(r"R([1-5])", text)
    if risk:
        args["risk_level"] = f"R{risk.group(1)}"
    one_year = re.search(r"(?:近一年|一年|1年).{0,6}?(?:收益|回报).{0,4}?(高于|超过|大于|低于|不超过)\s*(\d+(?:\.\d+)?)\s*%?", text)
    if one_year:
        value = float(one_year.group(2))
        if one_year.group(1) in {"高于", "超过", "大于"}:
            args["min_return_1y"] = value
        else:
            args["max_return_1y"] = value
    three = re.search(r"(?:近三年|三年|3年).{0,6}?(?:收益|回报).{0,4}?(高于|超过|大于|低于|不超过)\s*(\d+(?:\.\d+)?)", text)
    if three:
        value = float(three.group(2))
        if three.group(1) in {"高于", "超过", "大于"}:
            args["min_return_3y"] = value
        else:
            args["max_return_3y"] = value
    drawdown = re.search(r"回撤.{0,6}?(?:低于|小于|不超过|以内)\s*(\d+(?:\.\d+)?)\s*%?", text)
    if drawdown:
        args["max_drawdown"] = float(drawdown.group(1))
    sharpe = re.search(r"夏普.{0,6}?(?:高于|大于|超过|不低于)\s*(\d+(?:\.\d+)?)", text)
    if sharpe:
        args["min_sharpe"] = float(sharpe.group(1))
    fee = re.search(r"(?:管理费|费率).{0,6}?(?:低于|不超过|以内|小于)\s*(\d+(?:\.\d+)?)\s*%?", text)
    if fee:
        args["max_management_fee"] = float(fee.group(1))
    size = re.search(r"规模.{0,6}?(超过|高于|大于|低于|不超过|小于)\s*(\d+(?:\.\d+)?)\s*亿", text)
    if size:
        value = float(size.group(2))
        if size.group(1) in {"超过", "高于", "大于"}:
            args["min_size_yi"] = value
        else:
            args["max_size_yi"] = value
    tenure = re.search(r"任职.{0,8}?(?:超过|高于|大于|不少于|不低于|至少)\s*(\d+)\s*年", text)
    if tenure:
        args["min_manager_tenure"] = int(tenure.group(1))
    count = re.search(r"([一二两三四五]|\d+)\s*[只款]", text)
    if count:
        token = count.group(1)
        cn = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5}
        args["limit"] = cn.get(token, int(token) if token.isdigit() else 8)
    if re.search(r"最低|从低到高|回撤小", text) and "收益" not in text:
        args["sort_by"] = "max_drawdown"
        args["sort_order"] = "asc"
    return args


def screen_funds(**filters) -> dict:
    types = filters.get("fund_types")
    matched = []
    for product in funds():
        if types and product["fund_type"] not in types:
            continue
        if filters.get("risk_level") and product["risk_level"] != filters["risk_level"]:
            continue
        if filters.get("min_return_1y") is not None and product["return_1y"] < filters["min_return_1y"]:
            continue
        if filters.get("max_return_1y") is not None and product["return_1y"] > filters["max_return_1y"]:
            continue
        if filters.get("min_return_3y") is not None and product["return_3y"] < filters["min_return_3y"]:
            continue
        if filters.get("max_return_3y") is not None and product["return_3y"] > filters["max_return_3y"]:
            continue
        if filters.get("max_drawdown") is not None and product["max_drawdown"] > filters["max_drawdown"]:
            continue
        if filters.get("min_sharpe") is not None and product["sharpe"] < filters["min_sharpe"]:
            continue
        if filters.get("max_management_fee") is not None and product["management_fee"] > filters["max_management_fee"]:
            continue
        if filters.get("min_size_yi") is not None and product["size_yi"] < filters["min_size_yi"]:
            continue
        if filters.get("max_size_yi") is not None and product["size_yi"] > filters["max_size_yi"]:
            continue
        if filters.get("min_manager_tenure") is not None and product["manager_tenure_years"] < filters["min_manager_tenure"]:
            continue
        matched.append(product)
    sort_by = filters.get("sort_by") or "return_1y"
    reverse = (filters.get("sort_order") or "desc") == "desc"
    matched.sort(key=lambda item: item.get(sort_by) if item.get(sort_by) is not None else -10**9, reverse=reverse)
    limit = max(1, min(int(filters.get("limit") or 8), 20))
    returned = matched[:limit]
    echo = {key: value for key, value in filters.items() if value not in (None, [], "")}
    return {
        "ok": True,
        "type": "fund_screen",
        "domain": "fund",
        "filters": echo,
        "matched": len(matched),
        "returned": len(returned),
        "products": [_card(item) for item in returned],
        "sample": True,
    }


def lookup_funds(query: str = "", product_names: str = "") -> dict:
    hits = mentioned_funds("、".join(part for part in (product_names, query) if part))
    if not hits:
        return {"ok": False, "type": "fund_lookup", "domain": "fund", "error": "演示基金库里没有对上名称。", "products": []}
    return {
        "ok": True,
        "type": "fund_lookup",
        "domain": "fund",
        "matched": len(hits),
        "products": [_card(item, detail=True) for item in hits],
        "sample": True,
    }


def compare_funds(fund_type: str | None = None) -> dict:
    pool = [item for item in funds() if not fund_type or item["fund_type"] == fund_type]
    returns = sorted(item["return_1y"] for item in pool)

    def span(rows: list[dict]) -> dict:
        values = [row["return_1y"] for row in rows]
        return {"min": min(values), "median": round(median(values), 2), "max": max(values)}

    by_type = []
    for name in FUND_TYPES:
        rows = [item for item in funds() if item["fund_type"] == name]
        if fund_type and name != fund_type:
            continue
        if not rows:
            continue
        by_type.append(
            {
                "fund_type": name,
                "count": len(rows),
                "return_1y": span(rows),
                "drawdown_max": max(row["max_drawdown"] for row in rows),
            }
        )
    return {
        "ok": True,
        "type": "fund_market",
        "domain": "fund",
        "fund_type": fund_type or "全部",
        "count": len(pool),
        "return_1y": {"min": returns[0], "median": round(median(returns), 2), "max": returns[-1]} if returns else {},
        "by_type": by_type,
        "products": [_card(item) for item in pool],
        "sample": True,
        "note": "统计只覆盖演示基金样本，不是全市场。收益和回撤都是虚构数字。",
    }


def search_fund_kb(query: str, top_k: int = 4) -> dict:
    return search_directory(
        query,
        repo_root() / "data" / "fund" / "kb",
        _BOOSTS,
        top_k=top_k,
    )


def execute(intent: str, query: str) -> dict:
    if intent == "product_insight":
        names = mentioned_funds(query)
        if names:
            return {
                "name": "fund_insight",
                "title": "基金洞见",
                "arguments": {"mode": "lookup", "product_names": "、".join(item["name"] for item in names)},
                "result": lookup_funds(product_names="、".join(item["name"] for item in names), query=query),
            }
        types = fund_types_in(query)
        category = types[0] if len(types) == 1 else None
        return {
            "name": "fund_insight",
            "title": "基金洞见",
            "arguments": {"mode": "compare_market", "fund_type": category or ""},
            "result": compare_funds(category),
        }
    if intent == "product_screen":
        arguments = extract_slots(query)
        return {
            "name": "fund_screen",
            "title": "基金筛选",
            "arguments": arguments,
            "result": screen_funds(**arguments),
        }
    result = search_fund_kb(query)
    return {
        "name": "fund_process",
        "title": "基金业务流程",
        "arguments": {"query": query, "top_k": 4},
        "result": result,
    }


def _card(product: dict, detail: bool = False) -> dict:
    card = {
        "domain": "fund",
        "id": product["id"],
        "name": product["name"],
        "insurer": product["company"],
        "company": product["company"],
        "category": product["fund_type"],
        "fund_type": product["fund_type"],
        "risk_level": product["risk_level"],
        "return_1y": product["return_1y"],
        "return_3y": product["return_3y"],
        "max_drawdown": product["max_drawdown"],
        "sharpe": product["sharpe"],
        "management_fee": product["management_fee"],
        "size_yi": product["size_yi"],
        "manager": product["manager"],
        "manager_tenure_years": product["manager_tenure_years"],
        "sample": True,
        "premium_basis": (
            f"演示近一年收益 {product['return_1y']}%，最大回撤 {product['max_drawdown']}%，"
            f"不是承诺收益"
        ),
    }
    if detail:
        card["summary"] = product["summary"]
        card["sales_cautions"] = product["sales_cautions"]
    return card
