"""One tool per intent. The agent and the offline path call the same functions."""

from __future__ import annotations

import json

from .catalog import compare_market, lookup_products, mentioned_products, screen_products
from .rag import search_kb
from .slots import detect_categories, extract_screen_args


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def product_insight(
    mode: str = "lookup",
    product_names: str = "",
    category: str = "",
    aspect: str = "",
    query: str = "",
) -> str:
    """查询演示库中的产品详情，或做全库对比。

    Args:
        mode: lookup 按名称查产品；compare_market 做样本库统计对比。
        product_names: 产品名称，多个用顿号或逗号分隔。lookup 时填写。
        category: 险种，取重疾险、医疗险、寿险、意外险、年金险之一。可留空。
        aspect: 对比侧重点，例如保费、等待期、豁免、保额。可留空。
        query: 用户原话，便于在名称不全时做匹配。可留空。
    """
    mode = (mode or "lookup").strip()
    if mode == "compare_market":
        return _dump(compare_market(category or None, aspect or None))
    found = lookup_products(query=query, product_names=product_names)
    if found.get("ok"):
        return _dump(found)
    if not product_names and not query:
        return _dump({"ok": False, "type": "lookup", "error": "lookup 需要产品名称。市场对比请把 mode 设为 compare_market。"})
    return _dump(found)


def screen_products_tool(
    categories: str = "",
    insurer: str = "",
    min_annual_premium: float | None = None,
    max_annual_premium: float | None = None,
    include_single_pay: bool = False,
    min_coverage_wan: float | None = None,
    max_coverage_wan: float | None = None,
    age: int | None = None,
    max_waiting_days: int | None = None,
    waiver: bool | None = None,
    coverage_period: str = "",
    exclude_coverage_periods: str = "",
    keyword: str = "",
    sort_by: str = "annual_premium",
    sort_order: str = "asc",
    limit: int = 8,
) -> str:
    """按结构化条件筛选并排序演示产品，不要凭记忆罗列。

    Args:
        categories: 险种，多个用顿号分隔。取值：重疾险、医疗险、寿险、意外险、年金险。
        insurer: 保险公司名称，可留空。
        min_annual_premium: 年缴保费下限，单位元。
        max_annual_premium: 年缴保费上限，单位元。
        include_single_pay: 是否把趸交产品算进年缴保费条件。默认否。
        min_coverage_wan: 保额下限，单位万元。
        max_coverage_wan: 保额上限，单位万元。
        age: 被保险人年龄，只保留该年龄可投保的产品。
        max_waiting_days: 等待期上限，单位天，含本数。
        waiver: 是否含投保人豁免。不限制时不要传。
        coverage_period: 保障期限需包含的文字，例如终身或1年。
        exclude_coverage_periods: 要排除的保障期限，多个用顿号分隔，例如终身。
        keyword: 名称或亮点中的关键词。
        sort_by: annual_premium、coverage_amount 或 waiting_days。
        sort_order: asc 或 desc。
        limit: 返回条数，1 到 20。
    """
    category_list = _split(categories)
    excluded = _split(exclude_coverage_periods)
    payload = screen_products(
        categories=category_list or None,
        insurer=insurer or None,
        min_annual_premium=min_annual_premium,
        max_annual_premium=max_annual_premium,
        include_single_pay=include_single_pay,
        min_coverage_wan=min_coverage_wan,
        max_coverage_wan=max_coverage_wan,
        age=age,
        max_waiting_days=max_waiting_days,
        waiver=waiver,
        coverage_period=coverage_period or None,
        exclude_coverage_periods=excluded or None,
        keyword=keyword or None,
        sort_by=sort_by or "annual_premium",
        sort_order=sort_order or "asc",
        limit=limit or 8,
    )
    return _dump(payload)


def search_process_kb(query: str, top_k: int = 4) -> str:
    """检索投保、核保、犹豫期、理赔和销售合规演示知识库。

    Args:
        query: 用户关于流程或合规的问题原文。
        top_k: 返回段落数，建议 3 到 4。
    """
    return _dump(search_kb(query, top_k=top_k or 4))


def execute_intents(intents: list[str], query: str) -> list[dict]:
    """Run the structured tools for a routed turn and keep a display trace."""
    traces: list[dict] = []
    if "product_insight" in intents:
        names = mentioned_products(query)
        if names:
            arguments = {
                "mode": "lookup",
                "product_names": "、".join(item["name"] for item in names),
            }
            result = lookup_products(product_names=arguments["product_names"], query=query)
        else:
            categories = detect_categories(query)
            arguments = {
                "mode": "compare_market",
                "category": categories[0] if len(categories) == 1 else "",
                "aspect": _aspect(query),
            }
            result = compare_market(arguments["category"] or None, arguments["aspect"] or None)
        traces.append(
            {
                "name": "product_insight",
                "title": "产品洞见",
                "arguments": arguments,
                "result": result,
                "ok": bool(result.get("ok")),
            }
        )
    if "product_screen" in intents:
        arguments = extract_screen_args(query)
        result = screen_products(**_screen_kwargs(arguments))
        traces.append(
            {
                "name": "screen_products",
                "title": "产品筛选",
                "arguments": arguments,
                "result": result,
                "ok": bool(result.get("ok")),
            }
        )
    if "sales_process" in intents:
        arguments = {"query": query, "top_k": 4}
        result = search_kb(query, top_k=4)
        traces.append(
            {
                "name": "search_process_kb",
                "title": "业务流程检索",
                "arguments": arguments,
                "result": result,
                "ok": bool(result.get("ok")),
            }
        )
    return traces


def collect_products(traces: list[dict]) -> list[dict]:
    found: list[dict] = []
    seen: set[str] = set()
    for trace in traces:
        for product in trace["result"].get("products") or []:
            if product.get("id") and product["id"] not in seen:
                # Market comparisons can be long; keep detail lookups and screens.
                if trace["result"].get("type") == "market" and len(trace["result"].get("products") or []) > 8:
                    continue
                found.append(product)
                seen.add(product["id"])
    return found


def collect_passages(traces: list[dict]) -> list[dict]:
    passages: list[dict] = []
    for trace in traces:
        passages.extend(trace["result"].get("passages") or [])
    return passages


def _screen_kwargs(arguments: dict) -> dict:
    allowed = {
        "categories",
        "insurer",
        "min_annual_premium",
        "max_annual_premium",
        "include_single_pay",
        "min_coverage_wan",
        "max_coverage_wan",
        "age",
        "max_waiting_days",
        "waiver",
        "coverage_period",
        "exclude_coverage_periods",
        "keyword",
        "sort_by",
        "sort_order",
        "limit",
    }
    return {key: value for key, value in arguments.items() if key in allowed}


def _split(value: str) -> list[str]:
    if not value:
        return []
    parts = []
    for chunk in value.replace("，", "、").replace(",", "、").replace(" ", "、").split("、"):
        chunk = chunk.strip()
        if chunk and chunk not in parts:
            parts.append(chunk)
    return parts


def _aspect(query: str) -> str:
    for token in ("等待期", "保费", "豁免", "保额", "领取"):
        if token in query:
            return token
    return ""
