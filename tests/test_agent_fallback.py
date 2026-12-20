import asyncio
import json
import sys
import types

from insurance_assistant.config import Settings
from insurance_assistant.schema import Decision
from insurance_assistant.service import ChatService, Session


def test_empty_model_text_uses_tool_results(monkeypatch):
    class FakeMsg:
        def __init__(self, content):
            self.content = content

        def get_text_content(self):
            return ""

    class UserMsg:
        def __init__(self, name="", content=""):
            self.content = content

    event = types.ModuleType("agentscope.event")
    event.EventType = types.SimpleNamespace(TEXT_BLOCK_DELTA="delta", REQUIRE_USER_CONFIRM="confirm")
    message = types.ModuleType("agentscope.message")
    message.Msg = FakeMsg
    message.UserMsg = UserMsg
    message.AssistantMsg = UserMsg
    package = types.ModuleType("agentscope")
    package.__path__ = []
    monkeypatch.setitem(sys.modules, "agentscope", package)
    monkeypatch.setitem(sys.modules, "agentscope.event", event)
    monkeypatch.setitem(sys.modules, "agentscope.message", message)

    class Agent:
        def __init__(self):
            self.state = types.SimpleNamespace(tool_context=types.SimpleNamespace(activated_groups=[]))

        async def reply_stream(self, msg, yield_final_msg=True):
            call = types.SimpleNamespace(type="tool_call", id="c1", name="screen_products", input="{}")
            result = types.SimpleNamespace(
                type="tool_result",
                id="c1",
                output=json.dumps(
                    {
                        "ok": True,
                        "type": "screen",
                        "matched": 0,
                        "returned": 0,
                        "omitted": 0,
                        "products": [],
                        "filters": {},
                        "notes": [],
                    }
                ),
            )
            yield FakeMsg([call, result])

    settings = Settings(
        api_key="",
        base_url=None,
        model="",
        provider="none",
        router_temperature=0,
        answer_temperature=0.3,
        host="127.0.0.1",
        port=9,
    )
    service = ChatService(settings)
    session = Session(agent=Agent())
    decision = Decision(
        intents=["product_research"],
        routes=[("insurance", "product_research")],
        branch="screen",
        router="llm",
    )
    text, traces = asyncio.run(service._agent_answer(session, "找重疾", [], decision))
    assert traces
    assert traces[0]["name"] == "screen_products"
    assert text
    assert "筛选" in text
