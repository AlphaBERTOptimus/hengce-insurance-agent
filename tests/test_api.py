from fastapi.testclient import TestClient

from insurance_assistant.config import Settings
from insurance_assistant.web import create_app


def _client() -> TestClient:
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
    return TestClient(create_app(settings))


def test_home_is_chinese():
    response = _client().get("/")
    assert response.status_code == 200
    assert "知全" in response.text
    assert "产品研究" in response.text


def test_multi_intent_hero():
    response = _client().post(
        "/api/chat",
        json={"message": "帮我找年缴保费低于5000的重疾险，再说说怎么买"},
    )
    body = response.json()
    assert [item["id"] for item in body["intents"]] == ["product_research", "business_process"]
    assert body["branch"] == "screen"
    names = [item["name"] for item in body["products"]]
    assert "澄安守护终身重疾险" in names
    assert "锦川多次赔终身重疾险" not in names
    assert any(item["doc"].startswith("01-") for item in body["passages"])
    assert "不构成投保建议" in body["answer"]
    assert body["tool_calls"][0]["name"] == "screen_products"
    assert body["tool_calls"][0]["arguments"]["max_annual_premium"] == 5000


def test_claims_and_screen_cards_both_return():
    body = _client().post(
        "/api/chat",
        json={"message": "理赔流程，顺便找5000以内的重疾险"},
    ).json()
    ids = [item["id"] for item in body["intents"]]
    assert "claims_qa" in ids
    assert "product_research" in ids
    assert body["claims"]["steps"]
    assert any(item["name"] == "screen_products" for item in body["tool_calls"])
    assert body["products"] or body["tool_calls"]


def test_ambiguous_question():
    body = _client().post("/api/chat", json={"message": "这个怎么样？"}).json()
    assert body["needs_clarification"] is True
    assert body["intents"] == []
    assert "哪一款" in body["answer"]


def test_report_mentions_accuracy():
    html = _client().get("/report").text
    assert "意图评测" in html
    assert "分领域准确率" in html
    from insurance_assistant.report import baseline_metrics

    insurance_accuracy = baseline_metrics()["by_domain"]["insurance"]["accuracy"]
    assert f"{insurance_accuracy * 100:.1f}%" in html


def test_fund_and_wealth_queries_are_refused():
    client = _client()
    fund = client.post("/api/chat", json={"message": "最大回撤低于5%的债券基金"}).json()
    assert [item["id"] for item in fund["domains"]] == ["insurance"]
    assert [item["id"] for item in fund["intents"]] == ["global_refusal"]
    assert fund["refusal_redirect"]
    assert fund["products"] == []
    wealth = client.post(
        "/api/chat", json={"message": "风险等级R2及以下、期限不超过180天的理财"}
    ).json()
    assert [item["id"] for item in wealth["intents"]] == ["global_refusal"]
    cross = client.post(
        "/api/chat",
        json={"message": "年缴保费低于5000的重疾险，以及规模超过50亿的债券基金"},
    ).json()
    pairs = {(item["domain"], item["intent"]) for item in cross["routes"]}
    assert pairs == {("insurance", "global_refusal")}
