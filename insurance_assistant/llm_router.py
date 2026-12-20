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
    """Nine insurance intents, single domain. Fund/wealth routes are deleted."""

    insurance_product_research: bool = Field(description="保险·产品研究（筛选或单款详情）")
    insurance_clause_compare: bool = Field(description="保险·条款对比")
    insurance_family_plan: bool = Field(description="保险·家庭保障规划")
    insurance_business_process: bool = Field(description="保险·业务流程")
    insurance_claims_qa: bool = Field(description="保险·理赔问答")
    insurance_underwriting_screen: bool = Field(description="保险·核保初筛")
    insurance_sales_support: bool = Field(description="保险·销售支持")
    insurance_insurance_trust: bool = Field(description="保险·保险金信托")
    insurance_global_refusal: bool = Field(description="保险·全局拒答")
    branch: str = Field(description="product_research 的分支 screen 或 detail，其余为空字符串")
    needs_clarification: bool = Field(description="信息不足时为 true；全局拒答不是澄清")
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
    from .schema import INTENT_ORDER

    intents = [
        intent for intent in INTENT_ORDER if payload.get(f"insurance_{intent}")
    ]
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    clarify = bool(payload.get("needs_clarification"))
    branch = str(payload.get("branch") or "").strip()
    if branch not in {"screen", "detail"}:
        branch = "screen" if "product_research" in intents else None
    return Decision(
        intents=intents,
        domains=[] if clarify else ["insurance"],
        routes=[("insurance", intent) for intent in intents],
        needs_clarification=clarify,
        clarifying_question=(payload.get("clarifying_question") or "").strip(),
        confidence=max(0.0, min(1.0, confidence)),
        rationale=(payload.get("rationale") or "").strip(),
        router="llm",
        branch=branch if "product_research" in intents else None,
    )


def _json_from_text(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
