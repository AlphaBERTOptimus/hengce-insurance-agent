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
    assert member(calculate(load_demo("dual-income")), "death", "成员甲")["gap_exact_yuan"] == "770000.00"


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
        "HENGCE_ADMIN_EMAILS": "nl-admin@hengce-demo.org",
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


def test_nl_permissions_mock_and_limit(nl_server):
    base, mock = nl_server
    anon = Session(base)
    assert anon.call("/api/gap/nl", {"text": "我35岁", "fictional": True})[0] == 401
    buyer = Session(base)
    assert buyer.call("/api/register", _stamp(base, {
        "email": "nl-buyer@hengce-demo.org", "password": "Buyer-pass-123", "consent": True}))[0] == 200
    denied = buyer.call("/api/gap/nl", {"text": "我35岁年收30万", "fictional": True})
    assert denied[0] == 403
    assert "一句话生成需专业版" in denied[1]["message"]
    admin = Session(base)
    assert admin.call("/api/register", _stamp(base, {
        "email": "nl-admin@hengce-demo.org", "password": "Admin-pass-123", "consent": True}))[0] == 200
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
    assert member(calculate(load_demo("dual-income")), "death", "成员甲")["gap_exact_yuan"] == "770000.00"
