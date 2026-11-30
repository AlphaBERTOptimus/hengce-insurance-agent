"""LLM intent classifier. Few-shot text comes from the intent catalog."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from .config import Settings
from .factory import build_model
from .prompts import ROUTER_SYSTEM, router_user_prompt
from .schema import Decision


class IntentDecisionModel(BaseModel):
    """Thirteen routes: seven insurance intents, plus screen, insight, and process for fund and wealth."""

    insurance_insight: bool = Field(description="保险·产品洞见")
    insurance_screen: bool = Field(description="保险·产品筛选")
    insurance_process: bool = Field(description="保险·业务流程")
    insurance_family_plan: bool = Field(description="保险·家庭保障规划")
    insurance_claims_qa: bool = Field(description="保险·理赔问答")
    insurance_clause_compare: bool = Field(description="保险·条款对比")
    insurance_underwriting_screen: bool = Field(description="保险·核保初筛")
    fund_insight: bool = Field(description="基金·产品洞见")
    fund_screen: bool = Field(description="基金·产品筛选")
    fund_process: bool = Field(description="基金·申赎与合规")
    wealth_insight: bool = Field(description="理财·产品洞见")
    wealth_screen: bool = Field(description="理财·产品筛选")
    wealth_process: bool = Field(description="理财·购买与合规")
    needs_clarification: bool = Field(description="信息不足或应当拒答时为 true，此时全部意图都要是 false")
    clarifying_question: str = Field(description="需要澄清时的一句中文追问，否则空字符串")
    confidence: float = Field(description="0 到 1")
    rationale: str = Field(description="一句中文，说明为什么这样路由")


async def classify_llm(
    settings: Settings,
    query: str,
    history: list[dict] | None = None,
    domain_lock: str | None = None,
) -> Decision:
    from agentscope.agent import Agent, InjectionConfig, ReActConfig
    from agentscope.message import UserMsg

    agent = Agent(
        name="意图路由",
        system_prompt=ROUTER_SYSTEM,
        model=build_model(
            settings,
            temperature=settings.router_temperature,
            max_tokens=700,
            stream=False,
        ),
        react_config=ReActConfig(max_iters=5),
        injection_config=InjectionConfig(timezone="Asia/Shanghai"),
    )
    prompt = router_user_prompt(query, history)
    if domain_lock and domain_lock not in (None, "", "auto"):
        prompt += f"\n界面当前锁定领域：{domain_lock}。没有明确指向其他领域时，只路由到这个领域。"
    message = await agent.reply(
        UserMsg(name="user", content=prompt),
        structured_schema=IntentDecisionModel,
    )
    payload = message.structured_output or _json_from_text(message.get_text_content())
    if not payload:
        raise RuntimeError("意图路由器没有返回结构化结果")
    return decision_from_payload(payload)


def decision_from_payload(payload: dict) -> Decision:
    pairs = (
        ("insurance", "insight", "product_insight"),
        ("insurance", "screen", "product_screen"),
        ("insurance", "process", "sales_process"),
        ("fund", "insight", "product_insight"),
        ("fund", "screen", "product_screen"),
        ("fund", "process", "sales_process"),
        ("wealth", "insight", "product_insight"),
        ("wealth", "screen", "product_screen"),
        ("wealth", "process", "sales_process"),
    )
    routes: list[tuple[str, str]] = []
    raw: list[str] = []
    domains: list[str] = []
    for domain, short, intent in pairs:
        if payload.get(f"{domain}_{short}") or (
            domain == "insurance" and payload.get({"insight": "product_insight", "screen": "product_screen", "process": "sales_process"}[short])
        ):
            routes.append((domain, intent))
            if intent not in raw:
                raw.append(intent)
            if domain not in domains:
                domains.append(domain)
    for key, intent in (
        ("insurance_family_plan", "family_plan"),
        ("insurance_claims_qa", "claims_qa"),
        ("insurance_clause_compare", "clause_compare"),
        ("insurance_underwriting_screen", "underwriting_screen"),
    ):
        if payload.get(key):
            routes.append(("insurance", intent))
            if intent not in raw:
                raw.append(intent)
            if "insurance" not in domains:
                domains.append("insurance")
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    clarify = bool(payload.get("needs_clarification"))
    return Decision(
        intents=[] if clarify else raw,
        domains=[] if clarify else domains,
        routes=[] if clarify else routes,
        needs_clarification=clarify,
        clarifying_question=(payload.get("clarifying_question") or "").strip(),
        confidence=max(0.0, min(1.0, confidence)),
        rationale=(payload.get("rationale") or "").strip(),
        router="llm",
    )


def _json_from_text(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
