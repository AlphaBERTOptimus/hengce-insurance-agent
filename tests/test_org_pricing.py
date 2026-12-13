"""机构账号、看板计数，以及名单内邮箱自动开通专业版。"""

import base64
from urllib.parse import quote
import os
import socket
import sqlite3
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path
from urllib import request as urlrequest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from tests.test_gap_billing import Session, _stamp  # noqa: E402

LISTED = "listed-pro@zhiquan-demo.org"
PLAIN = "plain-user@zhiquan-demo.org"
ORG_A = "a-admin@zhiquan-demo.org"
MEMBER = "a-member@zhiquan-demo.org"
ORG_B = "b-admin@zhiquan-demo.org"
CLIENT_KEYS = {"title", "amount", "answers", "case", "label", "income", "household", "goals", "age", "yuan"}


def _tiny_png() -> str:
    buf = BytesIO()
    Image.new("RGB", (8, 8), (23, 53, 44)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _walk(obj):
    if isinstance(obj, dict):
        assert CLIENT_KEYS.isdisjoint(obj)
        for value in obj.values():
            _walk(value)
    elif isinstance(obj, list):
        for value in obj:
            _walk(value)


def test_price_cards_use_the_new_copy():
    library = (ROOT / "local-test" / "web" / "library.html").read_text(encoding="utf-8")
    for phrase in ("报告版", "¥39", "专业版", "¥249", "按月付款 · 签约 12 个月", "机构版", "按人数报价", "3 人起",
                   "预约机构演示", "申请开通", "联系购买",
                   "问答和测算结果是需求分析辅助，不构成投保建议，也不推荐产品，不承诺收益。"):
        assert phrase in library
    assert "计划中" not in library
    assert "¥69" not in library
    assert "¥299" not in library
    assert "最受欢迎" not in library
    pages = "\n".join((ROOT / "local-test" / "web").glob("*.html") and [
        path.read_text(encoding="utf-8") for path in (ROOT / "local-test" / "web").glob("*.html")
    ])
    assert "¥69" not in pages
    assert "¥299" not in pages


def test_org_access_and_listed_pro(tmp_path):
    db_path = tmp_path / "u.db"
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(db_path),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": LISTED,
        "HENGCE_PRO_EMAILS": "  Listed-Pro@Zhiquan-Demo.org ",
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
        listed = Session(base)
        assert listed.call("/api/register", _stamp(base, {
            "email": LISTED, "password": "Broker-pass-123", "consent": True}))[0] == 200
        me = listed.call("/api/me")[1]
        assert me["plan"] == "pro"
        plain = Session(base)
        assert plain.call("/api/register", _stamp(base, {
            "email": PLAIN, "password": "Broker-pass-123", "consent": True}))[0] == 200
        assert plain.call("/api/me")[1]["plan"] != "pro"
        with sqlite3.connect(db_path) as saved:
            saved.execute("UPDATE users SET plan='free', plan_until=NULL WHERE email=?", (LISTED,))
        assert listed.call("/api/login", _stamp(base, {"email": LISTED, "password": "Broker-pass-123"}))[0] == 200
        assert listed.call("/api/me")[1]["plan"] == "pro"

        admin_a = Session(base)
        assert admin_a.call("/api/register", _stamp(base, {
            "email": ORG_A, "password": "Broker-pass-123", "consent": True}))[0] == 200
        assert admin_a.call("/api/me")[1]["plan"] != "pro"
        created = listed.call("/api/admin/org-create", {"name": "知全经纪有限公司", "seat_limit": 2, "email": ORG_A})
        assert created[0] == 200, created[1]
        org_a = created[1]["org"]["id"]
        assert admin_a.call("/api/me")[1]["plan"] == "pro"
        invited = admin_a.call("/api/org/invite", {"email": MEMBER})
        assert invited[0] == 200, invited[1]
        full = admin_a.call("/api/org/invite", {"email": "full-seat@zhiquan-demo.org"})
        assert full[0] == 400
        assert "名额已满" in full[1]["message"]
        member = Session(base)
        assert member.call("/api/register", _stamp(base, {
            "email": MEMBER, "password": "Broker-pass-123", "consent": True}))[0] == 200
        assert member.call("/api/me")[1]["plan"] == "pro"
        assert member.call("/api/gap/discoveries", {})[0] == 200
        assert member.call("/org")[0] == 403
        assert member.call("/api/org")[0] == 403

        admin_b = Session(base)
        assert admin_b.call("/api/register", _stamp(base, {
            "email": ORG_B, "password": "Broker-pass-123", "consent": True}))[0] == 200
        created_b = listed.call("/api/admin/org-create", {"name": "安和经纪", "seat_limit": 3, "email": ORG_B})
        assert created_b[0] == 200, created_b[1]
        org_b = created_b[1]["org"]["id"]
        crossed = admin_a.call(f"/api/org?org_id={org_b}")
        assert crossed[0] == 403
        assert "安和" not in str(crossed[1])
        own = admin_a.call("/api/org")
        assert own[0] == 200
        assert own[1]["org"]["id"] == org_a
        joined = own[1]["org"]["members"][0]["joined_at"]
        assert len(joined) == 16 and joined[10] == " " and "T" not in joined
        assert "安和" not in str(own[1])
        usage = admin_a.call("/api/org/usage?range=week&title=" + quote("阿强") + f"&amount=19.5&org_id={org_b}")
        assert usage[0] == 403
        clean = admin_a.call("/api/org/usage?range=month&title=" + quote("阿强") + "&amount=19.5")
        assert clean[0] == 200, clean[1]
        _walk(clean[1])
        dumped = str(clean[1])
        assert "阿强" not in dumped
        assert "19.5" not in dumped
        assert "answers" not in clean[1]

        stopped = admin_a.call("/api/org/member", {"email": MEMBER, "action": "disable"})
        assert stopped[0] == 200, stopped[1]
        assert member.call("/api/me")[1]["plan"] != "pro"
        denied = member.call("/api/gap/discoveries", {})
        assert denied[0] == 403

        marked = admin_a.call("/api/org/profile", {"name": "知全经纪有限公司", "logo": _tiny_png()})
        assert marked[0] == 200, marked[1]
        sheet = admin_a.call("/api/gap/discoveries", {})
        assert sheet[0] == 200
        page = urlrequest.urlopen(base + sheet[1]["path"], timeout=10).read().decode()
        assert "知全经纪有限公司" in page
        assert "由知全提供" in page
        assert '<p class="kicker">' not in page
        assert "阿强" not in page
    finally:
        proc.terminate()
        proc.wait(5)
