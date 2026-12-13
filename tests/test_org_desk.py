"""机构产品库、统一封面、小组主管、月度用量和合规留痕。"""

import json
import sqlite3
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from tests.test_gap_billing import Session, _png, _stamp
from tests.test_gap_workbench import load_demo, member
from tests.test_org_pricing import _walk

NOTICE = "产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。"
ADMIN = "desk-admin@zhiquan-demo.org"
LEAD = "desk-lead@zhiquan-demo.org"
INSIDE = "desk-inside@zhiquan-demo.org"
OUTSIDE = "desk-outside@zhiquan-demo.org"
SITE = "desk-site@zhiquan-demo.org"


def _text(raw: bytes) -> str:
    reader = PdfReader(BytesIO(raw))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def test_cards_and_tease_copy():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "local-test" / "web"
    library = (root / "library.html").read_text(encoding="utf-8")
    home = (root / "index.html").read_text(encoding="utf-8")
    for page in (library, home):
        assert "免费附赠" in page
        assert "专属获客短视频" in page
        assert "价值 ¥1,999" in page
        assert "季度实战训练营" in page
        assert "每天可提问 100 次" in page
        assert "机构产品库" in page
        assert "统一报告模板" in page
        assert "三级权限" in page
        assert "月度团队报告" in page
        assert "合规留痕" in page
        assert "2,000" not in page
        assert "价值 2000" not in page
        assert "价值 ¥2000" not in page
    zh = json.loads((root / "i18n" / "zh.json").read_text(encoding="utf-8"))
    en = json.loads((root / "i18n" / "en.json").read_text(encoding="utf-8"))
    assert zh["home.tease.std"] == "条款大白话问答，每天 100 次"
    assert "全市场" not in zh["home.tease.std"]
    assert en["home.tease.std"] == "Plain-language clause answers, 100 questions a day"
    assert "wider product library" not in en["home.tease.std"]


