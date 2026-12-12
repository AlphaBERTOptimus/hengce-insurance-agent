"""英文报告只替换说法，不重新计算。缺翻译时保留中文。"""
from __future__ import annotations

from .brand import brand
from .snapshot_text import snapshot_lines

_ASSUMPTION_EN = {
    "living_years": "Years of household spending to cover",
    "consumption_ratio": "Share of living expenses attributed to the person who dies",
    "education_end_age": "Age until which education is funded",
    "ci_income_years": "Years of income replaced after a critical illness",
    "ci_treatment_reserve_yuan": "Critical-illness treatment reserve (CNY)",
    "final_expense_yuan": "One-off expense at death (CNY)",
    "discount": "Discounting",
}
_STATUS_EN = {
    "确认没有": "Confirmed none",
    "未知": "Unknown",
    "已确认": "Confirmed",
    "口述待确认": "Verbal, to verify",
}
_LINE_EN = {
    "房贷本金": "Mortgage principal",
    "其他负债本金": "Other debt principal",
    "教育支出合计": "Education total",
    "家庭日常支出准备": "Household living-expense reserve",
    "身故一次性费用": "One-off expense at death",
    "需求合计": "Total need",
    "可计入的可变现资产": "Liquid assets that count",
    "可计入的身故保障": "Life cover that counts",
    "抵扣合计": "Total offset",
    "重疾需求": "Critical-illness need",
    "可计入的重疾保障": "Critical-illness cover that counts",
    "重疾缺口": "Critical-illness gap",
}
_SCENARIO_EN = {"death": "death", "critical": "critical illness"}


def apply_language(result: dict, lang: str) -> dict:
    if lang != "en":
        return result
    result["banner"] = "Demo build. Fictional cases only."
    for key, label in _ASSUMPTION_EN.items():
        if key in result["assumptions"]:
            result["assumptions"][key]["label"] = label
            result["assumptions"][key]["tag"] = "Demo assumption"
    result["death"]["exclusive"] = "Death scenarios are mutually exclusive. Do not add them together."
    result["medical"]["note"] = "Medical items are a checklist only. This version does not calculate a medical sum insured."
    result["accident"]["note"] = "Accident items are a checklist only. This version does not calculate an accident sum insured."
    for block in (result["medical"], result["accident"]):
        for person in block["members"]:
            for row in person["items"]:
                row["status_label"] = _STATUS_EN.get(row["status_label"], row["status_label"])
    for group in (result["death"]["members"], result["critical"]["members"]):
        for item in group:
            for line in item["lines"]:
                line["label"] = _LINE_EN.get(line["label"], line["label"])
    result["document"] = _document(result)
    return result


def _document(result: dict) -> dict:
    summary = [
        result["banner"],
        "This file is a working paper for the broker to review. It is not advice to buy cover, it does not list products, and it does not give purchase instructions.",
        f"Case: {result['title']}",
        f"Rule version: {result['rule_version']}",
        f"Assumption version: {result['assumption_version']}",
        f"Input hash: {result['input_hash']}",
        f"Years of household spending covered this time: {result['death']['horizon_years']} (demo assumption)",
        "Priorities for this discussion:",
    ]
    if result.get("priorities"):
        for index, item in enumerate(result["priorities"], start=1):
            links = ", ".join(item["linked_scenarios"]) or "none"
            summary.append(
                f"{index}. {item['title']} | importance {item['importance']} | {item['urgency']} | {item['status']} | linked: {links}"
            )
            summary.append(f"Client note (recorded by the broker): {item['client_note'] or 'not recorded'}")
    else:
        summary.append("No priorities were recorded.")
    summary.append("Death scenarios (mutually exclusive; do not add them):")
    for item in result["death"]["members"]:
        summary.append(_scenario("death", item))
    summary.append("Critical illness:")
    for item in result["critical"]["members"]:
        summary.append(_scenario("critical illness", item))
    analysis = [
        "Amounts are in CNY. Unknown is not treated as zero.",
        "The mortgage principal and the monthly payment are not both counted.",
        "Education is not counted twice.",
        "Cover that ends before the scenario horizon is not counted.",
        "Items still to verify:",
    ]
    if result["pending"]:
        analysis.extend(item["message"] for item in result["pending"])
    else:
        analysis.append("Nothing is waiting to be verified.")
    analysis.append(result["medical"]["note"])
    analysis.append(result["accident"]["note"])
    appendix = ["The appendix uses exact CNY amounts. The talk value is only the final gap, rounded to 10,000 CNY."]
    for item in result["death"]["members"] + result["critical"]["members"]:
        appendix.append(f"{item['label']}: {item['formula']}")
        for line in item["lines"]:
            appendix.append(f"{item['label']} · {line['label']} · exact {line['exact_yuan']} CNY · {line['note']}")
        if item["gap_exact_yuan"]:
            appendix.append(
                f"{item['label']} final gap exact {item['gap_exact_yuan']} CNY; talk value {item['gap_talk_yuan']}."
            )
    appendix.append(f"Input hash: {result['input_hash']}")
    appendix.append("The input hash checks that this report matches the workbench input.")
    appendix.extend(snapshot_lines(result["input_snapshot"], "en"))
    return {"summary": summary, "analysis": analysis, "appendix": appendix}


_GAP_STATUS_EN = {
    "complete": "Complete",
    "not_applicable": "Not applicable",
    "provisional": "Provisional",
    "blocked": "To verify",
}


def _scenario(kind: str, item: dict) -> str:
    status = _GAP_STATUS_EN.get(item.get("status"), item.get("status"))
    if item.get("gap_exact_yuan"):
        return (
            f"{item['label']} {kind} gap: {item['gap_talk_yuan']} · on the current assumptions · see the detail; "
            f"status {status}."
        )
    shown = _GAP_STATUS_EN.get(item.get("status"), item.get("display"))
    return f"{item['label']} {kind}: {shown}."


def comparison_lines(rows: list[dict], lang: str) -> list[str]:
    if lang == "en":
        lines = [
            "Comparison (hypothetical)",
            "The extra amount is generic term life cover. It does not name a product or an insurer.",
        ]
        for row in rows:
            lines.append(
                f"{row['member']} {row['scenario']}: need {row['need']} / {row['variant_need']} CNY; "
                f"support {row['support']} / {row['variant_support']} CNY; "
                f"gap {row['gap']} / {row['variant_gap']} CNY; difference {row['gap_difference']} CNY."
            )
        lines.append("Medical and accident items stay a checklist. No amounts are calculated for them.")
        return lines
    lines = [
        "对比方案（假设）",
        "假设新增的是定期寿险保额，不对应任何产品或保险公司。",
    ]
    labels = {"death": "身故", "critical": "重疾"}
    for row in rows:
        kind = labels.get(row["scenario"], row["scenario"])
        lines.append(
            f"{row['member']}{kind}：需求 {row['need']} / {row['variant_need']} 元；"
            f"已有支持 {row['support']} / {row['variant_support']} 元；"
            f"缺口 {row['gap']} / {row['variant_gap']} 元；差额 {row['gap_difference']} 元。"
        )
    lines.append("医疗和意外仍只展示核对状态，不计算保额。")
    return lines


def signature(lang: str) -> str:
    return brand(lang)["signature"]
