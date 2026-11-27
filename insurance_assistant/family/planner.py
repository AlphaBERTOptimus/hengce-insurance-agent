"""Run the five family-plan skills in order. Numbers are only copied, never recomputed here."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from .catalog import allocate_budget, match_member
from .compliance import check_plan, standard_statements
from .gap import calculate_gap
from .pdf_report import build_pdf
from .profile import empty_profile, merge_utterance, missing_question, sample_family

PLAN_DIR = Path("/tmp/hengce-plans")


def plan_family(
    profile: dict | None,
    text: str,
    *,
    use_sample: bool = False,
    draft: bool = True,
    advisor_name: str | None = None,
    plan_id: str | None = None,
    market: str = "cn",
    currency: str = "CNY",
) -> dict:
    if market == "hk":
        return _plan_hong_kong(
            profile,
            text,
            use_sample=use_sample,
            draft=draft,
            advisor_name=advisor_name,
            plan_id=plan_id,
            currency=currency if currency in {"HKD", "USD"} else "HKD",
        )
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


def _plan_hong_kong(
    profile: dict | None,
    text: str,
    *,
    use_sample: bool,
    draft: bool,
    advisor_name: str | None,
    plan_id: str | None,
    currency: str,
) -> dict:
    from .hk import allocate_hk, comparisons_for, match_hk_member, sample_hk_family, savings_for

    if use_sample or "示例家庭" in text or "三口之家" in text:
        current = sample_hk_family()
    elif profile and profile.get("members") and profile.get("household_income"):
        current = profile
    else:
        current = merge_utterance(profile or empty_profile(), text)
    question = missing_question(current)
    skills = [_trace("collect_family_profile", "畫像採集", {"complete": question is None, "market": "hk"})]
    if question:
        return {
            "complete": False,
            "profile": current,
            "answer": "請用「示例家庭規劃」載入虛構跨境家庭，或由顧問補上家庭年收入、成員、按揭和現有保障。",
            "skills": skills,
            "draft": True,
        }
    gap = calculate_gap(current, market="hk")
    skills.append(_trace("calculate_protection_gap", "缺口測算", {"premium_budget": gap["premium_budget"], "currency": "HKD"}))
    matches = []
    for person in gap["members"]:
        matches.extend(match_hk_member(person))
    allocation = allocate_hk(matches, gap["premium_budget"])
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    comparisons = comparisons_for(gap)
    savings = savings_for({"age": husband["age"], "gender": husband["gender"], "role": "丈夫"}, 5)
    skills.append(
        _trace(
            "match_family_products",
            "產品匹配",
            {"kept": len(allocation["kept"]), "deferred": len(allocation["deferred"]), "savings": len(savings)},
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
        "market": "hk",
        "currency": currency,
        "base_currency": "HKD",
        "label": current.get("label") or "顧問錄入的虛構畫像",
        "profile": current,
        "gap": gap,
        "allocation": allocation,
        "comparisons": comparisons,
        "savings": savings,
        "methods": ["double_ten", "human_life", "survivor"],
        "advisor_name": advisor_name or "",
        "confirmed_at": confirmed_at,
        "statements": standard_statements(draft=draft, market="hk"),
    }
    compliance = check_plan(plan, draft=draft)
    plan["compliance"] = compliance
    skills.append(_trace("check_family_compliance", "合規檢查", {"ok": compliance["ok"]}))
    if not compliance["ok"]:
        return {
            "complete": False,
            "profile": current,
            "answer": "合規檢查未通過，沒有生成報告。",
            "skills": skills,
            "plan": plan,
            "draft": draft,
        }
    pdf_path = PLAN_DIR / f"{plan_id}.pdf"
    build_pdf(plan, pdf_path)
    skills.append(_trace("build_family_report", "報告生成", {"pdf": pdf_path.name, "draft": draft, "market": "hk"}))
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
    if plan.get("market") == "hk":
        draft = "草稿仍有水印，確認前不得發給客戶。" if plan["draft"] else "持牌顧問已確認，水印已去掉。"
        return f"已按規則為{plan['label']}排好方案。缺口、產品和報告都在下面。{draft}"
    draft = "草稿还带着水印，确认前不要发给客户。" if plan["draft"] else "顾问已确认，水印已去掉。"
    return f"已按规则为{plan['label']}排好方案。缺口、产品和报告都在下面。{draft}"


def _trace(name: str, title: str, arguments: dict) -> dict:
    return {"name": name, "title": title, "arguments": arguments, "ok": True, "result": {"ok": True}}
