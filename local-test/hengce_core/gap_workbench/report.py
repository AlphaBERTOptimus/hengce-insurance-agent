"""把引擎结果整理成一份能读的报告结构。

只抄写引擎已经算出的数字；三种口径对照与敏感性在引擎里算好后传入。
首页示例、工作台报告页、PDF 共用这一份结构，数字同源。
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .model import talk_str, yuan_str

_NEED_LABELS = ("房贷本金", "其他负债本金", "教育支出合计", "家庭日常支出准备", "身故一次性费用")
_SUPPORT_LABELS = ("可计入的可变现资产", "可计入的身故保障")
_CI_NEED = ("重疾需求",)
_CI_SUPPORT = ("可计入的重疾保障",)


def _d(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def _pct(part: Decimal, total: Decimal) -> str:
    if total <= 0:
        return "—"
    value = (part / total * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{value}%"


_PLAIN_NOTES = {
    "房贷本金": "房贷还剩的本金，只算本金，月供不重复算。",
    "其他负债本金": "房贷之外的借款本金。",
    "教育支出合计": "孩子教育准备到设定年龄，未包含在日常支出里的部分。",
    "身故一次性费用": "丧葬等一次性费用，默认数字可以改。",
    "可计入的可变现资产": "能动用的存款等资产，已减去指定用于教育的部分。",
    "可计入的身故保障": "已有身故保障中，期限覆盖这个情景的部分。",
    "可计入的重疾保障": "已有重疾保障中，期限覆盖这个情景的部分。",
}


def _items(lines: list[dict], labels: tuple, total: Decimal) -> list[dict]:
    by_label = {line["label"]: line for line in lines}
    out = []
    for label in labels:
        line = by_label.get(label)
        if not line:
            continue
        amount = _d(line["exact_yuan"])
        note = _PLAIN_NOTES.get(label, line["note"])
        if label == "家庭日常支出准备":
            note = (
                "其他成员的收入已覆盖日常支出，这一项不用再准备。"
                if amount == 0
                else "收入中断后，日常支出减去其他成员收入，差额按保障年数准备。"
            )
        if label == "重疾需求":
            note = "治疗储备加收入补偿年数，不抵扣寿险、医疗和意外保障。"
        out.append({
            "label": label,
            "exact_yuan": line["exact_yuan"],
            "talk": talk_str(amount),
            "share": _pct(amount, total),
            "note": note,
        })
    return out


def _scenario(item: dict, kind: str) -> dict:
    base = {
        "member_id": item["member_id"],
        "label": item["label"],
        "kind": kind,
        "status": item["status"],
        "display": item["display"],
        "gap_talk_yuan": item.get("gap_talk_yuan"),
        "need_items": [],
        "support_items": [],
        "need_talk": None,
        "support_talk": None,
        "coverage_share": None,
        "conclusion": "",
    }
    if not item.get("gap_exact_yuan"):
        base["conclusion"] = (
            "这个情景不适用，不是缺口为 0。" if item["status"] == "not_applicable"
            else "还有没核实的信息，本次不算缺口，未知不会当成 0。"
        )
        return base
    need = _d(item["need_exact_yuan"])
    support = _d(item["offset_exact_yuan"])
    gap = _d(item["gap_exact_yuan"])
    if kind == "death":
        base["need_items"] = _items(item["lines"], _NEED_LABELS, need)
        base["support_items"] = _items(item["lines"], _SUPPORT_LABELS, support)
    else:
        base["need_items"] = _items(item["lines"], _CI_NEED, need)
        base["support_items"] = _items(item["lines"], _CI_SUPPORT, support)
    base["need_talk"] = talk_str(need)
    base["support_talk"] = talk_str(support)
    base["coverage_share"] = _pct(support, need)
    if gap == 0:
        base["conclusion"] = f"按当前假设，已有支持 {talk_str(support)} 已覆盖需求 {talk_str(need)}，这个情景没有缺口。"
    elif support > 0:
        base["conclusion"] = (
            f"需求 {talk_str(need)}，已有支持覆盖了 {_pct(support, need)}（{talk_str(support)}），"
            f"还差 {item['gap_talk_yuan']}。"
        )
    else:
        base["conclusion"] = f"需求 {talk_str(need)}，目前没有可计入的支持，缺口就是全部的 {item['gap_talk_yuan']}。"
    return base


def build_report(norm: dict, evaluated: dict, compare: list, sensitivity: dict,
                 crosscheck: list) -> dict:
    household = norm["household"]
    assumptions = norm["assumptions"]

    def money(field: dict) -> str:
        if field["status"] == "confirmed_absent":
            return "确认没有"
        if field["status"] == "unknown":
            return "待核实"
        return talk_str(field["yuan"])

    profile = {
        "members": [
            {
                "label": m["label"],
                "age": m["age"],
                "income": money(m["annual_income"]),
                "life_cover": money(m["life"]),
                "critical_cover": money(m["critical"]),
            }
            for m in norm["members"]
        ],
        "living_expense": money(household["living_expense"]),
        "mortgage_balance": money(household["mortgage_balance"]),
        "liquid_assets": money(household["liquid_assets"]),
    }
    death = [_scenario(item, "death") for item in evaluated["death"]]
    critical = [_scenario(item, "critical") for item in evaluated["critical"]]
    ratio_pct = (assumptions["consumption_ratio"] * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    assumption_lines = [
        f"家庭日常支出按 {assumptions['living_years']} 年准备，身故成员本人消费占日常支出的 {ratio_pct}% 先扣掉，其余靠其他成员收入和这笔准备金。",
        f"子女教育准备到 {assumptions['education_end_age']} 岁；已经包含在日常支出里的教育费不重复计算。",
        "房贷只算本金，不和月供重复计算；日常支出里含月供的，先扣掉年供再算本金。",
        f"重疾按治疗储备 {talk_str(assumptions['ci_treatment_reserve_yuan'])} 加 {assumptions['ci_income_years']} 年个人收入估算，不抵扣寿险、医疗和意外保障。",
        "已有保障只有覆盖到情景期限才计入；期限不够或没核实的，不计入，也不当成 0。",
        "金额没有折现，也没有计入通货膨胀；数字是参考缺口，不是必须买到的保额。以上假设都可以按客户情况调整后重算。",
    ]
    not_counted = [
        "医疗和意外只核对责任是否齐全，本次不计算保额缺口。",
        "失能（长期不能工作）的收入损失没有单独计算。",
        "赡养父母、社保遗属待遇、年金和已交保费没有计入抵扣。",
        "身故一次性费用目前按 " + talk_str(assumptions["final_expense_yuan"]) + " 计，需要时可以改。",
    ]
    return {
        "profile": profile,
        "death": death,
        "critical": critical,
        "crosscheck": crosscheck,
        "assumptions": assumption_lines,
        "sensitivity": sensitivity,
        "not_counted": not_counted,
        "next_steps": _next_steps(death, critical, evaluated),
    }


def _next_steps(death: list, critical: list, evaluated: dict) -> list[str]:
    steps = []
    gaps = [s for s in death + critical if s["gap_talk_yuan"] and s["gap_talk_yuan"] != "0万元"]
    if gaps:
        biggest = max(gaps, key=lambda s: _d(s["need_talk"].replace("万元", "")) if s["need_talk"] else Decimal(0))
        steps.append(
            "先补最大的缺口：按当前假设，先讨论定期寿险和重疾险这两类保障的额度思路，"
            "额度参照上面的缺口和三种口径对照，不必一次补满，可以分步。"
        )
        steps.append("预算有限时先保主要收入来源，再保配偶；医疗责任先核对齐全，再谈额度。")
    else:
        steps.append("按当前假设主要情景没有缺口，下一步是核对医疗和意外责任是否齐全，并定期复核假设。")
    pending_check = any(
        row["status"] in ("unknown", "stated_pending")
        for block in (evaluated["medical"], evaluated["accident"])
        for person in block["members"] for row in person["items"]
    )
    if pending_check:
        steps.append("医疗和意外还有没核对完的责任，先逐项确认，再决定要不要补充。")
    steps.append("已有保单不要先退保：先核对责任、等待期和现金价值，新保障生效后再决定旧的去留。")
    steps.append("面谈时逐项确认：收入、支出、房贷和已有保障的数字对不对，保障年数和教育准备到几岁是否符合这个家庭的想法。")
    return steps


def report_lines(report: dict) -> list[str]:
    """给 PDF 明细页的纯文本版，与网页同一份结构。"""
    lines = ["报告解读："]
    for scenario in report["death"] + report["critical"]:
        kind = "身故" if scenario["kind"] == "death" else "重疾"
        lines.append(f"{scenario['label']} · {kind}情景：{scenario['conclusion']}")
        for item in scenario["need_items"]:
            lines.append(f"  需求 · {item['label']} {item['talk']}（占需求 {item['share']}）。{item['note']}")
        for item in scenario["support_items"]:
            lines.append(f"  支持 · {item['label']} {item['talk']}。{item['note']}")
    if report["crosscheck"]:
        lines.append("三种口径对照（身故，均为扣除已有身故保障后的缺口）：")
        for row in report["crosscheck"]:
            lines.append(
                f"  {row['label']}：双十原则 {row['double_ten']}；生命价值法 {row['human_life']}；"
                f"遗属需求法（本报告口径）{row['survivor']}；三者中位数 {row['median']}。"
            )
        lines.append("三种口径差多少，来自假设不同，不是算错。选哪一档由经纪人和客户一起定。")
    lines.append("测算假设：")
    lines.extend(f"  {line}" for line in report["assumptions"])
    lines.append("假设变了，缺口怎么变：")
    for row in report["sensitivity"].get("rows", []):
        lines.append(f"  {row['label']}：{row['detail']}")
    lines.append("这次没有计入的：")
    lines.extend(f"  {line}" for line in report["not_counted"])
    lines.append("结论与下一步：")
    lines.extend(f"  {index}. {line}" for index, line in enumerate(report["next_steps"], start=1))
    return lines
