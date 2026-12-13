"""专业版一句话生成：只抽字段，不调用真实模型。"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib import request as urlrequest

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from decimal import Decimal

from hengce_core.gap_workbench.engine import calculate  # noqa: E402
from hengce_core.gap_workbench.model import load_case  # noqa: E402
from hengce_core.gap_workbench.nl_extract import sanitize_extraction  # noqa: E402
from tests.test_gap_billing import Session, _stamp  # noqa: E402
from tests.test_gap_workbench import load_demo, member  # noqa: E402


def test_extraction_maps_fields_and_drops_bad_values():
    raw = {
        "title": "口述 我、老婶、孩子",
        "household": {
            "mortgage_balance": {"status": "confirmed", "amount": "90", "unit": "wan"},
            "living_expense": {"status": "confirmed", "amount": "not-a-number", "unit": "wan"},
            "other_debt": {"status": "confirmed_absent"},
            "liquid_assets": {"status": "confirmed", "amount": "-5", "unit": "wan"},
        },
        "members": [
            {
                "role": "self",
                "label": "我",
                "age": 35,
                "annual_income": {"status": "confirmed", "amount": "30", "unit": "wan"},
                "life": {"status": "unknown"},
            },
            {
                "role": "spouse",
                "label": "老婶",
                "age": 33,
                "annual_income": {"status": "unknown"},
                "education_annual": {"status": "confirmed_absent"},
            },
            {
                "role": "child",
                "label": "孩子",
                "age": 5,
                "annual_income": {"status": "confirmed_absent"},
                "medical": {"inpatient": "confirmed"},
            },
            {"role": "other", "label": "13800138000", "age": 40},
            {"role": "child", "label": "过大", "age": 150},
        ],
    }
    case, highlights = sanitize_extraction(raw, fictional=True)
    loaded = load_case(case)
    assert loaded["input_hash"]
    assert case["household"]["mortgage_balance"]["amount"] == "90"
    assert case["household"]["living_expense"]["status"] == "unknown"
    assert case["household"]["other_debt"]["status"] == "confirmed_absent"
    assert case["household"]["liquid_assets"]["status"] == "unknown"
    assert [item["label"] for item in case["members"]] == ["我", "老婶", "孩子"]
    assert case["members"][0]["annual_income"]["status"] == "confirmed"
    assert case["members"][1]["annual_income"]["status"] == "unknown"
    assert case["members"][2]["medical"]["inpatient"] == "confirmed"
    assert case["members"][2]["medical"]["outside_social"] == "unknown"
    assert "household.mortgage_balance" in highlights
    assert "household.living_expense" not in highlights
    assert "members.0.annual_income" in highlights
    result = calculate(case)
    assert result["input_hash"] == loaded["input_hash"]
    assert member(calculate(load_demo("dual-income")), "death", "张先生")["gap_exact_yuan"] == "770000.00"


@pytest.fixture(scope="module")
def nl_server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("gap-nl")
    mock = tmp / "mock.json"
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(tmp / "u.db"),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "nl-admin@zhiquan-demo.org",
        "ZHIQUAN_LLM_MOCK_FILE": str(mock),
        "ZHIQUAN_NL_DAILY": "2",
    })
    env.pop("ZHIQUAN_LLM_API_KEY", None)
    env.pop("PORT", None)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "local-test" / "server.py")],
        env=env, cwd=str(ROOT / "local-test"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                urlrequest.urlopen(base + "/api/meta", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise AssertionError("server did not start")
        yield base, mock
    finally:
        proc.terminate()
        proc.wait(5)


def test_live_sentence_shapes_and_loose_model_json():
    sentence_a = {
        "household": {"mortgage_balance": {"amount": 120, "unit": "万"}},
        "members": [
            {"role": "self", "label": "先生", "age": 35, "annual_income": {"amount": "30", "unit": "wan"}},
            {"role": "太太", "label": "太太", "annual_income": 15},
            {"role": "child", "label": "孩子", "age": 8},
        ],
    }
    case_a, marks_a = sanitize_extraction(sentence_a, fictional=True)
    assert [item["label"] for item in case_a["members"]] == ["先生", "太太", "孩子"]
    assert case_a["members"][1]["age"] is None
    assert case_a["members"][0]["annual_income"] == {"status": "confirmed", "amount": "30", "unit": "wan"}
    assert case_a["members"][1]["annual_income"]["amount"] == "15"
    assert case_a["household"]["mortgage_balance"]["amount"] == "120"
    assert case_a["title"] == "35岁男士一家三口保障测算"
    assert marks_a

    sentence_b = {
        "房贷": "80万",
        "members": [
            {"role": "self", "label": "老公", "age": 40, "年收入": {"status": "confirmed", "amount": 50, "unit": "万元"}, "life": 100},
            {"role": "spouse", "label": "老婆", "age": 40, "annual_income": {"value": 20, "单位": "万"}, "critical": "不清楚"},
            {"role": "child", "label": "孩子甲", "age": 10},
            {"role": "child", "label": "孩子乙", "age": 6},
        ],
    }
    case_b, _marks_b = sanitize_extraction(sentence_b, fictional=True)
    assert [item["age"] for item in case_b["members"]] == [40, 40, 10, 6]
    assert case_b["members"][0]["annual_income"]["amount"] == "50"
    assert case_b["members"][0]["life"]["amount"] == "100"
    assert case_b["members"][0]["life"]["term_end_age"]["status"] == "unknown"
    assert case_b["members"][1]["annual_income"]["amount"] == "20"
    assert case_b["members"][1]["critical"]["status"] == "unknown"
    assert case_b["household"]["mortgage_balance"]["amount"] == "80"
    assert case_b["title"] == "40岁夫妻与两个孩子的家庭保障测算"

    sentence_c = {
        "household": {"mortgage_balance": "没有房贷"},
        "members": [
            {"role": "self", "label": "妈妈", "age": 38, "月薪": {"amount": "2", "unit": "wan", "period": "month"}, "critical": {"status": "confirmed", "amount": "50", "unit": "wan"}},
            {"role": "child", "label": "女儿", "age": 12},
        ],
    }
    case_c, marks_c = sanitize_extraction(sentence_c, fictional=True)
    assert case_c["members"][0]["annual_income"] == {"status": "confirmed", "amount": "24", "unit": "wan"}
    assert any("12 个月" in item for item in marks_c)
    assert case_c["household"]["mortgage_balance"] == {"status": "confirmed_absent"}
    assert case_c["members"][0]["critical"]["amount"] == "50"
    assert case_c["members"][0]["critical"]["term_end_age"]["status"] == "unknown"
    assert case_c["title"] == "38岁女士与女儿的家庭保障测算"
    loaded = load_case(case_c)
    assert loaded["members"][0]["annual_income"]["yuan"] == Decimal("240000.00")
    assert loaded["household"]["mortgage_balance"]["yuan"] is None
    assert loaded["household"]["mortgage_balance"]["status"] == "confirmed_absent"
    assert member(calculate(load_demo("dual-income")), "death", "张先生")["gap_exact_yuan"] == "770000.00"


def test_nl_permissions_mock_and_limit(nl_server):
    base, mock = nl_server
    anon = Session(base)
    assert anon.call("/api/gap/nl", {"text": "我35岁", "fictional": True})[0] == 401
    buyer = Session(base)
    assert buyer.call("/api/register", _stamp(base, {
        "email": "nl-buyer@zhiquan-demo.org", "password": "Buyer-pass-123", "consent": True}))[0] == 200
    denied = buyer.call("/api/gap/nl", {"text": "我35岁年收30万", "fictional": True})
    assert denied[0] == 403
    assert "一句话生成需专业版" in denied[1]["message"]
    admin = Session(base)
    assert admin.call("/api/register", _stamp(base, {
        "email": "nl-admin@zhiquan-demo.org", "password": "Admin-pass-123", "consent": True}))[0] == 200
    assert buyer.call("/api/pro-apply", {"plan": "pro", "period": "month"})[0] == 200
    inbox = admin.call("/api/admin/inbox")[1]
    aid = inbox["applications"][0]["id"]
    assert admin.call("/api/admin/pro-apply", {"id": aid, "action": "approve"})[0] == 200
    missing = buyer.call("/api/gap/nl", {"text": "我35岁年收30万", "fictional": True})
    assert missing[0] == 200
    assert missing[1]["ok"] is False
    assert "未配置" in missing[1]["message"]
    mock.write_text(json.dumps({
        "title": "口述 我",
        "household": {"mortgage_balance": {"status": "confirmed", "amount": "90", "unit": "wan"}},
        "members": [{
            "role": "self", "label": "我", "age": 35,
            "annual_income": {"status": "confirmed", "amount": "30", "unit": "wan"},
        }],
    }, ensure_ascii=False), encoding="utf-8")
    first = buyer.call("/api/gap/nl", {"text": "我35岁年收30万，房贷90万", "fictional": True})
    assert first[0] == 200 and first[1]["ok"] is True
    assert first[1]["case"]["members"][0]["annual_income"]["amount"] == "30"
    assert first[1]["case"]["members"][0]["life"]["status"] == "unknown"
    assert "我35岁" not in json.dumps(first[1]["highlights"])
    second = buyer.call("/api/gap/nl", {"text": "再说一句", "fictional": True})
    assert second[0] == 200
    third = buyer.call("/api/gap/nl", {"text": "第三句", "fictional": True})
    assert third[0] == 429
    assert load_case(first[1]["case"])["input_hash"]
    assert member(calculate(load_demo("dual-income")), "death", "张先生")["gap_exact_yuan"] == "770000.00"
