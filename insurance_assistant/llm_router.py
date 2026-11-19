"""LLM intent classifier. Few-shot text comes from intents/intents.yaml."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from .config import Settings
from .factory import build_model
from .prompts import ROUTER_SYSTEM, router_user_prompt
from .schema import Decision


class IntentDecisionModel(BaseModel):
    """Structured route. Clarification forces every intent flag off."""

    product_insight: bool = Field(description="产品洞见：点名产品，或做样本库对比")
    product_screen: bool = Field(description="产品筛选：按保费、保额、年龄等条件过滤或排序")
    sales_process: bool = Field(description="业务流程：投保、告知、犹豫期、理赔或销售合规")
    needs_clarification: bool = Field(description="信息不足，必须先追问。为 true 时三个意图都要是 false")
    clarifying_question: str = Field(description="需要澄清时的一句中文追问，否则空字符串")
    confidence: float = Field(description="0 到 1")
    rationale: str = Field(description="一句中文，说明为什么这样路由")


async def classify_llm(
    settings: Settings,
    query: str,
    history: list[dict] | None = None,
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
    message = await agent.reply(
        UserMsg(name="user", content=router_user_prompt(query, history)),
        structured_schema=IntentDecisionModel,
    )
    payload = message.structured_output or _json_from_text(message.get_text_content())
    if not payload:
        raise RuntimeError("意图路由器没有返回结构化结果")
    return decision_from_payload(payload)


def decision_from_payload(payload: dict) -> Decision:
    raw: list[str] = []
    if payload.get("product_insight"):
        raw.append("product_insight")
    if payload.get("product_screen"):
        raw.append("product_screen")
    if payload.get("sales_process"):
        raw.append("sales_process")
    try:
        confidence = float(payload.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    return Decision(
        intents=raw,
        needs_clarification=bool(payload.get("needs_clarification")),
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
