from insurance_assistant.prompts import load_intent_spec
from insurance_assistant.rule_router import classify_rule


def test_demo_script_routes():
    insight = classify_rule("澄安守护终身重疾险的等待期、免责和亮点是什么？")
    assert insight.effective_intents == ["product_research"]
    assert insight.branch == "detail"
    assert insight.needs_clarification is False

    multi = classify_rule("帮我找年缴保费低于5000的重疾险，再说说怎么买")
    assert multi.effective_intents == ["product_research", "business_process"]
    assert multi.branch == "screen"

    vague = classify_rule("这个怎么样？")
    assert vague.needs_clarification is True
    assert vague.effective_intents == []
    assert "哪一款" in vague.clarifying_question


def test_category_only_opinion_is_clarified():
    decision = classify_rule("重疾险怎么样")
    assert decision.needs_clarification is True


def test_history_resolves_this_product():
    decision = classify_rule("这个怎么样？", history=["澄安守护终身重疾险的等待期呢"])
    assert decision.needs_clarification is False
    assert decision.effective_intents == ["product_research"]
    assert decision.branch == "detail"


def test_few_shots_do_not_copy_the_eval_set():
    from insurance_assistant.evalkit import load_queries

    gold = {row["query"].strip() for row in load_queries()}
    shots = {item["query"].strip() for item in load_intent_spec()["few_shots"]}
    assert gold.isdisjoint(shots)
    assert len(shots) >= 12
