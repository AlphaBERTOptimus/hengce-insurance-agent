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
    if current.get("annual_budget"):
        gap["premium_budget"] = int(current["annual_budget"])
        gap["assumptions"] = list(gap["assumptions"]) + [
            f"本次年度保费预算改用口述年预算 {int(current['annual_budget'])} 元，不用家庭年收入的 10%。"
        ]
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
    if plan.get("profile", {}).get("sample"):
        draft = "草稿还带着水印，确认前不要发给客户。" if plan["draft"] else "顾问已确认，水印已去掉。"
        return f"已按规则为{plan['label']}排好方案。缺口、产品和报告都在下面。{draft}"
    return _explain_gap(plan)


def _explain_gap(plan: dict) -> str:
    profile = plan["profile"]
    gap = plan["gap"]
    by_role = {item["role"]: item for item in profile.get("members") or []}
    lines = ["已按规则测算家庭保险缺口。下面的金额都来自规则引擎。"]
    for note in profile.get("notes") or []:
        lines.append(note)
    for person in gap["members"]:
        member = by_role.get(person["role"], {})
        lines.append(_member_line(person, member))
    lines.append("产品只匹配仍有缺口的险种。已经覆盖的险种不再推荐。")
    allocation = plan.get("allocation") or {}
    picked = list(allocation.get("kept") or []) + list(allocation.get("deferred") or [])
    if picked:
        lines.append("仍有缺口、因此匹配了虚构演示产品：")
        for item in picked:
            flag = "纳入今年预算" if item.get("kept") else "超出年预算，先不纳入"
            lines.append(
                f"- {item.get('role')}{item.get('category')}：{item.get('name')}，"
                f"匹配保额{_wan(int(item.get('coverage') or 0))}，示例年缴{int(item.get('premium') or 0)}元（{flag}）。"
            )
    else:
        lines.append("四类缺口都已覆盖，没有新的产品需要匹配。")
    if plan["draft"]:
        lines.append("示例费率，非真实报价。不涉及保费收取或佣金。草稿还带着水印，确认前不要发给客户。")
    else:
        lines.append("示例费率，非真实报价。不涉及保费收取或佣金。顾问已确认，水印已去掉。")
    return "\n".join(lines)


def _member_line(person: dict, member: dict) -> str:
    gender = person.get("gender") or ""
    assumed = "，性别按女性估算" if member.get("gender_assumed") else ""
    bits = [_coverage_phrase(person, member, kind, label) for kind, label in (
        ("medical", "医疗"),
        ("term_life", "定期寿险"),
        ("critical", "重疾险"),
        ("accident", "意外险"),
    )]
    return f"{person['role']}（{person['age']}岁，{gender}{assumed}）：" + "；".join(bits) + "。"


def _coverage_phrase(person: dict, member: dict, kind: str, label: str) -> str:
    recommended = int(person["recommended"][kind])
    if kind == "medical":
        if member.get("existing_medical"):
            return "医疗已覆盖，不再推荐"
        return f"医疗缺口{_wan(recommended)}"
    existing = int(member.get({"term_life": "existing_life", "critical": "existing_ci", "accident": "existing_accident"}[kind]) or 0)
    child = bool(member.get("is_child") or person["role"] in {"子女", "儿子", "女儿", "孩子"})
    if kind == "term_life" and child:
        return "定期寿险不配置"
    if recommended <= 0 and existing > 0:
        return f"{label}已覆盖（已有{_wan(existing)}），不再推荐"
    if existing > 0:
        return f"{label}建议缺口{_wan(recommended)}（已有{_wan(existing)}，已从三种口径里扣除）"
    return f"{label}建议缺口{_wan(recommended)}"


def _wan(amount: int) -> str:
    if amount % 10_000 == 0:
        return f"{amount // 10_000}万"
    if abs(amount) < 10_000:
        return f"{amount}元"
    return f"{amount / 10_000:.2f}万"


def _trace(name: str, title: str, arguments: dict) -> dict:
    return {"name": name, "title": title, "arguments": arguments, "ok": True, "result": {"ok": True}}