def test_org_desk_features(tmp_path):
    import os
    import socket
    import subprocess
    import sys
    import time
    from pathlib import Path
    from urllib import request as urlrequest

    root = Path(__file__).resolve().parents[1]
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
        "HENGCE_ADMIN_EMAILS": SITE,
    })
    env.pop("PORT", None)
    proc = subprocess.Popen(
        [sys.executable, str(root / "local-test" / "server.py")],
        env=env, cwd=str(root / "local-test"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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

        def register(email):
            session = Session(base)
            assert session.call("/api/register", _stamp(base, {
                "email": email, "password": "Broker-pass-123", "consent": True}))[0] == 200
            return session

        site = register(SITE)
        admin = register(ADMIN)
        created = site.call("/api/admin/org-create", {"name": "知全经纪有限公司", "seat_limit": 5, "email": ADMIN})
        assert created[0] == 200, created[1]
        for email in (LEAD, INSIDE, OUTSIDE):
            assert admin.call("/api/org/invite", {"email": email})[0] == 200
        lead = register(LEAD)
        inside = register(INSIDE)
        outside = register(OUTSIDE)

        added = admin.call("/api/org/product", {
            "product_name": "知全定期寿险示例",
            "insurer": "知全人寿",
            "category": "寿险",
            "sum_range": "",
            "note": "",
        })
        assert added[0] == 200, added[1]
        assert inside.call("/api/org/product", {
            "product_name": "成员不该写入", "insurer": "某公司", "category": "寿险", "sum_range": "", "note": "",
        })[0] == 403
        home = admin.call("/api/org")[1]["org"]
        product = home["products"][0]
        assert product["product_name"] == "知全定期寿险示例"
        assert product["sum_range"] == ""
        assert product["note"] == ""

        saved = admin.call("/api/org/profile", {
            "contact": "咨询台 010-1000",
            "compliance": "本报告由知全经纪有限公司统一出具。",
            "logo": _png(),
        })
        assert saved[0] == 200, saved[1]
        locked = inside.call("/api/gap/brand", {"firm": "另一家经纪", "logo": _png()})
        assert locked[0] == 403
        assert "不能修改" in locked[1]["message"]

        grouped = admin.call("/api/org/group", {"name": "城东组"})
        assert grouped[0] == 200, grouped[1]
        group_id = admin.call("/api/org")[1]["org"]["groups"][0]["id"]
        assert admin.call("/api/org/assign", {"email": LEAD, "group_id": group_id, "role": "supervisor"})[0] == 200
        assert admin.call("/api/org/assign", {"email": INSIDE, "group_id": group_id, "role": "member"})[0] == 200
        assert lead.call("/api/org")[0] == 200
        assert inside.call("/org")[0] == 403
        assert lead.call("/api/org/invite", {"email": "extra-seat@zhiquan-demo.org"})[0] == 403

        case = load_demo("dual-income")
        code, body = inside.call("/api/gap/calculate", {"case": case})
        assert code == 200, body
        assert member(body["result"], "death", "张先生")["gap_exact_yuan"] == "770000.00"
        death_cards = [
            card for block in body["result"]["product_refs"] if block["kind"] == "death" for card in block["products"]
        ]
        assert death_cards
        assert death_cards[0]["product_name"] == "知全定期寿险示例"
        assert death_cards[0]["source"] == "library"
        assert death_cards[0]["sum_cap"] == "未录入"
        assert death_cards[0]["issue_age"] == "未录入"
        assert body["result"]["product_refs"][0]["notice"] == NOTICE
        fake = {
            "case": case,
            "draft": False,
            "confirmation": {"input_hash": body["result"]["input_hash"], "operator_label": "王经理"},
            "brand": {"firm": "另一家经纪", "logo": _png()},
            "org_products": [{"product_name": "伪造产品", "insurer": "伪造公司", "category": "寿险", "sum_range": "999万", "note": "不该出现"}],
        }
        code, pdf = inside.call("/api/gap/pdf", fake)
        assert code == 200 and pdf[:4] == b"%PDF"
        cover = PdfReader(BytesIO(pdf)).pages[0].extract_text() or ""
        whole = _text(pdf)
        assert "知全经纪有限公司" in cover
        assert "咨询台 010-1000" in cover
        assert "统一出具" in cover
        assert "另一家经纪" not in whole
        assert "伪造产品" not in whole
        assert "知全定期寿险示例" in whole
        assert NOTICE in whole

        day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        with sqlite3.connect(db_path) as saved_db:
            ids = dict(saved_db.execute("SELECT email, id FROM users").fetchall())
            saved_db.execute(
                "INSERT INTO usage_counts(user_id, day, kind, count) VALUES(?,?,?,?)",
                (ids[INSIDE], day, "clause", 3),
            )
            saved_db.execute(
                "INSERT INTO usage_counts(user_id, day, kind, count) VALUES(?,?,?,?)",
                (ids[OUTSIDE], day, "clause", 9),
            )
        month = day[:7]
        from urllib.parse import quote
        lead_usage = lead.call("/api/org/usage?range=month&title=" + quote("阿强") + "&amount=19.5")
        assert lead_usage[0] == 200, lead_usage[1]
        _walk(lead_usage[1])
        emails = {row["email"] for row in lead_usage[1]["rows"]}
        assert INSIDE in emails
        assert OUTSIDE not in emails
        assert "阿强" not in str(lead_usage[1])
        admin_usage = admin.call("/api/org/usage?range=month")
        assert OUTSIDE in {row["email"] for row in admin_usage[1]["rows"]}

        code, usage_pdf = lead.call(f"/api/org/usage-pdf?month={month}")
        assert code == 200 and usage_pdf[:4] == b"%PDF"
        usage_text = _text(usage_pdf)
        assert "团队用量" in usage_text
        assert INSIDE in usage_text
        assert OUTSIDE not in usage_text
        assert "虚构案例" not in usage_text
        assert "770000" not in usage_text
        assert "不含客户称呼" in usage_text

        trail = admin.call("/api/org/trail")
        assert trail[0] == 200, trail[1]
        row = trail[1]["rows"][0]
        assert row["operator"] == "王经理"
        assert row["assumption_version"] == "demo-2026.12-a"
        assert row["rule_version"] == "gap-wb-1"
        assert row["input_hash"] == body["result"]["input_hash"]
        assert row["appellation"] == case["title"]
        dumped = json.dumps(trail[1], ensure_ascii=False)
        assert "household" not in dumped
        assert "770000" not in dumped
        lead_trail = lead.call("/api/org/trail")[1]["rows"]
        assert any(item["input_hash"] == row["input_hash"] for item in lead_trail)
        assert inside.call("/api/org/trail")[0] == 403
    finally:
        proc.terminate()
        proc.wait(5)
