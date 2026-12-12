"""客户问卷：权限、过期、导入即删、未知不当成 0。"""

import json
from decimal import Decimal
import os
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib import request as urlrequest

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.gap_workbench.discovery import (  # noqa: E402
    answers_from_client,
    case_from_answers,
    expiry,
    stencil_case,
    stencil_catalog,
)
from hengce_core.gap_workbench.engine import calculate  # noqa: E402
from hengce_core.gap_workbench.model import load_case  # noqa: E402
from tests.test_gap_billing import Session, _stamp  # noqa: E402
from tests.test_gap_workbench import load_demo, member  # noqa: E402


def test_unknown_is_not_zero_and_templates_are_labelled():
    created = datetime(2026, 12, 12, 9, 0, 0)
    assert expiry(created) - created == timedelta(days=7)
    raw = {
        "title": "阿强家",
        "household": {
            "living_expense": {"status": "unknown", "amount": "0", "unit": "wan"},
            "education_annual": {"status": "unknown", "amount": "0", "unit": "wan"},
            "mortgage_balance": {"status": "confirmed", "amount": "80", "unit": "wan"},
        },
        "members": [
            {
                "role": "self",
                "label": "阿强",
                "age": 35,
                "annual_income": {"status": "confirmed", "amount": "19.5", "unit": "wan"},
                "life": {"status": "unknown", "amount": "0", "unit": "wan"},
            },
            {
                "role": "child",
                "label": "孩子",
                "age": {"status": "unknown", "value": 0},
                "annual_income": {"status": "unknown", "amount": 0},
            },
        ],
        "goals": ["孩子上学"],
    }
    clean, err = answers_from_client(raw)
    assert err is None
    assert clean["household"]["living_expense"] == {"status": "unknown"}
    assert "amount" not in clean["members"][0]["life"]
    assert clean["members"][1]["age"] == {"status": "unknown"}
    blocked = case_from_answers(clean, {})
    assert blocked["ok"] is False
    assert blocked["needs_age"] == [{"index": 1, "label": "孩子"}]
    child_lines = [line for line in blocked["review"] if line["who"] == "孩子"]
    assert all(line["field"] != "年收入" for line in child_lines)
    assert any(line["who"] == "家庭" and line["field"] == "每年教育支出" and "不会当成 0" in line["value"] for line in blocked["review"])
    built = case_from_answers(clean, {"1": 6})
    loaded = load_case(built["case"])
    assert loaded["members"][1]["age"] == 6
    assert loaded["members"][0]["life"]["yuan"] is None
    assert loaded["members"][1]["annual_income"]["status"] == "confirmed_absent"
    assert loaded["members"][1]["annual_income"]["yuan"] is None
    assert loaded["members"][1]["education_annual"]["yuan"] is None
    assert loaded["household"]["living_expense"]["yuan"] is None
    assert "education_annual" not in loaded["household"]
    refused, message = answers_from_client({"members": [{"label": "13800138000", "role": "self", "age": 30}]})
    assert refused is None
    assert "13800138000" not in message
    assert len(stencil_catalog()) >= 4
    for item in stencil_catalog():
        case = stencil_case(item["id"])
        assert case["title"].startswith("示例假设")
        assert case["fictional"] is True
        assert "真实客户" in case["priorities"][0]["client_note"]
    fresh = calculate(load_demo("dual-income"))
    assert member(fresh, "death", "成员甲")["gap_exact_yuan"] == "770000.00"
    assert member(fresh, "death", "成员乙")["gap_exact_yuan"] == "1070000.00"
    assert member(fresh, "critical", "成员甲")["gap_exact_yuan"] == "740000.00"
    assert member(fresh, "critical", "成员乙")["gap_exact_yuan"] == "610000.00"
    assert member(fresh, "critical", "成员丙")["gap_exact_yuan"] == "300000.00"
    single = calculate(load_demo("single-income"))
    assert member(single, "death", "成员甲")["gap_exact_yuan"] == "1050000.00"
    assert single["compare"][0]["rows"][0]["gap_exact_yuan"] == "682000.00"


@pytest.fixture(scope="module")
def know_server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("know")
    db_path = tmp / "u.db"
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(db_path),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "know-admin@hengce-demo.org",
    })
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
        yield base, db_path
    finally:
        proc.terminate()
        proc.wait(5)


def _pro(base):
    user = Session(base)
    admin = Session(base)
    assert user.call("/api/register", _stamp(base, {
        "email": "know-broker@hengce-demo.org", "password": "Broker-pass-123", "consent": True}))[0] == 200
    assert admin.call("/api/register", _stamp(base, {
        "email": "know-admin@hengce-demo.org", "password": "Admin-pass-123", "consent": True}))[0] == 200
    assert user.call("/api/pro-apply", {"plan": "pro", "period": "month"})[0] == 200
    inbox = admin.call("/api/admin/inbox")[1]
    assert admin.call("/api/admin/pro-apply", {"id": inbox["applications"][0]["id"], "action": "approve"})[0] == 200
    return user


def _sample():
    return {
        "title": "阿强家",
        "household": {"mortgage_balance": {"status": "confirmed", "amount": "80", "unit": "wan"}},
        "members": [
            {"role": "self", "label": "阿强", "age": 35, "annual_income": {"status": "confirmed", "amount": "19.5", "unit": "wan"},
             "life": {"status": "unknown", "amount": "0"}},
            {"role": "child", "label": "孩子", "age": {"status": "unknown", "value": 0},
             "annual_income": {"status": "unknown", "amount": 0}},
        ],
        "goals": ["孩子上学"],
    }


def test_import_keeps_family_amounts_and_uses_a_sentence_title():
    clean, err = answers_from_client({
        "title": "阿强家",
        "household": {"mortgage_balance": {"status": "confirmed", "amount": "120", "unit": "wan"}},
        "members": [
            {"role": "self", "label": "先生", "age": 35, "annual_income": {"status": "confirmed", "amount": "30", "unit": "wan"}},
            {"role": "spouse", "label": "太太", "age": 33, "annual_income": {"status": "confirmed", "amount": "15", "unit": "wan"}},
            {"role": "child", "label": "孩子", "age": 8, "annual_income": {"status": "unknown", "amount": "0"}},
        ],
    })
    assert err is None
    built = case_from_answers(clean, {})
    assert built["ok"] is True
    assert built["case"]["title"] == "35岁男士一家三口保障测算"
    assert built["case"]["household"]["mortgage_balance"]["amount"] == "120"
    assert built["case"]["members"][1]["annual_income"]["amount"] == "15"
    assert built["case"]["members"][2]["annual_income"]["status"] == "confirmed_absent"
    assert "amount" not in built["case"]["members"][2]["annual_income"]
    loaded = load_case(built["case"])
    assert loaded["members"][0]["annual_income"]["yuan"] == Decimal("300000.00")


def test_sheet_permission_expiry_and_delete_on_import(know_server):
    base, db_path = know_server
    anon = Session(base)
    assert anon.call("/api/gap/discoveries", {})[0] == 401
    basic = Session(base)
    assert basic.call("/api/register", _stamp(base, {
        "email": "know-basic@hengce-demo.org", "password": "Basic-pass-123", "consent": True}))[0] == 200
    denied = basic.call("/api/gap/discoveries", {})
    assert denied[0] == 403
    assert denied[1]["message"] == "了解客户需专业版。"
    assert basic.call("/api/gap/stencils")[0] == 403
    broker = _pro(base)
    created = broker.call("/api/gap/discoveries", {})
    assert created[0] == 200
    path = created[1]["path"]
    token = path.rsplit("/", 1)[-1]
    page = urlrequest.urlopen(base + path, timeout=10).read().decode()
    assert "填写的内容会暂时保存在服务器上，经纪人导入后立即删除，最长保留 7 天" in page
    assert "这些内容只用于这位经纪人的保障缺口分析" in page
    opened = anon.call("/api/gap/q/" + token)
    assert opened[0] == 200 and opened[1]["open"] is True
    submitted = anon.call("/api/gap/q/" + token, _sample())
    assert submitted[0] == 200
    assert "19.5" not in submitted[1]["message"]
    review = broker.call("/api/gap/discoveries/" + token)
    assert review[0] == 200
    assert any("不会当成 0" in line["value"] for line in review[1]["review"])
    blocked = broker.call("/api/gap/discoveries/" + token + "/import", {})
    assert blocked[0] == 409
    assert "不会把它当成 0" in blocked[1]["message"]
    still = sqlite3.connect(db_path).execute("SELECT COUNT(*) FROM client_sheets WHERE token=?", (token,)).fetchone()[0]
    assert still == 1
    imported = broker.call("/api/gap/discoveries/" + token + "/import", {"ages": {"1": 6}})
    assert imported[0] == 200
    case = load_case(imported[1]["case"])
    assert case["members"][1]["age"] == 6
    assert case["members"][0]["annual_income"]["yuan"] == Decimal("195000.00")
    assert case["members"][0]["life"]["yuan"] is None
    assert case["members"][1]["annual_income"]["yuan"] is None
    gone = sqlite3.connect(db_path).execute("SELECT COUNT(*) FROM client_sheets WHERE token=?", (token,)).fetchone()[0]
    assert gone == 0
    assert anon.call("/api/gap/q/" + token)[0] == 404
    details = " ".join(
        str(row[0] or "") for row in sqlite3.connect(db_path).execute("SELECT detail FROM events")
    )
    assert "19.5" not in details
    assert "阿强" not in details

    second = broker.call("/api/gap/discoveries", {})
    old = second[1]["path"].rsplit("/", 1)[-1]
    with sqlite3.connect(db_path) as saved:
        saved.execute("UPDATE client_sheets SET expires_at=? WHERE token=?", ("2000-01-01T00:00:00", old))
    listed = broker.call("/api/gap/discoveries")
    assert listed[0] == 200
    assert all(item["token"] != old for item in listed[1]["sheets"])
    assert anon.call("/api/gap/q/" + old)[0] == 404
    stencils = broker.call("/api/gap/stencils")
    assert stencils[0] == 200 and len(stencils[1]["stencils"]) >= 4
    loaded = broker.call("/api/gap/stencils/single")
    assert loaded[0] == 200
    assert loaded[1]["case"]["title"].startswith("示例假设")
    fresh = broker.call("/api/gap/discoveries", {})
    fresh_token = fresh[1]["path"].rsplit("/", 1)[-1]
    phone = anon.call("/api/gap/q/" + fresh_token, {"members": [{"label": "13800138000", "role": "self", "age": 30}]})
    assert phone[0] == 400
    assert "13800138000" not in phone[1]["message"]
    stored = sqlite3.connect(db_path).execute(
        "SELECT answers FROM client_sheets WHERE token=?", (fresh_token,)).fetchone()
    assert stored[0] is None
