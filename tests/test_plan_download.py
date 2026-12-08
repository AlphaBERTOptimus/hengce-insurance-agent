import re

from fastapi.testclient import TestClient

from insurance_assistant.config import Settings
from insurance_assistant.family.planner import plan_family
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


def test_generated_plan_ids_are_32_hex_and_download_checks_both_lengths():
    cn = plan_family({}, "用示例家庭做家庭保障规划", use_sample=True)
    hk = plan_family({}, "示例家庭", use_sample=True, market="hk")
    client = _client()
    for result in (cn, hk):
        plan_id = result["plan"]["id"]
        assert re.fullmatch(r"[0-9a-f]{32}", plan_id)
        assert client.get(f"/api/plan/{plan_id}.pdf").status_code == 200
    short = "a" * 12
    assert client.get(f"/api/plan/{short}.pdf").status_code == 404
    missing = "b" * 32
    assert client.get(f"/api/plan/{missing}.pdf").status_code == 404
