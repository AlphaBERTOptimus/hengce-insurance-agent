"""Run the five family-plan skills in order. Numbers are only copied, never recomputed here."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from .catalog import allocate_budget, match_member
from .compliance import check_plan, standard_statements
from .gap import calculate_gap
from .pdf_report import yuan_text
from .pdf_report import build_pdf
from .profile import empty_profile, merge_utterance, missing_question, sample_family

PLAN_DIR = Path("/tmp/hengce-plans")
METHOD_TITLES = {
    "double_ten": "双十原则",
    "human_life": "生命价值法",
    "survivor": "遗属需求法",
}
KIND_TITLES = {
    "term_life": "定期寿险",
    "critical": "重疾险",
    "medical": "医疗险",
    "accident": "意外险",
}


def plan_family(
    profile: dict | None,
    text: str,
    *,
    use_sample: bool = False,
    draft: bool = True,
    advisor_name: str | None = None,
    plan_id: str | None = None,
) -> dict:
    if use_sample or "示例家庭" in text or "三口之家" in text:
        current = sample_family()
    else:
        current = merge_utterance(profile or empty_profile(), text)
    question = missing_question(current)
    skills = [_trace("collect_family_profile", "画像采集", {"complete": question is None})]
    if question:
        return {
            "complete": False,
            "profile": current,
            "answer": question + " 也可以直接说「用示例家庭做家庭保障规划」。",
            "skills": skills,
            "draft": True,
        }

    gap = calculate_gap(current)
    skills.append(_trace("calculate_protection_gap", "缺口测算", {"premium_budget": gap["premium_budget"]}))
    matches = []
    for person in gap["members"]:
        matches.extend(match_member(person))
    allocation = allocate_budget(matches, gap["premium_budget"])
    skills.append(
        _trace(
            "match_family_products",
            "产品匹配",
            {"kept": len(allocation["kept"]), "deferred": len(allocation["deferred"])},
        )
    )
    plan_id = plan_id or uuid.uuid4().hex[:12]
    confirmed_at = None
    if not draft:
        confirmed_at = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    plan = {
        "id": plan_id,
        "sample": True,
        "draft": draft,
        "label": current.get("label") or "顾问录入的虚构画像",
        "profile": current,
        "gap": gap,
        "allocation": allocation,
        "methods": ["double_ten", "human_life", "survivor"],
        "advisor_name": advisor_name or "",
        "confirmed_at": confirmed_at,
        "statements": standard_statements(draft=draft),
    }
    compliance = check_plan(plan, draft=draft)
    plan["compliance"] = compliance
    skills.append(_trace("check_family_compliance", "合规检查", {"ok": compliance["ok"]}))
    if not compliance["ok"]:
        return {
            "complete": False,
            "profile": current,
            "answer": "合规检查未通过，没有生成报告。",
            "skills": skills,
            "plan": plan,
            "draft": draft,
        }
    pdf_path = PLAN_DIR / f"{plan_id}.pdf"
    build_pdf(plan, pdf_path)
    skills.append(_trace("build_family_report", "报告生成", {"pdf": pdf_path.name, "draft": draft}))
    return {
        "complete": True,
        "profile": current,
        "answer": _explain(plan),
        "skills": skills,
        "plan": plan,
        "pdf_path": str(pdf_path),
        "draft": draft,
    }


def _explain(plan: dict) -> str:
    gap = plan["gap"]
    lines = [
        "家庭保障规划已按规则算完。下面的金额都来自测算模块，我不会另算一版。",
        f"画像：{plan['label']}。家庭年收入 {yuan_text(plan['profile']['household_income'])}，"
        f"房贷 {yuan_text(plan['profile']['mortgage'])}。",
        f"双十原则给出的年度保费预算是 {gap['premium_budget']} 元（家庭年收入的 10%）。",
    ]
    for method, title in METHOD_TITLES.items():
        total = gap["household"][method]["term_life"]
        lines.append(f"{title}的全家定期寿险缺口合计 {yuan_text(total)}。三种口径的明细在报告里，逐人列出。")
    lines.append("建议保额取三种口径的中位数，再取整到 10 万元。医疗险按没有则建议 200 万元。")
    allocation = plan["allocation"]
    if allocation["kept"]:
        lines.append("预算内匹配到的虚构产品和示例年缴：")
        for item in allocation["kept"]:
            lines.append(
                f"- {item['role']} · {item['name']} · 保额 {yuan_text(item['coverage'])} · 示例年缴 {item['premium']} 元。"
                "示例费率，非真实报价。"
            )
    lines.append(
        f"示例年缴合计 {allocation['spent']} 元，预算剩余 {allocation['remaining']} 元。"
        "超出预算的项目写在报告第七页，没有被删成零需求。"
    )
    lines.append("若需替换已有保单，请勿先退保。")
    lines.append("这是给持牌中介顾问的底稿，不构成投保建议，不涉及保费收取或佣金。")
    if plan["draft"]:
        lines.append("报告每页都有水印「草稿，不得发给客户」。顾问确认后才会去掉水印。")
    else:
        lines.append(f"顾问 {plan['advisor_name']} 已确认，水印已去除。")
    return "\n".join(lines)


def _trace(name: str, title: str, arguments: dict) -> dict:
    return {"name": name, "title": title, "arguments": arguments, "ok": True, "result": {"ok": True}}
