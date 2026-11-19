"""Chat orchestration: route, then tools, then a Chinese answer."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field

from .composer import DISCLAIMER, compose
from .config import Settings, load_settings
from .factory import build_answer_agent
from .prompts import answer_preamble
from .rule_router import classify_rule
from .schema import Decision
from .toolbox import collect_passages, collect_products, execute_intents

_TOOL_TITLES = {
    "product_insight": "产品洞见",
    "screen_products": "产品筛选",
    "search_process_kb": "业务流程检索",
}
_INTENT_TOOL = {
    "product_insight": "product_insight",
    "product_screen": "screen_products",
    "sales_process": "search_process_kb",
}


@dataclass
class Session:
    messages: list[dict] = field(default_factory=list)
    agent: object | None = None


class ChatService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self.sessions: dict[str, Session] = {}

    def session(self, session_id: str | None) -> tuple[str, Session]:
        if not session_id or session_id not in self.sessions:
            session_id = session_id or uuid.uuid4().hex
            self.sessions.setdefault(session_id, Session())
        return session_id, self.sessions[session_id]

    def reset(self, session_id: str | None) -> str:
        new_id = uuid.uuid4().hex
        self.sessions.pop(session_id or "", None)
        self.sessions[new_id] = Session()
        return new_id

    async def answer(self, message: str, session_id: str | None = None) -> dict:
        started = time.perf_counter()
        session_id, session = self.session(session_id)
        text = (message or "").strip()
        if not text:
            return _payload(
                session_id,
                Decision(
                    needs_clarification=True,
                    clarifying_question="请输入想问的产品、筛选条件，或投保流程。",
                    rationale="空问题。",
                    router="rule",
                ),
                "请输入想问的产品、筛选条件，或投保流程。",
                [],
                started,
                self.settings,
            )
        if len(text) > 2000:
            text = text[:2000]

        history = list(session.messages)
        decision, router_note = await self._route(text, history)
        intents = decision.effective_intents

        if decision.needs_clarification:
            answer = decision.clarifying_question or "能再说得具体一点吗？"
            self._remember(session, text, answer)
            payload = _payload(session_id, decision, answer, [], started, self.settings)
            if router_note:
                payload["rationale"] = f"{decision.rationale} {router_note}".strip()
            return payload

        traces: list[dict] = []
        answer = ""
        mode = decision.router
        if self.settings.llm_enabled and decision.router == "llm":
            try:
                answer, traces = await self._agent_answer(session, text, history, intents)
                called = {item["name"] for item in traces if item.get("ok")}
                missing = [
                    _INTENT_TOOL[item] for item in intents if _INTENT_TOOL[item] not in called
                ]
                if missing:
                    traces = execute_intents(intents, text)
                    answer = compose(decision, traces)
                    mode = "fallback"
                    router_note = (router_note + " 模型未调用完整工具，已改用结构化结果。").strip()
            except Exception as exc:  # noqa: BLE001 - demo must keep answering
                traces = execute_intents(intents, text)
                answer = compose(decision, traces)
                mode = "fallback"
                router_note = f"模型作答失败（{exc.__class__.__name__}），已改用结构化工具。"
        else:
            traces = execute_intents(intents, text)
            answer = compose(decision, traces)
            mode = "rule" if decision.router == "rule" else mode

        answer = _with_disclaimer(answer)
        decision.router = mode
        self._remember(session, text, answer)
        payload = _payload(session_id, decision, answer, traces, started, self.settings)
        if router_note:
            payload["rationale"] = f"{payload['rationale']} {router_note}".strip()
        payload["router"] = mode
        return payload

    async def _route(self, query: str, history: list[dict]) -> tuple[Decision, str]:
        if not self.settings.llm_enabled:
            return classify_rule(query, [item["content"] for item in history if item["role"] == "user"]), ""
        try:
            from .llm_router import classify_llm

            decision = await classify_llm(self.settings, query, history)
            if decision.needs_clarification and not decision.clarifying_question:
                decision.clarifying_question = "您想查具体产品、按条件筛选，还是问投保和合规流程？"
            return decision, ""
        except Exception as exc:  # noqa: BLE001
            decision = classify_rule(
                query,
                [item["content"] for item in history if item["role"] == "user"],
            )
            decision.router = "fallback"
            return decision, f"模型路由失败（{exc.__class__.__name__}），已改用规则路由。"

    async def _agent_answer(
        self,
        session: Session,
        query: str,
        history: list[dict],
        intents: list[str],
    ) -> tuple[str, list[dict]]:
        from agentscope.event import EventType
        from agentscope.message import AssistantMsg, Msg, UserMsg

        if session.agent is None:
            session.agent = build_answer_agent(self.settings)
            _seed(session.agent, history)
        session.agent.state.tool_context.activated_groups = list(intents)
        wrapped = answer_preamble(intents) + "\n" + query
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
                Decision(intents=intents, router="llm"),
                traces,
            )
        return text, traces

    def _remember(self, session: Session, query: str, answer: str) -> None:
        session.messages.append({"role": "user", "content": query})
        session.messages.append({"role": "assistant", "content": answer})
        session.messages = session.messages[-16:]


def _seed(agent, history: list[dict]) -> None:
    from agentscope.message import AssistantMsg, UserMsg

    for item in history:
        if item["role"] == "user":
            agent.state.context.append(UserMsg(name="user", content=item["content"]))
        else:
            agent.state.context.append(AssistantMsg(name="衡策", content=item["content"]))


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
        "needs_clarification": decision.needs_clarification,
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
