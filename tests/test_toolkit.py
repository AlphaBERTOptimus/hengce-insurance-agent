import asyncio

from insurance_assistant.config import Settings
from insurance_assistant.factory import build_answer_agent


def test_each_intent_has_a_tool_and_a_skill():
    settings = Settings(
        api_key="sk-demo-not-used",
        base_url=None,
        model="gpt-4o-mini",
        provider="openai",
        router_temperature=0,
        answer_temperature=0,
        host="127.0.0.1",
        port=1,
    )
    agent = build_answer_agent(settings)
    names = [group.name for group in agent.toolkit.tool_groups]
    assert names[0] == "basic"
    assert "insurance_product_research" in names
    assert "insurance_business_process" in names
    assert "insurance_family_plan" in names
    assert not any(name.startswith(("fund_", "wealth_")) for name in names)
    assert len(names) == 4
    text = asyncio.run(
        agent.toolkit.get_skill_instructions(
            [
                "insurance_product_research",
                "insurance_business_process",
                "insurance_family_plan",
            ]
        )
    )
    assert text is not None
    assert "product-insight" in text
    assert "product-screen" in text
    assert "family-profile" in text
    assert "family-gap" in text
    assert "family-report" in text
