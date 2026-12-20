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


def execute_routes(
    routes: list[tuple[str, str]], query: str, branch: str | None = None
) -> list[dict]:
    """Run one tool per route. Single domain (insurance); fund/wealth routes are gone."""
    traces: list[dict] = []
    for domain, intent in routes:
        if domain != "insurance":
            traces.append(
                {
                    "name": "global_refusal",
                    "title": "全局拒答",
                    "arguments": {"domain": domain},
                    "result": {
                        "ok": False,
                        "type": "skeleton",
                        "text": "基金、理财路由已删除，只做保险业务。",
                    },
                    "ok": False,
                }
            )
            continue
        traces.extend(execute_intents([intent], query, branch=branch))
    return traces


def skeleton_text(intent: str, query: str = "", refusal_redirect: str = "") -> str:
    """sales_support / insurance_trust / global_refusal 的骨架基础问答文本。"""
    if intent == "sales_support":
        return (
            "先接住客户的顾虑，再把事实说清，最后给一个低压力的下一步。"
            "话术只讲保障事实与合同条款，不承诺收益、不承诺理赔结果；"
            "把客户原话和场景发我，我按异议类型给一版可直接说的话术卡。"
        )
    if intent == "insurance_trust":
        return (
            "保险金信托是把保险金赔付进信托、再按约定分配给受益人的安排，"
            "常用于分期给付、防挥霍与债务隔离等场景；门槛、架构与分配方式因保司与信托安排而异，"
            "具体数字以标注来源的对照表为准、查不到标待核实。"
            "知全只做知识问答与场景模拟，不推荐具体信托公司、不代办设立。"
        )
    if intent == "global_refusal":
        redirect = refusal_redirect or "按预算和保障需求找几款保险产品，或先算一下家庭保障缺口"
        return f"这个问题超出知全的保险业务范围，我不能这样答。可以改问：「{redirect}」。"
    return ""


def execute_intents(
    intents: list[str], query: str, branch: str | None = None
) -> list[dict]:
    """Run the structured tools for a routed turn and keep a display trace.

    product_research 按 branch 分发：screen 走筛选工具，detail 走详情工具。
    """
    traces: list[dict] = []
    if "product_research" in intents:
        use_branch = branch or ("detail" if mentioned_products(query) else "screen")
        if use_branch == "detail":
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
                    "title": "产品研究·详情",
                    "arguments": arguments,
                    "result": result,
                    "ok": bool(result.get("ok")),
                }
            )
        else:
            arguments = extract_screen_args(query)
            result = screen_products(**_screen_kwargs(arguments))
            traces.append(
                {
                    "name": "screen_products",
                    "title": "产品研究·筛选",
                    "arguments": arguments,
                    "result": result,
                    "ok": bool(result.get("ok")),
                }
            )
    if "business_process" in intents:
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
    for intent, title in (
        ("sales_support", "销售支持"),
        ("insurance_trust", "保险金信托"),
        ("global_refusal", "全局拒答"),
    ):
        if intent in intents:
            traces.append(
                {
                    "name": intent,
                    "title": title,
                    "arguments": {"query": query},
                    "result": {"ok": True, "type": "skeleton", "text": skeleton_text(intent, query)},
                    "ok": True,
                }
            )
    return traces


def collect_products(traces: list[dict]) -> list[dict]:
    found: list[dict] = []
    seen: set[str] = set()
    for trace in traces:
        for product in trace["result"].get("products") or []:
            if product.get("id") and product["id"] not in seen:
                result_type = str(trace["result"].get("type") or "")
                if result_type.endswith("market") and len(trace["result"].get("products") or []) > 8:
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


def fund_insight_tool(mode: str = "lookup", product_names: str = "", fund_type: str = "", query: str = "") -> str:
    """查询演示基金详情，或按类型做样本对比。

    Args:
        mode: lookup 或 compare_market。
        product_names: 基金名称，多个用顿号分隔。
        fund_type: 股票型、混合型、债券型、货币型、指数型、QDII。可留空。
        query: 用户原话。可留空。
    """
    from .domains.fund import compare_funds, lookup_funds

    if mode == "compare_market":
        return _dump(compare_funds(fund_type or None))
    return _dump(lookup_funds(query=query, product_names=product_names))


