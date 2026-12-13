"""导出 PDF 的额度：未开通拒绝，扣一份，同一输入不重复扣，专业版不限。"""

import base64
import json
import sys
from http.cookiejar import CookieJar
from io import BytesIO
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import HTTPError

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.captcha import recognize  # noqa: E402
from tests.test_gap_workbench import load_demo, member  # noqa: E402


@pytest.fixture(scope="module")
def gap_server(tmp_path_factory):
    import os
    import socket
    import subprocess
    import time

    tmp = tmp_path_factory.mktemp("gap-bill")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = dict(os.environ)
    env.update({
        "HENGCE_DB": str(tmp / "u.db"),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "gap-admin@zhiquan-demo.org",
    })
    env.pop("PORT", None)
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
        yield base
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
                raw = response.read()
                kind = response.headers.get("Content-Type", "")
                if kind.startswith("application/pdf"):
                    return response.status, raw
                return response.status, json.loads(raw.decode() or "{}")
        except HTTPError as exc:
            body = exc.read()
            try:
                parsed = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                parsed = {"raw": body[:40]}
            return exc.code, parsed


def _png(color=(23, 53, 44)):
    buf = BytesIO()
    Image.new("RGB", (16, 8), color).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _confirm(base, case, session):
    code, body = session.call("/api/gap/calculate", {"case": case})
    assert code == 200, body
    result = body["result"]
    return {
        "case": case,
        "draft": False,
        "confirmation": {"input_hash": result["input_hash"], "operator_label": "王经理"},
        "brand": {"firm": "示例经纪", "logo": _png()},
    }, result


def test_report_credit_rules(gap_server):
    base = gap_server
    anon = Session(base)
    demo = load_demo("dual-income")
    code, body = anon.call("/api/gap/calculate", {"case": demo})
    assert code == 200
    assert member(body["result"], "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert "product_refs" not in body["result"]
    real = json.loads(json.dumps(demo))
    real["fictional"] = False
    real["title"] = "客户甲"
    assert anon.call("/api/gap/calculate", {"case": real})[0] == 401
    assert anon.call("/api/gap/pdf", {"case": real, "draft": True})[0] == 401

    user = Session(base)
    assert user.call("/api/register", _stamp(base, {
        "email": "buyer@zhiquan-demo.org", "password": "Buyer-pass-123", "consent": True}))[0] == 200
    refused_pick = user.call("/api/gap/product-pick", {
        "member_id": "m1", "kind": "death", "mode": "manual",
        "product_name": "本机构示例定期寿", "insurer": "示例人寿", "category": "寿险",
        "note": "本机构常用来讨论定期寿。",
    })
    assert refused_pick[0] == 403
    assert refused_pick[1]["error"] == "pro_required"
    logged, seen = user.call("/api/gap/calculate", {"case": demo})
    assert logged == 200
    assert seen["result"]["input_hash"] == body["result"]["input_hash"]
    names = [card["product_name"] for block in seen["result"]["product_refs"] for card in block["products"]]
    assert "中意守护挚爱3.0定期寿险（互联网专属）" in names
    assert "中英人寿爱守护C款重大疾病保险" in names
    payload, result = _confirm(base, demo, user)
    code, denied = user.call("/api/gap/pdf", payload)
    assert code == 402 and denied["error"] == "report_required"

    admin = Session(base)
    assert admin.call("/api/register", _stamp(base, {
        "email": "gap-admin@zhiquan-demo.org", "password": "Admin-pass-123", "consent": True}))[0] == 200
    code, granted = admin.call("/api/admin/report-credit", {"email": "buyer@zhiquan-demo.org", "credits": 1, "paid_yuan": 39})
    assert code == 200 and granted["credits"] == 1

    code, pdf = user.call("/api/gap/pdf", payload)
    assert code == 200 and pdf[:4] == b"%PDF"
    me = user.call("/api/me")[1]
    assert me["report_credits"] == 0
    code, again = user.call("/api/gap/pdf", payload)
    assert code == 200 and again[:4] == b"%PDF"
    assert user.call("/api/me")[1]["report_credits"] == 0

    changed = json.loads(json.dumps(demo))
    changed["household"]["living_expense"]["amount"] = "160001"
    other, _other_result = _confirm(base, changed, user)
    assert user.call("/api/gap/pdf", other)[0] == 402
    assert admin.call("/api/admin/report-credit", {"email": "buyer@zhiquan-demo.org", "credits": 1})[1]["credits"] == 1
    assert user.call("/api/gap/pdf", other)[0] == 200
    assert user.call("/api/me")[1]["report_credits"] == 0

    assert user.call("/api/pro-apply", {"plan": "pro", "period": "month"})[0] == 200
    _code, inbox = admin.call("/api/admin/inbox")
    aid = inbox["applications"][0]["id"]
    assert admin.call("/api/admin/pro-apply", {"id": aid, "action": "approve"})[0] == 200
    pro_case = json.loads(json.dumps(demo))
    pro_case["title"] = "张先生一家专业版"
    pro_payload, _pro_result = _confirm(base, pro_case, user)
    assert user.call("/api/gap/pdf", pro_payload)[0] == 200
    assert user.call("/api/me")[1]["report_credits"] == 0
    assert user.call("/api/me")[1]["plan"] == "pro"
    before = user.call("/api/gap/calculate", {"case": pro_case})[1]["result"]["input_hash"]
    swapped = user.call("/api/gap/product-pick", {
        "member_id": "m1", "kind": "death", "mode": "manual",
        "product_name": "本机构示例定期寿", "insurer": "示例人寿", "category": "寿险",
        "note": "本机构常用来讨论定期寿。",
    })
    assert swapped[0] == 200
    after = user.call("/api/gap/calculate", {"case": pro_case})
    assert after[0] == 200
    assert after[1]["result"]["input_hash"] == before
    assert any(card.get("source") == "org" and card["product_name"] == "本机构示例定期寿"
               for block in after[1]["result"]["product_refs"] for card in block["products"])
    code, marked = user.call("/api/gap/pdf", pro_payload)
    assert code == 200 and marked[:4] == b"%PDF"
    from io import BytesIO
    from pypdf import PdfReader
    marked_text = "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(marked)).pages)
    assert "机构自选" in marked_text
    assert "本机构示例定期寿" in marked_text
    assert user.call("/api/me")[1]["report_credits"] == 0
    bad = dict(payload)
    bad["brand"] = {"firm": "示例经纪", "logo": "data:image/png;base64,not-a-png"}
    # 这份输入已经付过，坏标志应被忽略。
    code, ignored = user.call("/api/gap/pdf", bad)
    assert code == 200 and ignored[:4] == b"%PDF"

    draft = user.call("/api/gap/pdf", {"case": demo, "draft": True, "brand": bad["brand"]})
    assert draft[0] == 410
    assert "不再提供草稿" in draft[1]["message"]
    assert user.call("/api/me")[1]["report_credits"] == 0
    pending = json.loads(json.dumps(demo))
    pending["members"][0]["annual_income"]["status"] = "stated_pending"
    pending_code, pending_body = user.call("/api/gap/calculate", {"case": pending})
    assert pending_code == 200
    assert pending_body["result"]["confirmation"]["eligible"] is False
    blocked_code, blocked = user.call("/api/gap/pdf", {
        "case": pending,
        "draft": False,
        "confirmation": {"input_hash": pending_body["result"]["input_hash"], "operator_label": "王经理"},
    })
    assert blocked_code == 409
    assert "不能导出 PDF" in blocked["confirmation"]["reason"]
    assert result["input_hash"]
