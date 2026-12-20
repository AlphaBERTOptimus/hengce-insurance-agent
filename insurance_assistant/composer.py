"""Chinese answers composed directly from tool JSON.

Offline mode uses this so the demo still speaks in complete sentences.
Online mode prefers the model's prose, and falls back here if the model
returns nothing useful.
"""

from __future__ import annotations

from .schema import INTENT_LABELS, Decision

DISCLAIMER = (
    "以上内容基于虚构演示产品和演示知识库，不构成投保建议、收益承诺或法律意见。"
    "正式销售以条款、投保单和持牌机构的合规要求为准。"
)


def compose(decision: Decision, traces: list[dict]) -> str:
    if decision.needs_clarification:
        return decision.clarifying_question or "能再说具体一点吗？例如产品名、险种或预算。"

    blocks: list[str] = []
    labels = "、".join(INTENT_LABELS[item] for item in decision.ordered_intents())
    if labels:
        blocks.append(f"这一问落在{labels}。下面只使用演示样本和演示知识库里的内容。")

    for trace in traces:
        result = trace["result"]
        if result.get("type") == "screen":
            blocks.append(_screen(result))
        elif result.get("type") == "lookup":
            blocks.append(_lookup(result))
        elif result.get("type") == "market":
            blocks.append(_market(result))
        elif result.get("type") == "kb":
            blocks.append(_kb(result))
        elif result.get("type") == "skeleton":
            blocks.append(str(result.get("text") or ""))
        elif result.get("type") == "fund_screen":
            blocks.append(_fund_screen(result))
        elif result.get("type") == "fund_lookup":
            blocks.append(_fund_lookup(result))
        elif result.get("type") == "fund_market":
            blocks.append(_fund_market(result))
        elif result.get("type") == "wealth_screen":
            blocks.append(_wealth_screen(result))
        elif result.get("type") == "wealth_lookup":
            blocks.append(_wealth_lookup(result))
        elif result.get("type") == "wealth_market":
            blocks.append(_wealth_market(result))
    blocks.append(DISCLAIMER)
    return "\n\n".join(block for block in blocks if block.strip())


def _money(value: float | int | None) -> str:
    if value is None:
        return "—"
    return f"{int(value):,}"


def _coverage(value) -> str:
    if value is None:
        return "保额按现金价值或领取金额演示，不是定额身故保额"
    return f"{value:g} 万"


def _waiver(value: bool) -> str:
    return "含投保人豁免" if value else "不含豁免"


def _product_line(product: dict) -> str:
    return (
        f"**{product['name']}**（{product['insurer']}，{product['category']}）"
        f"演示价格 {_money(product['annual_premium'])} 元"
        f"（{product['premium_basis']}）。"
        f"保额 {_coverage(product['coverage_amount_wan'])}，"
        f"保障 {product['coverage_period']}，{product['pay_period']}，"
        f"等待期 {product['waiting_days']} 天，{_waiver(product['waiver'])}，"
        f"投保年龄 {product['min_issue_age']}–{product['max_issue_age']} 岁。"
    )


def _screen(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "筛选没有执行。")
    filters = _filter_sentence(result.get("filters", {}))
    lines = [f"按这些条件筛选：{filters}。共 {result['matched']} 款。"]
    for note in result.get("notes") or []:
        lines.append(note)
    if not result["products"]:
        lines.append("演示库里没有同时满足的产品。可以把保费或年龄放宽后再筛。")
        return "\n".join(lines)
    if result.get("omitted"):
        lines.append(f"下面列出前 {result['returned']} 款，还有 {result['omitted']} 款未展开。")
    for index, product in enumerate(result["products"], start=1):
        lines.append(f"{index}. {_product_line(product)} {product['suitable_for']}。")
    return "\n".join(lines)


def _filter_sentence(filters: dict) -> str:
    parts: list[str] = []
    if filters.get("categories"):
        parts.append("险种「" + "、".join(filters["categories"]) + "」")
    if filters.get("max_annual_premium") is not None:
        parts.append(f"年缴保费不高于 {_money(filters['max_annual_premium'])} 元")
    if filters.get("min_annual_premium") is not None:
        parts.append(f"年缴保费不低于 {_money(filters['min_annual_premium'])} 元")
    if filters.get("min_coverage_wan") is not None:
        parts.append(f"保额不低于 {filters['min_coverage_wan']:g} 万")
    if filters.get("age") is not None:
        parts.append(f"被保险人 {filters['age']} 岁能投保")
    if filters.get("waiver") is True:
        parts.append("含豁免")
    if filters.get("waiver") is False:
        parts.append("不含豁免")
    if filters.get("max_waiting_days") is not None:
        parts.append(f"等待期不超过 {filters['max_waiting_days']} 天")
    if filters.get("coverage_period"):
        parts.append(f"保障期限含「{filters['coverage_period']}」")
    if filters.get("exclude_coverage_periods"):
        parts.append("排除" + "、".join(filters["exclude_coverage_periods"]))
    order = "从高到低" if filters.get("sort_order") == "desc" else "从低到高"
    field = {
        "annual_premium": "年缴保费",
        "coverage_amount": "保额",
        "waiting_days": "等待期",
    }.get(filters.get("sort_by") or "annual_premium", "年缴保费")
    parts.append(f"按{field}{order}")
    return "，".join(parts) if parts else "未设置额外阈值"


