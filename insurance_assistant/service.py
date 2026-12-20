"""Chat orchestration: route, then tools, then a Chinese answer."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field

from .composer import DISCLAIMER, compose
from .config import Settings, load_settings
from .factory import build_answer_agent
from .prompts import answer_preamble
from .rule_router import classify_rule
from .schema import Decision
from .toolbox import collect_passages, collect_products, execute_intents, execute_routes

_TOOL_TITLES = {
    "product_insight": "产品研究·详情",
    "screen_products": "产品研究·筛选",
    "search_process_kb": "业务流程检索",
    "sales_support": "销售支持",
    "insurance_trust": "保险金信托",
    "global_refusal": "全局拒答",
}
_SKELETON_INTENTS = {"sales_support", "insurance_trust", "global_refusal"}


def _route_tool(intent: str, branch: str | None = None) -> str | None:
    """product_research 按 branch 分发 screen/detail 工具。"""
    if intent == "product_research":
        return "product_insight" if branch == "detail" else "screen_products"
    return {
        "business_process": "search_process_kb",
        "sales_support": "sales_support",
        "insurance_trust": "insurance_trust",
        "global_refusal": "global_refusal",
    }.get(intent)


_SESSION_TTL_SECONDS = 6 * 3600
_MAX_SESSIONS = 200


@dataclass
class Session:
    messages: list[dict] = field(default_factory=list)
    agent: object | None = None
    family_profile: dict = field(default_factory=dict)
    family_plan_id: str | None = None
    last_used: float = field(default_factory=time.time)
    preferences: dict = field(default_factory=dict)


_PREFERENCE_KINDS = ("重疾险", "医疗险", "寿险", "意外险", "年金险")


def extract_preferences(text: str) -> dict:
    """Pull durable user preferences (budget, age, risk level, product kind) from one utterance."""
    found: dict[str, str] = {}
    budget = re.search(r"(?:预算|保费)[^0-9]{0,6}(\d{3,7})", text)
    if not budget:
        budget = re.search(r"(\d{3,7})\s*(?:元|块)[^。]{0,6}(?:以内|以下|以内|左右|预算)", text)
    if budget:
        found["预算"] = f"≤{budget.group(1)}元"
    age = re.search(r"(?:我|本人|年龄)?\s*(\d{1,2})\s*岁", text)
    if age and 16 <= int(age.group(1)) <= 75:
        found["年龄"] = age.group(1) + "岁"
    risk = re.search(r"[Rr]([1-5])", text)
    if risk:
        found["风险等级"] = "R" + risk.group(1)
    kinds = [kind for kind in _PREFERENCE_KINDS if kind in text]
    if kinds:
        found["关注险种"] = "、".join(kinds[:2])
    return found


class ChatService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self.sessions: dict[str, Session] = {}
        self.plans: dict[str, dict] = {}

    def session(self, session_id: str | None) -> tuple[str, Session]:
        self._evict_sessions()
        if not session_id or session_id not in self.sessions:
            session_id = session_id or uuid.uuid4().hex
            self.sessions.setdefault(session_id, Session())
        found = self.sessions[session_id]
        found.last_used = time.time()
        return session_id, found

    def _evict_sessions(self) -> None:
        """Drop idle sessions so a long-running demo process stays bounded."""
        now = time.time()
        expired = [
            key
            for key, value in self.sessions.items()
            if now - value.last_used > _SESSION_TTL_SECONDS
        ]
        for key in expired:
            self.sessions.pop(key, None)
        surplus = len(self.sessions) - _MAX_SESSIONS
        if surplus > 0:
            ordered = sorted(self.sessions.items(), key=lambda item: item[1].last_used)
            for key, _session in ordered[:surplus]:
                self.sessions.pop(key, None)

    def reset(self, session_id: str | None) -> str:
        new_id = uuid.uuid4().hex
        self.sessions.pop(session_id or "", None)
        self.sessions[new_id] = Session()
        return new_id

    def clear_preferences(self, session_id: str | None) -> dict:
        session = self.sessions.get(session_id or "")
        if session:
            session.preferences = {}
        return {"ok": True, "preferences": session.preferences if session else {}}

    async def answer(
        self,
        message: str,
        session_id: str | None = None,
        domain: str | None = None,
        market: str | None = None,
        currency: str | None = None,
    ) -> dict:
        session_id, session = self.session(session_id)
        merged = extract_preferences((message or "").strip())
        if merged:
            session.preferences.update(merged)
        try:
            payload = await self._answer_impl(message, session_id, domain, market, currency)
        except Exception:  # noqa: BLE001
            raise
        payload["preferences"] = dict(session.preferences)
        return payload

    async def _answer_impl(
        self,
        message: str,
        session_id: str | None = None,
        domain: str | None = None,
        market: str | None = None,
        currency: str | None = None,
    ) -> dict:
        started = time.perf_counter()
        session_id, session = self.session(session_id)
        prefs_note = "；".join(f"{k} {v}" for k, v in session.preferences.items())
        text = (message or "").strip()
        if not text:
            return _payload(
                session_id,
                Decision(
                    needs_clarification=True,
                    clarifying_question="请输入想找的产品、想看的详情，或投保、理赔、核保问题。",
                    rationale="空问题。",
                    router="rule",
                ),
                "请输入想找的产品、想看的详情，或投保、理赔、核保问题。",
                [],
                started,
                self.settings,
            )
        if len(text) > 2000:
            text = text[:2000]

        history = list(session.messages)
        decision, router_note = await self._route(text, history, domain)
        special_names = {
            "claims_qa",
            "clause_compare",
            "underwriting_screen",
            "family_plan",
            "sales_support",
            "insurance_trust",
            "global_refusal",
        }
        route_pairs = list(decision.effective_routes)
        specials = [intent for _domain, intent in route_pairs if intent in special_names]
        regular = [(domain, intent) for domain, intent in route_pairs if intent not in special_names]
        if specials and not regular:
            if len(specials) == 1:
                only = specials[0]
                if only == "claims_qa":
                    return self._claims(session_id, session, text, decision, started, market or "cn")
                if only == "clause_compare":
                    return self._clause(session_id, session, text, decision, started, market or "cn", currency or "CNY")
                if only == "underwriting_screen":
                    return self._underwriting(session_id, session, text, decision, started, market or "cn")
                if only in _SKELETON_INTENTS:
                    return self._skeleton(session_id, session, text, decision, started, only)
                if only == "family_plan":
                    return self._family_plan(
                        session_id,
                        session,
                        text,
                        decision,
                        started,
                        settings=self.settings,
                        market=market or "cn",
                        currency=currency or ("HKD" if (market or "cn") == "hk" else "CNY"),
                    )
            payload = _payload(session_id, decision, "", [], started, self.settings)
            payload = self._merge_special_cards(payload, session, text, specials, market, currency)
            self._remember(session, text, payload["answer"])
            return payload

        if (
            decision.needs_clarification
            and decision.intents == ["product_research"]
            and decision.branch == "detail"
            and decision.clarifying_question
        ):
            traces = _run_tools(decision, text, force_intents=["product_research"])
            answer = compose(
                Decision(
                    intents=["product_research"],
                    routes=[("insurance", "product_research")],
                    router=decision.router,
                    branch="detail",
                ),
                traces,
            )
            answer = _with_disclaimer(answer) + "\n\n" + decision.clarifying_question
            self._remember(session, text, answer)
            payload = _payload(session_id, decision, answer, traces, started, self.settings)
            payload["intents"] = [{"id": "product_research", "name": "产品研究"}]
            payload["domains"] = [{"id": "insurance", "name": "保险"}]
            payload["routes"] = [
                {
                    "domain": "insurance",
                    "domain_name": "保险",
                    "intent": "product_research",
                    "intent_name": "产品研究",
                }
            ]
            return payload

        if decision.needs_clarification:
            answer = decision.clarifying_question or "能再说得具体一点吗？"
            self._remember(session, text, answer)
            payload = _payload(session_id, decision, answer, [], started, self.settings)
            if router_note:
                payload["rationale"] = f"{decision.rationale} {router_note}".strip()
            return payload

        query_for_answer = f"{text}\n（用户此前提到的偏好：{prefs_note}）" if prefs_note else text
        traces: list[dict] = []
        answer = ""
        mode = decision.router
        if self.settings.llm_enabled and decision.router == "llm":
            try:
                answer, traces = await self._agent_answer(session, text, history, decision)
                called = {item["name"] for item in traces if item.get("ok")}
                missing = [
                    tool
                    for _domain, intent in decision.effective_routes
                    if (tool := _route_tool(intent, decision.branch)) and tool not in called
                ]
                if missing:
                    traces = _run_tools(decision, text)
                    answer = compose(decision, traces)
                    mode = "fallback"
                    router_note = (router_note + " 模型未调用完整工具，已改用结构化结果。").strip()
            except Exception as exc:  # noqa: BLE001 - demo must keep answering
                traces = _run_tools(decision, text)
                answer = compose(decision, traces)
                mode = "fallback"
                router_note = f"模型作答失败（{exc.__class__.__name__}），已改用结构化工具。"
        else:
            traces = _run_tools(decision, text)
            answer = compose(decision, traces)
            mode = "rule" if decision.router == "rule" else mode

        answer = _with_disclaimer(answer)
        decision.router = mode
        self._remember(session, text, answer)
        payload = _payload(session_id, decision, answer, traces, started, self.settings)
        if router_note:
            payload["rationale"] = f"{payload['rationale']} {router_note}".strip()
        payload["router"] = mode
        if specials:
            payload = self._merge_special_cards(payload, session, text, specials, market, currency)
        return payload

    def _merge_special_cards(self, payload, session, text, specials, market, currency):
        """一项专门卡片之外还有别的意图时，把每张卡都放进同一次回复。"""
        leads = []
        calls = list(payload.get("tool_calls") or [])
        use_market = market if market in {"cn", "hk"} else "cn"
        if "claims_qa" in specials:
            from .claims.guide import answer_claims

            guide = answer_claims(text, market=use_market)
            payload["claims"] = guide
            leads.append(guide["lead"])
            calls.append({
                "name": "claims_guide",
                "title": "理賠問答" if guide["market"] == "hk" else "理赔问答",
                "arguments": {"market": guide["market"], "topics": "、".join(guide["topics"])},
                "ok": True,
                "error": None,
            })
        if "clause_compare" in specials:
            from .clause_compare import compare_clauses

            guide = compare_clauses(
                text,
                market=use_market,
                currency=currency if currency in {"HKD", "USD", "CNY"} else "CNY",
            )
            payload["clause_compare"] = guide
            leads.append(guide["lead"])
            calls.append({
                "name": "clause_compare",
                "title": "條款對比" if guide["market"] == "hk" else "条款对比",
                "arguments": {"market": guide["market"], "columns": len(guide["columns"])},
                "ok": True,
                "error": None,
            })
        if "underwriting_screen" in specials:
            from .underwriting import screen_underwriting

            guide = screen_underwriting(text, market=use_market)
            payload["underwriting"] = guide
            leads.append(guide["lead"])
            calls.append({
                "name": "underwriting_screen",
                "title": "核保初篩" if guide["market"] == "hk" else "核保初筛",
                "arguments": {"market": guide["market"], "findings": len(guide["findings"])},
                "ok": True,
                "error": None,
            })
        for skeleton in ("sales_support", "insurance_trust", "global_refusal"):
            if skeleton in specials:
                from .toolbox import skeleton_text

                leads.append(
                    skeleton_text(skeleton, text, refusal_redirect=payload.get("refusal_redirect") or "")
                )
                calls.append({
                    "name": skeleton,
                    "title": _TOOL_TITLES[skeleton],
                    "arguments": {"query": text},
                    "ok": True,
                    "error": None,
                })
        if "family_plan" in specials:
            fam = self._family_plan(
                payload["session_id"],
                session,
                text,
                Decision(intents=["family_plan"], routes=[("insurance", "family_plan")], router="rule"),
                0,
                settings=self.settings,
                market=use_market,
                currency=currency or ("HKD" if use_market == "hk" else "CNY"),
            )
            payload["family_plan"] = fam.get("family_plan")
            leads.append(fam.get("answer") or "")
            calls.extend(fam.get("tool_calls") or [])
        combined = "\n".join(part for part in leads + [payload.get("answer") or ""] if part).strip()
        payload["answer"] = combined
        payload["tool_calls"] = calls
        if session.messages and session.messages[-1]["role"] == "assistant":
            session.messages[-1]["content"] = combined
        return payload

    def _skeleton(self, session_id, session, text, decision, started, intent):
        from .toolbox import skeleton_text

        answer = skeleton_text(intent, text, refusal_redirect=decision.refusal_redirect)
        if decision.rationale and intent == "global_refusal":
            answer = decision.rationale + answer
        answer = _with_disclaimer(answer)
        self._remember(session, text, answer)
        payload = _payload(
            session_id,
            decision,
            answer,
            [_card_trace(intent, _TOOL_TITLES[intent], {"query": text})],
            started,
            self.settings,
        )
        return payload

    def _clause(self, session_id, session, text, decision, started, market, currency):
        from .clause_compare import compare_clauses

        guide = compare_clauses(text, market=market if market in {"cn", "hk"} else "cn", currency=currency)
        self._remember(session, text, guide["lead"])
        title = "條款對比" if guide["market"] == "hk" else "条款对比"
        payload = _payload(
            session_id,
            decision,
            guide["lead"],
            [_card_trace("clause_compare", title, {"market": guide["market"], "columns": len(guide["columns"])})],
            started,
            self.settings,
        )
        payload["clause_compare"] = guide
        return payload

    def _underwriting(self, session_id, session, text, decision, started, market):
        from .underwriting import screen_underwriting

        guide = screen_underwriting(text, market=market if market in {"cn", "hk"} else "cn")
        self._remember(session, text, guide["lead"])
        title = "核保初篩" if guide["market"] == "hk" else "核保初筛"
        payload = _payload(
            session_id,
            decision,
            guide["lead"],
            [_card_trace("underwriting_screen", title, {"market": guide["market"], "findings": len(guide["findings"])})],
            started,
            self.settings,
        )
        payload["underwriting"] = guide
        return payload

    def _claims(self, session_id, session, text, decision, started, market):
        from .claims.guide import answer_claims

        guide = answer_claims(text, market=market if market in {"cn", "hk"} else "cn")
        self._remember(session, text, guide["lead"])
        payload = _payload(
            session_id,
            decision,
            guide["lead"],
            [
                {
                    "name": "claims_guide",
                    "title": "理賠問答" if guide["market"] == "hk" else "理赔问答",
                    "arguments": {"market": guide["market"], "topics": "、".join(guide["topics"])},
                    "ok": True,
                    "result": {"ok": True},
                }
            ],
            started,
            self.settings,
        )
        payload["claims"] = guide
        return payload

    def _family_plan(self, session_id, session, text, decision, started, settings, market="cn", currency="HKD"):
        from .family.planner import plan_family

        use_sample = "示例家庭" in text or "三口之家" in text
        result = plan_family(
            session.family_profile,
            text,
            use_sample=use_sample,
            draft=True,
            market=market if market in {"cn", "hk"} else "cn",
            currency=currency if currency in {"HKD", "USD", "CNY"} else "HKD",
        )
        session.family_profile = result["profile"]
        self._remember(session, text, result["answer"])
        if result.get("plan"):
            session.family_plan_id = result["plan"]["id"]
            self.plans[result["plan"]["id"]] = result
        payload = _payload(session_id, decision, result["answer"], result["skills"], started, settings)
        payload["family_plan"] = _public_plan(result)
        return payload

    async def _route(
        self,
        query: str,
        history: list[dict],
        domain: str | None,
    ) -> tuple[Decision, str]:
        user_history = [item["content"] for item in history if item["role"] == "user"]
        if not self.settings.llm_enabled:
            return classify_rule(query, user_history, domain_lock=domain), ""
        try:
            from .llm_router import classify_llm

            decision = await classify_llm(self.settings, query, history, domain_lock=domain)
            if decision.needs_clarification and not decision.clarifying_question:
                decision.clarifying_question = "您想按条件找产品、看一款产品详情，还是问投保、理赔、核保流程？"
            return decision, ""
        except Exception as exc:  # noqa: BLE001
            decision = classify_rule(query, user_history, domain_lock=domain)
            decision.router = "fallback"
            return decision, f"模型路由失败（{exc.__class__.__name__}），已改用规则路由。"

    async def _agent_answer(
        self,
        session: Session,
        query: str,
        history: list[dict],
        decision: Decision,
    ) -> tuple[str, list[dict]]:
        from agentscope.event import EventType
        from agentscope.message import AssistantMsg, Msg, UserMsg

        routes = [
            pair
            for pair in (
                decision.effective_routes
                or [("insurance", intent) for intent in decision.effective_intents]
            )
            if _route_tool(pair[1], decision.branch)
        ]
        if not routes:
            return "", []
        if session.agent is None:
            session.agent = build_answer_agent(self.settings)
            _seed(session.agent, history)
        session.agent.state.tool_context.activated_groups = [
            f"{domain}_{intent}" for domain, intent in routes
        ]
        wrapped = answer_preamble(routes) + "\n" + query
        chunks: list[str] = []
        final: Msg | None = None
        async for event in session.agent.reply_stream(
            UserMsg(name="user", content=wrapped),
            yield_final_msg=True,
        ):
            if isinstance(event, Msg):
                final = event
                continue
            if event.type == EventType.TEXT_BLOCK_DELTA:
                chunks.append(event.delta)
            elif event.type == EventType.REQUIRE_USER_CONFIRM:
                raise RuntimeError("工具权限停在确认，演示模式不应出现")
        text = "".join(chunks).strip()
        if final is not None and not text:
            text = (final.get_text_content() or "").strip()
        traces = _traces_from_message(final) if final is not None else []
        if not text and traces:
            text = compose(
                Decision(intents=list(decision.effective_intents), routes=list(decision.routes), router="llm"),
                traces,
            )
        return text, traces

    def _remember(self, session: Session, query: str, answer: str) -> None:
        session.messages.append({"role": "user", "content": query})
        session.messages.append({"role": "assistant", "content": answer})
        session.messages = session.messages[-16:]


def _public_plan(result: dict) -> dict | None:
    if not result.get("complete"):
        return {"complete": False, "draft": True}
    plan = result["plan"]
    gap = plan["gap"]
    payload = {
        "complete": True,
        "id": plan["id"],
        "draft": plan["draft"],
        "pdf_url": f"/api/plan/{plan['id']}.pdf",
        "premium_budget": gap["premium_budget"],
        "spent": plan["allocation"]["spent"],
        "household": gap["household"],
        "label": plan["label"],
        "household_income": plan["profile"]["household_income"],
        "mortgage": plan["profile"]["mortgage"],
        "other_debt": plan["profile"].get("other_debt") or 0,
        "liquid_assets": plan["profile"].get("liquid_assets") or 0,
        "members": [
            {
                "role": item["role"],
                "age": item["age"],
                "gender": item["gender"],
                "annual_income": item.get("annual_income") or 0,
            }
            for item in plan["profile"]["members"]
        ],
        "methods": [
            {
                "id": method,
                "name": (
                    {"double_ten": "雙十原則", "human_life": "生命價值法", "survivor": "遺屬需求法"}
                    if plan.get("market") == "hk"
                    else {"double_ten": "双十原则", "human_life": "生命价值法", "survivor": "遗属需求法"}
                )[method],
                **gap["household"][method],
            }
            for method in ("double_ten", "human_life", "survivor")
        ],
        "recommended": [
            {"role": person["role"], **person["recommended"]}
            for person in gap["members"]
        ],
        "kept": [_public_match(item) for item in plan["allocation"]["kept"]],
        "deferred": [_public_match(item) for item in plan["allocation"]["deferred"]],
        "compliance_ok": plan["compliance"]["ok"],
        "market": plan.get("market") or "cn",
        "currency": plan.get("currency") or "CNY",
        "base_currency": plan.get("base_currency") or "CNY",
        "categories": _categories(plan),
        "comparisons": {
            "critical": [_public_match(item) for item in (plan.get("comparisons") or {}).get("critical") or []],
            "savings": [_public_match(item) for item in (plan.get("comparisons") or {}).get("savings") or []],
        },
        "savings": [_public_match(item) for item in plan.get("savings") or []],
        "notices": _notices(plan),
        "fx_note": plan.get("statements") and _fx_note(plan) or "",
    }
    if (plan.get("market") == "hk") and plan.get("currency") == "USD":
        payload = _convert_public(payload)
    return payload


def _public_match(item: dict) -> dict:
    return {
        "id": item.get("id"),
        "role": item.get("role"),
        "name": item.get("name"),
        "company": item.get("company"),
        "category": item.get("category"),
        "coverage": item.get("coverage"),
        "premium": item.get("premium"),
        "highlights": item.get("highlights") or [],
        "reason": item.get("reason") or "",
        "rate_note": item.get("rate_note") or "示例费率，非真实报价。",
        "coverage_period": item.get("coverage_period"),
        "pay_period": item.get("pay_period"),
        "age_band": item.get("age_band"),
        "rate": item.get("rate"),
        "alternatives": item.get("alternatives") or [],
        "kept": bool(item.get("kept", True)),
        "policy_currencies": item.get("policy_currencies") or [],
        "pay_years": item.get("pay_years"),
        "payouts": item.get("payouts"),
        "illustration": item.get("illustration") or [],
    }


def _categories(plan: dict) -> list[str]:
    if plan.get("market") == "hk":
        return ["定期人壽", "危疾保險", "高端醫療", "意外保障", "多元貨幣儲蓄"]
    return ["定期寿险", "重疾险", "医疗险", "意外险"]


def _notices(plan: dict) -> list[str]:
    if plan.get("market") == "hk":
        return [
            "草稿不得發給客戶",
            "如需替換現有保單，請先完成新保單核保並審慎評估替換風險，切勿先行退保。",
            "示例費率與假設演示並非官方保單利益說明書（Benefit Illustration），亦不構成要約或投資建議。",
        ]
    return ["草稿不得发给客户", "若需替换已有保单，请勿先退保"]


def _fx_note(plan: dict) -> str:
    if plan.get("market") != "hk":
        return ""
    from .family.money import FX_NOTE

    return FX_NOTE


_MONEY_KEYS = {
    "premium_budget",
    "spent",
    "household_income",
    "mortgage",
    "other_debt",
    "liquid_assets",
    "premium",
    "coverage",
    "target",
    "annual_income",
    "term_life",
    "critical",
    "medical",
    "accident",
    "premiums_paid",
    "illustrated_cash_value",
    "zero_rate_cash_value",
    "remaining",
    "rate",
}


def _convert_public(payload: dict) -> dict:
    from .family.money import convert_amount

    def walk(value, key=None):
        if isinstance(value, dict):
            return {item_key: walk(item_value, item_key) for item_key, item_value in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if key in _MONEY_KEYS and isinstance(value, int) and not isinstance(value, bool):
            return convert_amount(value, "HKD", "USD")
        return value

    converted = walk(payload)
    converted["currency"] = "USD"
    return converted


def _card_trace(name: str, title: str, arguments: dict) -> dict:
    return {"name": name, "title": title, "arguments": arguments, "ok": True, "result": {"ok": True}}


def _run_tools(
    decision: Decision, text: str, force_intents: list[str] | None = None
) -> list[dict]:
    if force_intents:
        return execute_intents(force_intents, text, branch=decision.branch)
    routes = decision.effective_routes
    if routes:
        return execute_routes(routes, text, branch=decision.branch)
    return execute_intents(decision.effective_intents, text, branch=decision.branch)


def _seed(agent, history: list[dict]) -> None:
    from agentscope.message import AssistantMsg, UserMsg

    for item in history:
        if item["role"] == "user":
            agent.state.context.append(UserMsg(name="user", content=item["content"]))
        else:
            agent.state.context.append(AssistantMsg(name="知全", content=item["content"]))


def _traces_from_message(message) -> list[dict]:
    calls = {}
    results = {}
    for block in message.content:
        if getattr(block, "type", None) == "tool_call":
            calls[block.id] = block
        elif getattr(block, "type", None) == "tool_result":
            results[block.id] = block
    traces = []
    for call_id, call in calls.items():
        if call.name not in _TOOL_TITLES:
            continue
        arguments: dict | str
        try:
            arguments = json.loads(call.input) if call.input else {}
        except json.JSONDecodeError:
            arguments = {"raw": call.input}
        result: dict = {"ok": False, "error": "没有拿到工具结果"}
        result_block = results.get(call_id)
        if result_block is not None:
            output = result_block.output
            if not isinstance(output, str):
                output = "".join(getattr(part, "text", "") for part in output)
            try:
                parsed = json.loads(output)
                result = parsed if isinstance(parsed, dict) else {"ok": False, "error": output[:400]}
            except json.JSONDecodeError:
                result = {"ok": False, "error": output[:400]}
        traces.append(
            {
                "name": call.name,
                "title": _TOOL_TITLES[call.name],
                "arguments": arguments,
                "result": result,
                "ok": bool(result.get("ok")),
            }
        )
    return traces


def _with_disclaimer(answer: str) -> str:
    if "不构成投保建议" in answer:
        return answer
    return answer.rstrip() + "\n\n" + DISCLAIMER


def _payload(
    session_id: str,
    decision: Decision,
    answer: str,
    traces: list[dict],
    started: float,
    settings: Settings,
) -> dict:
    public_tools = [
        {
            "name": trace["name"],
            "title": trace["title"],
            "arguments": trace["arguments"],
            "ok": trace["ok"],
            "error": None if trace["ok"] else (trace["result"].get("error") or "工具未成功"),
        }
        for trace in traces
    ]
    return {
        "session_id": session_id,
        "answer": answer,
        "intents": decision.labels(),
        "domains": decision.domain_labels(),
        "routes": decision.route_labels(),
        "needs_clarification": decision.needs_clarification,
        "branch": decision.branch,
        "refusal_redirect": decision.refusal_redirect,
        "clarifying_question": decision.clarifying_question if decision.needs_clarification else "",
        "confidence": decision.confidence,
        "rationale": decision.rationale,
        "router": decision.router,
        "model": settings.model if settings.llm_enabled else None,
        "provider": settings.provider if settings.llm_enabled else None,
        "tool_calls": public_tools,
        "products": collect_products(traces),
        "passages": collect_passages(traces),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }
