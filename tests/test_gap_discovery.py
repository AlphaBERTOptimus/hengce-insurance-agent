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


def test_blank_amount_stays_unknown_and_prefill_is_confirmed():
    clean, err = answers_from_client({
        "title": "客户甲家",
        "members": [{
            "role": "self",
            "label": "客户甲",
            "age": 45,
            "annual_income": {"status": "confirmed", "amount": "5.7", "unit": "wan"},
            "life": {"status": "unknown"},
            "critical": {"status": "unknown"},
        }],
        "household": {
            "living_expense": {"status": "confirmed", "amount": "3.6", "unit": "wan"},
            "education_annual": {"status": "confirmed", "amount": "0.4", "unit": "wan"},
            "mortgage_balance": {"status": "unknown"},
            "mortgage_payment_monthly": {"status": "unknown"},
            "other_debt": {"status": "unknown"},
        },
    })
    assert err is None
    built = case_from_answers(clean, {})
    assert built["ok"] is True
    loaded = load_case(built["case"])
    income = loaded["members"][0]["annual_income"]
    assert income["status"] == "confirmed"
    assert income["yuan"] == Decimal("57000.00")
    assert loaded["members"][0]["life"]["status"] == "unknown"
    assert loaded["members"][0]["life"]["yuan"] is None
    assert loaded["household"]["living_expense"]["yuan"] == Decimal("36000.00")
    mortgage = loaded["household"]["mortgage_balance"]
    assert mortgage["status"] == "unknown"
    assert mortgage["yuan"] is None
    assert mortgage.get("amount") in (None, "")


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
    assert member(fresh, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert member(fresh, "death", "张太太")["gap_exact_yuan"] == "1070000.00"
    assert member(fresh, "critical", "张先生")["gap_exact_yuan"] == "740000.00"
    assert member(fresh, "critical", "张太太")["gap_exact_yuan"] == "610000.00"
    assert member(fresh, "critical", "张小明")["gap_exact_yuan"] == "300000.00"
    single = calculate(load_demo("single-income"))
    assert member(single, "death", "李先生")["gap_exact_yuan"] == "1050000.00"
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
        "HENGCE_ADMIN_EMAILS": "know-admin@zhiquan-demo.org",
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
        "email": "know-broker@zhiquan-demo.org", "password": "Broker-pass-123", "consent": True}))[0] == 200
    assert admin.call("/api/register", _stamp(base, {
        "email": "know-admin@zhiquan-demo.org", "password": "Admin-pass-123", "consent": True}))[0] == 200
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
        "email": "know-basic@zhiquan-demo.org", "password": "Basic-pass-123", "consent": True}))[0] == 200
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


def test_qr_png_draws_the_link_and_not_a_client_name():
    from io import BytesIO

    from PIL import Image

    from hengce_core.gap_workbench.qr_card import CAPTION, FILENAME, qr_matrix, questionnaire_qr_png

    url = "https://example.test/gap/q/abc"
    matrix = qr_matrix(url, mask=0)
    assert "".join(str(bit) for bit in matrix[0]).startswith("1111111")
    assert qr_matrix(url, mask=0) == matrix
    assert qr_matrix(url + "x", mask=0) != matrix
    png = questionnaire_qr_png(url)
    assert png.startswith(b"\x89PNG")
    assert "阿强".encode() not in png
    assert b"13800138000" not in png
    image = Image.open(BytesIO(png)).convert("RGB")
    assert image.height > image.width
    module, quiet = 8, 4
    side = (len(matrix) + quiet * 2) * module
    x0 = (image.width - side) // 2
    y0 = 24 + 72 + 16
    for row, col in ((0, 0), (0, len(matrix) - 1), (8, 14)):
        pixel = image.getpixel((x0 + (col + quiet) * module + module // 2, y0 + (row + quiet) * module + module // 2))
        assert (pixel[0] < 128) is bool(matrix[row][col])
    assert CAPTION == "微信扫码填写家庭问卷"
    assert FILENAME == "zhiquan-questionnaire-qr.png"
    script = (ROOT / "local-test" / "web" / "gap.js").read_text(encoding="utf-8")
    page = (ROOT / "local-test" / "web" / "gap-q.js").read_text(encoding="utf-8")
    html = (ROOT / "local-test" / "web" / "gap-q.html").read_text(encoding="utf-8")
    assert "保存二维码图片" in script and "复制链接" in script
    assert "可把二维码图片或链接发到客户微信，客户在微信里填写提交。" in script
    assert "等待客户填写" in script and "已提交，待导入" in script
    assert 'inputmode="decimal"' in page
    assert "56502" in page and "35869" in page and "4298" in page
    assert "stats.gov.cn/sj/zxfb/202601/t20260119_1962321.html" in page
    assert "不清楚" not in page
    assert "localStorage" not in page and "document.cookie" not in page
    assert "width=device-width" in html


def _logged_in(session) -> bool:
    return any(cookie.name == "hc_sess" and cookie.value for cookie in session.jar)


def _admin(base):
    email = "know-admin@zhiquan-demo.org"
    admin = Session(base)
    code, _body = admin.call("/api/register", _stamp(base, {
        "email": email, "password": "Admin-pass-123", "consent": True}))
    if code == 200 and _logged_in(admin):
        return admin
    admin = Session(base)
    code, body = admin.call("/api/login", _stamp(base, {"email": email, "password": "Admin-pass-123"}))
    assert code == 200 and _logged_in(admin), body
    return admin


def _pro_named(base, tag):
    user = Session(base)
    email = f"{tag}-broker@zhiquan-demo.org"
    assert user.call("/api/register", _stamp(base, {
        "email": email, "password": "Broker-pass-123", "consent": True}))[0] == 200
    assert user.call("/api/pro-apply", {"plan": "pro", "period": "month"})[0] == 200
    admin = _admin(base)
    inbox = admin.call("/api/admin/inbox")[1]
    own = [item for item in inbox["applications"] if item.get("email") == email]
    assert own, inbox
    assert admin.call("/api/admin/pro-apply", {"id": own[0]["id"], "action": "approve"})[0] == 200
    return user


def _broker(base):
    email = "know-broker@zhiquan-demo.org"
    user = Session(base)
    code, body = user.call("/api/login", _stamp(base, {"email": email, "password": "Broker-pass-123"}))
    if code == 200 and _logged_in(user):
        return user
    assert code in (200, 401), body
    return _pro(base)


def test_qr_endpoint_and_sheet_status(know_server):
    from hengce_core.gap_workbench.discovery import STATUS_SUBMITTED, STATUS_WAITING
    from hengce_core.gap_workbench.qr_card import FILENAME, questionnaire_qr_png

    base, _db = know_server
    anon = Session(base)
    assert anon.call("/api/gap/discoveries/abcdefghijklmnopqrstuvwxyz0123456789/qr")[0] == 401
    broker = _broker(base)
    other = _pro_named(base, "other")
    created = broker.call("/api/gap/discoveries", {})
    assert created[0] == 200
    token = created[1]["path"].rsplit("/", 1)[-1]
    listed = broker.call("/api/gap/discoveries")
    assert listed[0] == 200
    mine = [item for item in listed[1]["sheets"] if item["token"] == token][0]
    assert mine["status"] == STATUS_WAITING
    assert mine["submitted"] is False
    req = urlrequest.Request(base + "/api/gap/discoveries/" + token + "/qr?download=1")
    with broker.opener.open(req, timeout=20) as response:
        png = response.read()
        disposition = response.headers.get("Content-Disposition", "")
        assert response.headers.get("Content-Type") == "image/png"
    assert png.startswith(b"\x89PNG")
    assert png == questionnaire_qr_png(base + "/gap/q/" + token)
    assert f'filename="{FILENAME}"' in disposition
    assert token not in disposition
    assert "阿强" not in disposition
    assert other.call("/api/gap/discoveries/" + token + "/qr")[0] == 404
    submitted = anon.call("/api/gap/q/" + token, _sample())
    assert submitted[0] == 200
    again = broker.call("/api/gap/discoveries")
    mine = [item for item in again[1]["sheets"] if item["token"] == token][0]
    assert mine["status"] == STATUS_SUBMITTED
    assert "核对" not in mine["status"]


def test_questionnaire_opens_in_wechat_browser(know_server):
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    base, _db = know_server
    broker = _broker(base)
    created = broker.call("/api/gap/discoveries", {})
    assert created[0] == 200
    url = base + created[1]["path"]
    agent = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.49(0x1800312a) NetType/WIFI Language/zh_CN"
    )
    with sync_playwright() as play:
        browser = play.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844}, user_agent=agent)
            page.goto(url, wait_until="networkidle")
            page.wait_for_selector("#q-form")
            assert "MicroMessenger" in page.evaluate("() => navigator.userAgent")
            assert page.locator("input[inputmode=decimal]").count() >= 1
            assert page.locator("[data-key=age]").input_value() == "45"
            assert page.locator("text=不清楚").count() == 0
            assert "金额已按全国平均水平预填" in page.content()
            submit = page.locator("button.primary")
            box = submit.bounding_box()
            assert box["height"] >= 44
            assert box["width"] >= 300
            assert "请先登录" not in page.content()
            assert "不需要登录" in page.locator("#q-status").inner_text()
        finally:
            browser.close()