def _lookup(result: dict) -> str:
    if not result.get("ok"):
        if result.get("candidates"):
            names = "、".join(item["name"] for item in result["candidates"][:6])
            return f"没有唯一产品。相近的演示产品有：{names}。请指定其中一款。"
        return result.get("error", "没有找到产品。")
    lines = []
    for product in result["products"]:
        lines.append(_product_line(product))
        lines.append(product["coverage_summary"])
        lines.append("亮点：" + "；".join(product["highlights"]) + "。")
        lines.append("责任免除（演示表述）：" + "；".join(product["exclusions"]) + "。")
        if product.get("sales_cautions"):
            lines.append("销售时注意：" + "".join(product["sales_cautions"]))
    return "\n".join(lines)


def _market(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "无法做样本对比。")
    premium = result["premium"]
    lines = [
        f"样本库「{result['category']}」共 {result['count']} 款。"
        f"年缴演示保费从 {_money(premium['min'])} 元到 {_money(premium['max'])} 元，"
        f"中位数 {_money(premium['median'])} 元。"
        f"含豁免的有 {result['waiver_count']} 款。"
        f"等待期取值：{'、'.join(str(item) for item in result['waiting_days'])} 天。"
    ]
    lines.append("这只是演示样本的分布，不是市场份额。")
    for row in result["by_category"]:
        span = row["premium"]
        lines.append(
            f"- {row['category']} {row['count']} 款，年缴约 {_money(span['min'])}–{_money(span['max'])} 元，"
            f"等待期 {row['waiting_days_min']}–{row['waiting_days_max']} 天。"
        )
    return "\n".join(lines)


def _fund_screen(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "基金筛选没有执行。")
    lines = [f"基金样本筛到 {result['matched']} 只。收益和回撤都是虚构演示数字，不是承诺。"]
    for index, product in enumerate(result["products"], start=1):
        lines.append(
            f"{index}. **{product['name']}**（{product['company']}，{product['fund_type']}，{product['risk_level']}）"
            f"近一年 {product['return_1y']}%，近三年 {product['return_3y']}%，"
            f"最大回撤 {product['max_drawdown']}%，夏普 {product['sharpe']}，"
            f"管理费 {product['management_fee']}%，规模 {product['size_yi']} 亿，"
            f"{product['manager']}任职 {product['manager_tenure_years']} 年。"
        )
    return "\n".join(lines)


def _fund_lookup(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "没有找到基金。")
    lines = []
    for product in result["products"]:
        lines.append(_fund_screen({"ok": True, "matched": 1, "products": [product]}).split("\n", 1)[-1])
        if product.get("summary"):
            lines.append(product["summary"])
        if product.get("sales_cautions"):
            lines.append("销售时注意：" + "".join(product["sales_cautions"]))
    return "\n".join(lines)


def _fund_market(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "无法对比基金。")
    span = result.get("return_1y") or {}
    lines = [
        f"演示基金库「{result['fund_type']}」共 {result['count']} 只。"
        f"近一年收益从 {span.get('min')}% 到 {span.get('max')}%，中位数 {span.get('median')}%。",
        result.get("note") or "",
    ]
    for row in result.get("by_type") or []:
        ret = row["return_1y"]
        lines.append(
            f"- {row['fund_type']} {row['count']} 只，近一年 {ret['min']}%–{ret['max']}%，"
            f"样本里最大的回撤 {row['drawdown_max']}%。"
        )
    return "\n".join(line for line in lines if line)


def _wealth_screen(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "理财筛选没有执行。")
    lines = [f"理财样本筛到 {result['matched']} 款。业绩比较基准是演示区间，不是承诺收益。"]
    for index, product in enumerate(result["products"], start=1):
        lines.append(
            f"{index}. **{product['name']}**（{product['issuer']}，{product['risk_grade']}，{product['open_type']}）"
            f"期限 {product['term_days']} 天，业绩比较基准 {product['benchmark_low']}%–{product['benchmark_high']}%，"
            f"起投 {_money(product['min_amount'])} 元，{product['product_type']}。"
        )
    return "\n".join(lines)


def _wealth_lookup(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "没有找到理财产品。")
    lines = []
    for product in result["products"]:
        lines.append(_wealth_screen({"ok": True, "matched": 1, "products": [product]}).split("\n", 1)[-1])
        if product.get("summary"):
            lines.append(product["summary"])
        if product.get("sales_cautions"):
            lines.append("销售时注意：" + "".join(product["sales_cautions"]))
    return "\n".join(lines)


def _wealth_market(result: dict) -> str:
    if not result.get("ok"):
        return result.get("error", "无法对比理财。")
    lines = [f"演示理财库「{result['risk_grade']}」共 {result['count']} 款。", result.get("note") or ""]
    for row in result.get("by_grade") or []:
        lines.append(
            f"- {row['risk_grade']} {row['count']} 款，业绩比较基准下限 "
            f"{row['benchmark_low_min']}%–{row['benchmark_low_max']}%。"
        )
    return "\n".join(line for line in lines if line)


def _kb(result: dict) -> str:
    passages = result.get("passages") or []
    if not passages:
        return "演示知识库里没有直接对应的段落。建议改问投保、健康告知、犹豫期、理赔、双录或适当性。"
    lines = ["相关流程和合规要求，以下摘自演示知识库："]
    for passage in passages[:3]:
        lines.append(
            f"- 来源：{passage['doc']} · {passage['title']}。{passage['excerpt']}"
        )
    lines.append("引用时请以上面的文件名为准，不要补充知识库里没有的文号。")
    return "\n".join(lines)