def fund_screen_tool(
    fund_types: str = "",
    risk_level: str = "",
    min_return_1y: float | None = None,
    max_return_1y: float | None = None,
    min_return_3y: float | None = None,
    max_return_3y: float | None = None,
    max_drawdown: float | None = None,
    min_sharpe: float | None = None,
    max_management_fee: float | None = None,
    min_size_yi: float | None = None,
    max_size_yi: float | None = None,
    min_manager_tenure: int | None = None,
    sort_by: str = "return_1y",
    sort_order: str = "desc",
    limit: int = 8,
) -> str:
    """按收益、回撤、夏普、费率、规模、任职年限筛选演示基金。

    Args:
        fund_types: 基金类型，多个用顿号分隔。
        risk_level: R1 到 R5。
        min_return_1y: 近一年收益下限，单位百分比。
        max_return_1y: 近一年收益上限，单位百分比。
        min_return_3y: 近三年收益下限，单位百分比。
        max_return_3y: 近三年收益上限，单位百分比。
        max_drawdown: 最大回撤上限，单位百分比，正数。
        min_sharpe: 夏普比率下限。
        max_management_fee: 管理费上限，单位百分比。
        min_size_yi: 规模下限，单位亿元。
        max_size_yi: 规模上限，单位亿元。
        min_manager_tenure: 基金经理任职年限下限。
        sort_by: return_1y、return_3y、max_drawdown、sharpe、management_fee、size_yi。
        sort_order: asc 或 desc。
        limit: 返回条数。
    """
    from .domains.fund import screen_funds

    types = [item for item in fund_types.replace("，", "、").split("、") if item]
    return _dump(
        screen_funds(
            fund_types=types or None,
            risk_level=risk_level or None,
            min_return_1y=min_return_1y,
            max_return_1y=max_return_1y,
            min_return_3y=min_return_3y,
            max_return_3y=max_return_3y,
            max_drawdown=max_drawdown,
            min_sharpe=min_sharpe,
            max_management_fee=max_management_fee,
            min_size_yi=min_size_yi,
            max_size_yi=max_size_yi,
            min_manager_tenure=min_manager_tenure,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
        )
    )


def fund_process_tool(query: str, top_k: int = 4) -> str:
    """检索基金申购赎回、风险评估、适当性、冷静期和不得承诺收益的演示知识库。

    Args:
        query: 用户原话。
        top_k: 段落数。
    """
    from .domains.fund import search_fund_kb

    return _dump(search_fund_kb(query, top_k=top_k or 4))


def wealth_insight_tool(mode: str = "lookup", product_names: str = "", risk_grade: str = "", query: str = "") -> str:
    """查询演示理财产品，或按风险等级做样本对比。

    Args:
        mode: lookup 或 compare_market。
        product_names: 产品名称，多个用顿号分隔。
        risk_grade: R1 到 R5。可留空。
        query: 用户原话。可留空。
    """
    from .domains.wealth import compare_wealth, lookup_wealth

    if mode == "compare_market":
        return _dump(compare_wealth(risk_grade or None))
    return _dump(lookup_wealth(query=query, product_names=product_names))


def wealth_screen_tool(
    risk_grades: str = "",
    max_term_days: int | None = None,
    min_term_days: int | None = None,
    max_min_amount: float | None = None,
    min_benchmark: float | None = None,
    max_benchmark: float | None = None,
    open_type: str = "",
    sort_by: str = "benchmark_low",
    sort_order: str = "desc",
    limit: int = 8,
) -> str:
    """按风险等级、期限、业绩比较基准、起投金额和开放方式筛选演示理财。

    Args:
        risk_grades: R1 到 R5，多个用顿号分隔。
        max_term_days: 期限上限，天。
        min_term_days: 期限下限，天。
        max_min_amount: 起投金额上限，元。
        min_benchmark: 业绩比较基准下限的最低值，百分比。
        max_benchmark: 业绩比较基准下限的最高值，百分比。
        open_type: 开放式或封闭式。
        sort_by: benchmark_low 或 term_days 或 min_amount。
        sort_order: asc 或 desc。
        limit: 返回条数。
    """
    from .domains.wealth import screen_wealth

    grades = [item for item in risk_grades.replace("，", "、").split("、") if item]
    return _dump(
        screen_wealth(
            risk_grades=grades or None,
            max_term_days=max_term_days,
            min_term_days=min_term_days,
            max_min_amount=max_min_amount,
            min_benchmark=min_benchmark,
            max_benchmark=max_benchmark,
            open_type=open_type or None,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
        )
    )


def wealth_process_tool(query: str, top_k: int = 4) -> str:
    """检索理财购买、资管新规、双录和风险匹配的演示知识库。

    Args:
        query: 用户原话。
        top_k: 段落数。
    """
    from .domains.wealth import search_wealth_kb

    return _dump(search_wealth_kb(query, top_k=top_k or 4))


def plan_family_tool(query: str) -> str:
    """启动家庭保障规划。保额和保费由规则引擎计算，调用方不得改写。

    Args:
        query: 用户原话。画像不齐时只追问，不算缺口。
    """
    from .family.planner import plan_family

    result = plan_family(None, query, use_sample="示例家庭" in query or "三口之家" in query)
    return _dump(
        {
            "ok": True,
            "complete": result["complete"],
            "answer": result["answer"],
            "draft": result.get("draft", True),
        }
    )


def _aspect(query: str) -> str:
    for token in ("等待期", "保费", "豁免", "保额", "领取"):
        if token in query:
            return token
    return ""
