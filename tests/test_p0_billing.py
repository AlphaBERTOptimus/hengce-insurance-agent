"""试用额度、订单开通和到期提醒。"""

import json
import sqlite3
import sys
from datetime import timedelta
from http.cookiejar import CookieJar
from io import BytesIO
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import HTTPError

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.billing import add_months, backup_database  # noqa: E402
from hengce_core.captcha import recognize  # noqa: E402
from hengce_core.gap import SAMPLE_EXPECTED, SAMPLE_SLOTS  # noqa: E402
from hengce_core.gap_workbench.engine import calculate  # noqa: E402
from tests.test_gap_workbench import load_demo, member  # noqa: E402


@pytest.fixture(scope="module")
def bill_server(tmp_path_factory):
    import os
    import socket
    import subprocess
    import time

    tmp = tmp_path_factory.mktemp("p0-bill")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    db_path = tmp / "u.db"
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(db_path),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "bill-admin@zhiquan-demo.org",
    })
    env.pop("PORT", None)
    env.pop("ZHIQUAN_GOOGLE_CLIENT_ID", None)
    env.pop("ZHIQUAN_GOOGLE_CLIENT_SECRET", None)
    env.pop("ZHIPU_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    env.pop("RESEND_API_KEY", None)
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


def _stamp(base, payload):
    meta = json.loads(urlrequest.urlopen(base + "/api/captcha", timeout=10).read().decode())
    image = urlrequest.urlopen(base + meta["image"], timeout=10).read()
    out = dict(payload)
    out["captcha_id"] = meta["id"]
    out["captcha_answer"] = recognize(image)
    return out


class Session:
    def __init__(self, base):
        self.base = base
        self.jar = CookieJar()
        self.opener = urlrequest.build_opener(urlrequest.HTTPCookieProcessor(self.jar))

    def call(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = urlrequest.Request(self.base + path, data=data, method="POST" if payload is not None else "GET")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=20) as response:
                body = response.read()
                kind = response.headers.get("Content-Type", "")
                if "html" in kind or path in ("/order", "/login", "/pricing"):
                    return response.status, body.decode("utf-8", "replace")
                return response.status, json.loads(body.decode() or "{}")
        except HTTPError as exc:
            body = exc.read()
            try:
                parsed = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                parsed = body.decode("utf-8", "replace")
            return exc.code, parsed

    def register(self, email, password="Trial-pass-123"):
        return self.call("/api/register", _stamp(self.base, {"email": email, "password": password, "consent": True}))


def _gap_numbers():
    dual = calculate(load_demo("dual-income"))
    single = calculate(load_demo("single-income"))
    assert member(dual, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert member(dual, "death", "张太太")["gap_exact_yuan"] == "1070000.00"
    assert member(dual, "critical", "张先生")["gap_exact_yuan"] == "740000.00"
    assert member(dual, "critical", "张太太")["gap_exact_yuan"] == "610000.00"
    assert member(dual, "critical", "张小明")["gap_exact_yuan"] == "300000.00"
    assert member(single, "death", "李先生")["gap_exact_yuan"] == "1050000.00"
    assert single["compare"][0]["rows"][0]["gap_exact_yuan"] == "682000.00"


def test_gap_figures_unchanged():
    _gap_numbers()


def test_backup_does_nothing_without_a_disk(tmp_path):
    db = tmp_path / "zhiquan.db"
    sqlite3.connect(db).close()
    assert backup_database(str(db), "2026-12-14", False) is False
    assert not (tmp_path / "backups").exists()


def test_backup_keeps_seven_copies(tmp_path, monkeypatch):
    db = tmp_path / "zhiquan.db"
    sqlite3.connect(db).close()
    monkeypatch.setattr("hengce_core.billing.disk_reminder", lambda *_args: "")
    for day in range(1, 10):
        assert backup_database(str(db), f"2026-03-{day:02d}", True) is True
    copies = sorted((tmp_path / "backups").glob("zhiquan-*.db"))
    assert len(copies) == 7
    assert copies[0].name == "zhiquan-2026-03-03.db"


def test_add_months_uses_the_same_day():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Asia/Shanghai")
    assert add_months(datetime(2026, 12, 14, 9, 0, tzinfo=zone)).date().isoformat() == "2027-01-14"
    assert add_months(datetime(2026, 1, 31, 9, 0, tzinfo=zone)).date().isoformat() == "2026-02-28"


def test_trial_counts_questions_and_resets_by_day(bill_server):
    base, db_path = bill_server
    user = Session(base)
    assert user.register("trial@zhiquan-demo.org")[0] == 200
    me = user.call("/api/me")[1]
    assert me["daily_limit"] == 5
    assert me["report_credits"] == 1
    payload = {"age": 35, "name": "客户", "slots": SAMPLE_SLOTS}
    first = user.call("/api/advisor-gap", payload)
    assert first[0] == 200, first[1]
    assert first[1]["result"]["items"]["life"]["gap"] == SAMPLE_EXPECTED["life"]
    assert first[1]["used_today"] == 1
    for _ in range(4):
        assert user.call("/api/advisor-gap", payload)[0] == 200
    blocked = user.call("/api/advisor-gap", payload)
    assert blocked[0] == 429
    assert "免费体验今天的 5 次已用完" in blocked[1]["message"]
    assert blocked[1]["href"] == "/order"
    with sqlite3.connect(db_path) as saved:
        saved.execute("UPDATE usage SET day='2000-01-01'")
        saved.commit()
    again = user.call("/api/advisor-gap", payload)
    assert again[0] == 200
    assert again[1]["used_today"] == 1


def test_order_confirmation_activates_reports_and_pro(bill_server):
    base, db_path = bill_server
    login = urlrequest.urlopen(base + "/login", timeout=10).read().decode()
    assert "用 Google 账号登录" not in login
    order_page = Path(ROOT / "local-test/web/order.html").read_text(encoding="utf-8")
    assert "付款方式还没设置好，请先给我们留言，我们会把付款方式发给你。" in order_page
    user = Session(base)
    assert user.register("buyer2@zhiquan-demo.org")[0] == 200
    page = user.call("/order")
    assert page[0] == 200
    assert "付款方式还没设置好，请先给我们留言，我们会把付款方式发给你。" in page[1]
    created = user.call("/api/orders", {"kind": "report", "quantity": 2})
    assert created[0] == 200
    assert created[1]["message"] == "已收到你的订单，我们核对到账后会为你开通。"
    assert created[1]["amount_cny"] == 78
    assert created[1]["payment"]["configured"] is False
    admin = Session(base)
    assert admin.register("bill-admin@zhiquan-demo.org", "Admin-pass-123")[0] == 200
    inbox = admin.call("/api/admin/orders")[1]
    assert inbox["disk_reminder"]
    assert inbox["pending"]
    oid = inbox["pending"][0]["id"]
    confirmed = admin.call("/api/admin/order", {"id": oid, "action": "confirm", "amount": 78, "method": "transfer"})
    assert confirmed[0] == 200
    assert user.call("/api/me")[1]["report_credits"] == 3
    pack = user.call("/api/orders", {"kind": "report", "quantity": 10})
    assert pack[1]["amount_cny"] == 299
    pack_id = [row["id"] for row in admin.call("/api/admin/orders")[1]["pending"] if row["order_no"] == pack[1]["order_no"]][0]
    assert admin.call("/api/admin/order", {"id": pack_id, "action": "cancel"})[0] == 200
    pro = user.call("/api/orders", {"kind": "pro", "quantity": 1})
    assert pro[1]["amount_cny"] == 249
    pro_id = admin.call("/api/admin/orders")[1]["pending"][0]["id"]
    done = admin.call("/api/admin/order", {"id": pro_id, "action": "confirm", "amount": 249, "method": "qr"})
    assert done[0] == 200
    me = user.call("/api/me")[1]
    assert me["plan"] == "pro"
    assert me["daily_limit"] == 100
    from datetime import datetime
    from zoneinfo import ZoneInfo
    expected = add_months(datetime.now(ZoneInfo("Asia/Shanghai"))).date().isoformat()
    assert me["plan_until"][:10] == expected
    extra = user.call("/api/orders", {"kind": "report", "quantity": 1})
    assert extra[0] == 200
    cancel_id = admin.call("/api/admin/orders")[1]["pending"][0]["id"]
    assert admin.call("/api/admin/order", {"id": cancel_id, "action": "cancel"})[0] == 200
    assert user.call("/api/me")[1]["plan"] == "pro"
    assert not (Path(db_path).parent / "backups").exists()


def test_expiry_reminders_at_seven_three_and_zero(bill_server):
    base, db_path = bill_server
    from datetime import datetime
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Asia/Shanghai")
    today = datetime.now(zone).date()
    user = Session(base)
    assert user.register("renew@zhiquan-demo.org")[0] == 200
    with sqlite3.connect(db_path) as saved:
        user_id = saved.execute("SELECT id FROM users WHERE email=?", ("renew@zhiquan-demo.org",)).fetchone()[0]
    for days in (7, 3, 0):
        until = datetime.combine(today + timedelta(days=days), datetime.min.time(), zone).replace(hour=18)
        if days == 0 and until <= datetime.now(zone):
            until = datetime.now(zone) + timedelta(minutes=30)
            if until.date() != today:
                until = datetime.combine(today, datetime.max.time(), zone).replace(microsecond=0)
        with sqlite3.connect(db_path) as saved:
            saved.execute("UPDATE users SET plan='pro', plan_until=? WHERE id=?", (until.isoformat(timespec="seconds"), user_id))
            saved.commit()
        me = user.call("/api/me")[1]
        assert me["expiry_notice"]["days"] == days
        assert str(days) in me["expiry_notice"]["message"] or (days == 0 and "今天到期" in me["expiry_notice"]["message"])
        assert me["expiry_notice"]["href"] == "/order?plan=pro"
    with sqlite3.connect(db_path) as saved:
        sent = saved.execute("SELECT COUNT(*) FROM expiry_notices").fetchone()[0]
    assert sent == 0
    with sqlite3.connect(db_path) as saved:
        saved.execute("UPDATE users SET plan='free', plan_until=NULL WHERE id=?", (user_id,))
        saved.commit()
    still = user.call("/api/advisor-gap", {"age": 35, "name": "客户", "slots": SAMPLE_SLOTS})
    assert still[0] == 200
    assert still[1]["daily_limit"] == 5
