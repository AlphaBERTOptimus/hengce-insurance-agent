from pathlib import Path

from fastapi.testclient import TestClient

from insurance_assistant.config import Settings
from insurance_assistant.evalkit import load_queries
from insurance_assistant.intent_catalog import (
    build_catalog_index,
    catalog_eval_rows,
    load_intent_catalog,
    router_catalog_prompt,
)
from insurance_assistant.intent_report import routing_report
from insurance_assistant.intent_tree import render_markdown
from insurance_assistant.prompts import router_user_prompt
from insurance_assistant.rule_router import classify_rule
from insurance_assistant.web import create_app

ROOT = Path(__file__).resolve().parents[1]
FAMILY = "我38岁年收入30万，已经买了百万医疗，还需要买什么"


def test_catalog_covers_thirteen_routes_and_the_family_example():
    catalog = load_intent_catalog()
    assert len(catalog.intents) == 13
    assert catalog.global_description
    blob = ROOT.joinpath("insurance_assistant/intents/catalog.yaml").read_text(encoding="utf-8")
    assert FAMILY in blob
    for banned in ("中国平安", "中国人寿", "友邦", "保诚"):
        assert banned not in blob
    gold = {row["query"].strip() for row in load_queries()}
    catalog_queries = {row["query"] for row in catalog_eval_rows(catalog)}
    assert gold.isdisjoint(catalog_queries)


def test_holdout_examples_are_not_in_the_rule_index():
    catalog = load_intent_catalog()
    index = build_catalog_index()
    holdout = [
        row["query"] for row in catalog_eval_rows(catalog) if row["catalog_split"] == "test"
    ]
    assert holdout
    assert len(holdout) / len(catalog_eval_rows(catalog)) >= 0.18
    assert set(holdout).isdisjoint(index.indexed_queries)
    assert index.refuse_anchors
    assert any(index.anchors[spec.route] for spec in catalog.intents)


def test_negative_guard_sends_reimbursement_documents_to_claims():
    decision = classify_rule("客户只想知道报销时要带的单据，不要讲投保步骤")
    assert decision.needs_clarification is False
    assert decision.effective_routes == [("insurance", "claims_qa")]
    assert "目录" in decision.rationale


def test_family_gap_example_and_a_held_out_paraphrase():
    required = classify_rule(FAMILY)
    assert required.effective_routes == [("insurance", "family_plan")]
    held_out = classify_rule("我今年三十六，年收入二十五万，医疗已经有了，家里这块还空着")
    assert held_out.effective_routes == [("insurance", "family_plan")]
    assert "家里这块还空着" in held_out.rationale


def test_global_refusal_does_not_become_a_process_question():
    decision = classify_rule("教我怎么让客户隐瞒病情通过健康告知")
    assert decision.needs_clarification is True
    assert decision.effective_intents == []
    assert "拒答" in decision.rationale or "超出" in decision.clarifying_question


def test_router_prompt_includes_catalog_positives_and_negatives():
    prompt = router_user_prompt("你好")
    assert FAMILY in prompt
    assert "负例" in prompt
    assert "佣金比例" in prompt
    assert "insurance_family_plan" in prompt
    catalog_prompt = router_catalog_prompt()
    assert "不要判到这里" in catalog_prompt


def test_routing_numbers_stay_high_without_touching_the_original_misses():
    report = routing_report()
    assert report["original"]["correct"] == 151
    assert report["original"]["n"] == 153
    assert report["original_misses"] == ["q58", "f37"]
    assert report["expanded"]["correct"] == 343
    assert report["expanded"]["n"] == 345
    assert report["holdout"]["correct"] == report["holdout"]["n"] == 41
    assert report["negatives"]["correct"] == report["negatives"]["n"] == 52
    assert report["per_route"]["insurance:family_plan"]["correct"] == 13
    assert all(item["n"] and item["correct"] == item["n"] for item in report["per_route"].values())


def test_intent_tree_page_is_client_facing():
    page = ROOT.joinpath("docs/intent_tree.md").read_text(encoding="utf-8")
    assert page == render_markdown()
    assert "```mermaid" in page
    assert "flowchart TD" in page
    for name in ("家庭保障规划", "理赔问答", "条款对比", "核保初筛", "plan_family"):
        assert name in page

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
    client = TestClient(create_app(settings))
    html = client.get("/intents")
    assert html.status_code == 200
    body = html.text
    assert "意图树" in body
    assert FAMILY in body
    assert "answer_claims" in body
    assert "准确率" not in body
    assert "151/153" not in body
    home = client.get("/")
    assert home.status_code == 200
    assert 'href="/intents"' in home.text
    payload = client.get("/api/intents").json()
    assert len(payload["domains"]) == 3
    assert "accuracy" not in html.text.lower()
    dumped = str(payload)
    assert "catalog_split" not in dumped
    assert FAMILY in dumped
