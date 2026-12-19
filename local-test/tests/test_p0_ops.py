"""开通申请、找回密码、预约落库。不向找回请求者返回重置链接。"""
import http.cookiejar
import json
import os
import sqlite3
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tests.captcha_helper import stamp

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Client:
    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        try:
            with self.op.open(req, timeout=30) as r:
                raw = r.read().decode(); code = r.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode(); code = e.code
        try:
            return code, json.loads(raw)
        except json.JSONDecodeError:
            return code, raw


class Ops(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-p0-"))
        cls.port = free_port()
        env = dict(os.environ, HENGCE_DB=str(cls.tmp / "users.db"), HENGCE_PORT=str(cls.port),
                   HENGCE_LLM="off", HENGCE_ADMIN_EMAILS="admin@test.local")
        env.pop("PORT", None); env.pop("ZHIPU_API_KEY", None); env.pop("OPENAI_API_KEY", None)
        env.pop("RESEND_API_KEY", None); env.pop("HENGCE_MAIL_FROM", None); env.pop("HENGCE_MAIL_API_URL", None)
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=ROOT,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1); break
            except Exception:
                time.sleep(0.05)
        cls.user, cls.admin, cls.anon = Client(cls.base), Client(cls.base), Client(cls.base)
        assert cls.user.call("/api/register", stamp(cls.base, {"email": "user@test.local", "password": "Test-user-123", "consent": True}))[0] == 200
        assert cls.admin.call("/api/register", stamp(cls.base, {"email": "admin@test.local", "password": "Test-admin-123", "consent": True}))[0] == 200

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(5)

    def test_pages_and_prices_stay(self):
        html = urllib.request.urlopen(self.base + "/library", timeout=10).read().decode()
        # 完整四档定价只在 /pricing，条款页只留一句 + 链接，不再整段重复
        self.assertIn("¥39", html)
        self.assertIn('href="/pricing"', html)
        self.assertNotIn("price-card", html)
        pricing = urllib.request.urlopen(self.base + "/pricing", timeout=10).read().decode()
        self.assertIn("¥249", pricing)
        self.assertNotIn("¥69", pricing)
        self.assertIn("¥299", pricing)
        self.assertIn("¥1,999", pricing)
        self.assertNotIn("签约 12 个月", html)
        self.assertNotIn("最受欢迎", html)
        self.assertNotIn("2,299", html)
        self.assertNotIn("初创优惠", html)
        self.assertNotIn("xiangyinghuang393", html)
        self.assertNotIn("mailto:", html)
        self.assertNotIn("gmail.com", html)
        self.assertIn("a.setAttribute('href', q ? ('/app?q=' + encodeURIComponent(q)) : '/app')", html)
        self.assertIn('data-q="中英人寿爱守护C款重大疾病保险的保障计划是什么？"', html)
        login = urllib.request.urlopen(self.base + "/login", timeout=10).read().decode()
        self.assertIn('href="/forgot"', login)
        self.assertIn('id="book-cap"', html)
        home = urllib.request.urlopen(self.base + "/", timeout=10).read().decode()
        self.assertIn("免费开始分析", home)
        self.assertIn("虚构案例可免费体验", home)
        self.assertIn("captcha_answer", html)
        forgot = urllib.request.urlopen(self.base + "/forgot", timeout=10).read().decode()
        self.assertIn("请留言告诉我们你的注册邮箱，管理员会给你发一条重置链接，24 小时内有效。", forgot)
        self.assertIn("预约方式", forgot)
        self.assertNotIn("重置链接会发到", forgot)
        self.assertNotIn("目前不能发信", forgot)
        self.assertNotIn("你们已有的联系方式", forgot)

    def test_booking_is_stored_for_admin_only(self):
        code, d = self.anon.call("/api/book", stamp(self.base, {"name": "王女士", "contact": "13800000000", "topics": ["家庭缺口测算"], "note": "有房贷"}))
        self.assertEqual(code, 200, d)
        self.assertNotIn("gmail", json.dumps(d))
        code, inbox = self.user.call("/api/admin/inbox")
        self.assertEqual(code, 403)
        _, inbox = self.admin.call("/api/admin/inbox")
        self.assertEqual(inbox["bookings"][0]["name"], "王女士")
        self.assertEqual(inbox["bookings"][0]["phone"], "13800000000")
        self.assertIn("13800000000", inbox["bookings"][0]["contact"])

    def test_pro_apply_then_admin_opens_features(self):
        code, d = self.anon.call("/api/pro-apply", {"period": "year"})
        self.assertEqual(code, 401)
        code, d = self.user.call("/api/pro-apply", {"period": "month", "plan": "pro", "note": "先开通一个月"})
        self.assertEqual(code, 200, d)
        self.assertNotIn("token", d)
        _, me = self.user.call("/api/me")
        self.assertEqual(me["plan"], "free")
        self.assertFalse(me["pro_fields"])
        _, inbox = self.admin.call("/api/admin/inbox")
        aid = inbox["applications"][0]["id"]
        code, d = self.admin.call("/api/admin/pro-apply", {"id": aid, "action": "approve"})
        self.assertEqual(code, 200, d)
        self.assertNotIn("付款成功", d["message"])
        _, me = self.user.call("/api/me")
        self.assertEqual(me["plan"], "pro")
        self.assertEqual(me["plan_label"], "专业版")
        self.assertEqual(me["daily_limit"], 100)
        self.assertTrue(me["pro_fields"])
        self.assertTrue(me["pro_tools"])
        code, fields = self.user.call("/api/pro/fields")
        self.assertEqual(code, 200, fields)

    def test_plan_daily_quotas(self):
        from datetime import datetime, timedelta, timezone

        until = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=30)).isoformat(timespec="seconds")
        db_path = self.tmp / "users.db"

        def set_plan(plan):
            conn = sqlite3.connect(db_path)
            conn.execute("UPDATE users SET plan=?, plan_until=? WHERE email='user@test.local'", (plan, until))
            conn.commit()
            conn.close()

        set_plan("free")
        _, trial = self.user.call("/api/me")
        self.assertEqual(trial["daily_limit"], 5)
        self.assertEqual(trial["plan_label"], "免费体验")
        set_plan("basic")
        _, basic = self.user.call("/api/me")
        self.assertEqual(basic["plan"], "basic")
        self.assertEqual(basic["plan_label"], "基础版（已停售）")
        self.assertEqual(basic["daily_limit"], 5)
        self.assertFalse(basic["pro_fields"])
        set_plan("pro")
        _, standard = self.user.call("/api/me")
        self.assertEqual(standard["plan_label"], "专业版")
        self.assertEqual(standard["daily_limit"], 100)
        set_plan("free")

    def test_z_forgot_does_not_return_a_link(self):
        code, d = self.anon.call("/api/forgot", stamp(self.base, {"email": "user@test.local"}))
        self.assertEqual(code, 200)
        blob = json.dumps(d, ensure_ascii=False)
        self.assertNotIn("token", blob)
        self.assertNotIn("/reset?", blob)
        code, unknown = self.anon.call("/api/forgot", stamp(self.base, {"email": "nobody@test.local"}))
        self.assertEqual(unknown["message"], d["message"])
        _, inbox = self.admin.call("/api/admin/inbox")
        self.assertEqual([x["email"] for x in inbox["resets"]], ["user@test.local"])
        rid = inbox["resets"][0]["id"]
        code, made = self.user.call("/api/admin/reset-link", {"id": rid})
        self.assertEqual(code, 403)
        code, made = self.admin.call("/api/admin/reset-link", {"id": rid})
        self.assertEqual(code, 200, made)
        self.assertTrue(made["reset_path"].startswith("/reset?token="))
        token = made["reset_path"].split("token=", 1)[1]
        code, bad = self.anon.call("/api/reset", {"token": "not-a-real-token-value", "password": "New-pass-123"})
        self.assertEqual(code, 400)
        code, ok = self.anon.call("/api/reset", {"token": token, "password": "New-pass-123"})
        self.assertEqual(code, 200, ok)
        self.assertEqual(self.user.call("/api/login", stamp(self.base, {"email": "user@test.local", "password": "Test-user-123"}))[0], 401)
        self.assertEqual(self.anon.call("/api/login", stamp(self.base, {"email": "user@test.local", "password": "New-pass-123"}))[0], 200)
        self.assertEqual(self.anon.call("/api/reset", {"token": token, "password": "Other-pass-123"})[0], 400)


if __name__ == "__main__":
    unittest.main()
