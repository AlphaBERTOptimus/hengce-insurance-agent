"""P1 / P2：频率限制、扣次、字数、测算入参、密码提示、响应头、隐私同意、错误页、枚举、SEO、方法。"""
import http.cookiejar
import json
import os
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
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Client:
    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, body=None, method=None, raw=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.op.open(req, timeout=120) as r:
                return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), dict(e.headers)


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-p1-"))
        cls.port = free_port()
        env = dict(os.environ, HENGCE_DB=str(cls.tmp / "u.db"), HENGCE_PORT=str(cls.port), HENGCE_LLM="off")
        env.pop("PORT", None)
        env.pop("ZHIPU_API_KEY", None)
        env.pop("OPENAI_API_KEY", None)
        env.pop("RESEND_API_KEY", None)
        env.pop("HENGCE_MAIL_FROM", None)
        env.pop("HENGCE_MAIL_API_URL", None)
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=ROOT,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(1200):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1)
                break
            except Exception:
                time.sleep(0.05)
        cls.user = Client(cls.base)
        code, raw, _ = cls.user.call("/api/register", stamp(cls.base, {"email": "qa@test.local", "password": "Test-qa-1234", "consent": True}))
        assert code == 200, raw

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_captcha_required(self):
        anon = Client(self.base)
        code, raw, _ = anon.call("/api/login", {"email": "qa@test.local", "password": "Test-qa-1234"})
        self.assertEqual(code, 400, raw)
        self.assertIn("人机校验", raw)
        code, raw, _ = anon.call("/api/register", {"email": "nocap@test.local", "password": "Test-qa-1234", "consent": True})
        self.assertEqual(code, 400, raw)
        self.assertIn("人机校验", raw)

    def test_login_lockout(self):
        anon = Client(self.base)
        for _ in range(5):
            code, raw, _ = anon.call("/api/login", stamp(self.base, {"email": "qa@test.local", "password": "wrong-pass-1"}))
            self.assertEqual(code, 401, raw)
        code, raw, _ = anon.call("/api/login", stamp(self.base, {"email": "qa@test.local", "password": "wrong-pass-1"}))
        self.assertEqual(code, 429, raw)
        self.assertIn("15 分钟", raw)

    def test_email_and_consent_and_duplicate(self):
        anon = Client(self.base)
        code, raw, _ = anon.call("/api/register", stamp(self.base, {"email": "a@b.com", "password": "Test-qa-1234", "consent": True}))
        self.assertEqual(code, 400, raw)
        code, raw, _ = anon.call("/api/register", stamp(self.base, {"email": "a@mailinator.com", "password": "Test-qa-1234", "consent": True}))
        self.assertEqual(code, 400)
        self.assertIn("一次性", raw)
        code, raw, _ = anon.call("/api/register", stamp(self.base, {"email": "new.user@example.co.uk", "password": "Test-qa-1234"}))
        self.assertEqual(code, 400)
        self.assertIn("同意", raw)
        code, raw, _ = anon.call("/api/register", stamp(self.base, {"email": "qa@test.local", "password": "Other-pass-123", "consent": True}))
        self.assertEqual(code, 200, raw)
        self.assertNotIn("已注册", raw)
        self.assertIn("找回密码", raw)

    def test_signup_cap(self):
        anon = Client(self.base)
        saw_limit = False
        for i in range(8):
            code, raw, _ = anon.call("/api/register", stamp(self.base, {"email": f"u{i}@test.local", "password": "Test-qa-1234", "consent": True}))
            if code == 429:
                self.assertIn("注册次数", raw)
                saw_limit = True
                break
            self.assertEqual(code, 200, raw)
        self.assertTrue(saw_limit)

    def test_chat_quota_and_length(self):
        import sqlite3
        from datetime import datetime, timedelta, timezone
        until = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=30)).isoformat(timespec="seconds")
        conn = sqlite3.connect(self.tmp / "u.db")
        conn.execute("UPDATE users SET plan='pro', plan_until=? WHERE email='qa@test.local'", (until,))
        conn.commit()
        conn.close()
        _, before, _ = self.user.call("/api/me")
        used = json.loads(before)["used_today"]
        code, raw, _ = self.user.call("/api/chat", {"question": "你好"})
        self.assertEqual(code, 200, raw)
        body = json.loads(raw)
        self.assertFalse(body["counted"])
        self.assertEqual(body["used_today"], used)
        _, raw, _ = self.user.call("/api/chat", {"question": "帮我写一首诗"})
        poem = json.loads(raw)
        if poem.get("passages"):
            self.assertTrue(poem["counted"])
        else:
            self.assertFalse(poem["counted"])
        code, raw, _ = self.user.call("/api/chat", {"question": "中英人寿爱守护C款重大疾病保险的等待期是多久？"})
        body = json.loads(raw)
        self.assertEqual(code, 200, raw)
        self.assertTrue(body["counted"], raw)
        self.assertTrue(body["passages"], raw)
        self.assertGreater(body["used_today"], used)
        _, me, _ = self.user.call("/api/me")
        used_after_hit = json.loads(me)["used_today"]
        code, raw, _ = self.user.call("/api/chat", {"question": "险种"})
        body = json.loads(raw)
        self.assertEqual(code, 200, raw)
        if body["passages"]:
            self.assertTrue(body["counted"])
        else:
            self.assertFalse(body["counted"])
            self.assertIn("不计入", body["answer"])
            self.assertEqual(body["used_today"], used_after_hit)
        code, raw, _ = self.user.call("/api/chat", {"question": "问" * 1900})
        self.assertEqual(code, 400, raw)
        self.assertIn("500", raw)
        self.assertNotIn("请输入问题", raw)

    def test_gap_bad_json_and_long_password(self):
        _, before, _ = self.user.call("/api/me")
        used = json.loads(before)["used_today"]
        code, raw, _ = self.user.call("/api/advisor-gap", raw=b"[]")
        self.assertEqual(code, 400, raw)
        code, raw, _ = self.user.call("/api/advisor-gap", raw=b'"x"')
        self.assertEqual(code, 400, raw)
        code, raw, _ = self.user.call("/api/advisor-gap", {"age": 10, "slots": {}})
        self.assertEqual(code, 400, raw)
        self.assertFalse(json.loads(raw)["counted"])
        _, after, _ = self.user.call("/api/me")
        self.assertEqual(json.loads(after)["used_today"], used)
        code, raw, _ = Client(self.base).call("/api/register", stamp(self.base, {"email": "longpw@test.local", "password": "a" * 129, "consent": True}))
        self.assertEqual(code, 400, raw)
        self.assertIn("128", raw)
        self.assertNotEqual(json.loads(raw)["message"], "密码至少 8 位。")

    def test_headers_methods_and_pages(self):
        anon = Client(self.base)
        code, raw, hdr = anon.call("/")
        self.assertEqual(code, 200)
        blob = "\n".join(f"{k}: {v}" for k, v in hdr.items())
        self.assertIn("Content-Security-Policy", blob)
        self.assertIn("Strict-Transport-Security", blob)
        self.assertIn("Referrer-Policy", blob)
        self.assertNotIn("Python/", blob)
        self.assertNotIn("HengceLocal", blob)
        self.assertIn("知全 · 保险经纪人助理", raw)
        self.assertNotIn("Yvonne", raw)
        self.assertNotIn("Flora", raw)
        code, raw, hdr = anon.call("/api/chat")
        self.assertEqual(code, 405, raw)
        self.assertIn("POST", hdr.get("Allow", "") + hdr.get("allow", ""))
        self.assertEqual(anon.call("/api/login", method="PUT")[0], 405)
        self.assertEqual(anon.call("/api/login", method="DELETE")[0], 405)
        self.assertEqual(anon.call("/api/login", method="OPTIONS")[0], 405)
        code, raw, _ = anon.call("/no-such-page")
        self.assertEqual(code, 404)
        self.assertIn("首页", raw)
        self.assertIn("登录", raw)
        self.assertIn("返回首页", raw)
        for path in ("/privacy", "/terms", "/robots.txt", "/sitemap.xml", "/favicon.svg", "/favicon.ico", "/apple-touch-icon.png", "/og.png"):
            status, text, hdr = anon.call(path)
            self.assertEqual(status, 200, path)
        self.assertIn("summary_large_image", anon.call("/")[1])
        self.assertIn('rel="canonical"', anon.call("/")[1])
        self.assertIn("/og.png", anon.call("/privacy")[1])
        sitemap = anon.call("/sitemap.xml")[1]
        self.assertNotIn("/apply", sitemap)
        self.assertNotIn("/app<", sitemap)
        self.assertNotIn("/admin", sitemap)
        self.assertIn("/institutions", sitemap)
        inst_code, inst_html, _ = anon.call("/institutions")
        self.assertEqual(inst_code, 200, inst_html[:240] if isinstance(inst_html, str) else inst_html)
        self.assertIn("¥399/人/月", inst_html)
        self.assertNotIn("页面不存在", inst_html)
        self.assertNotIn("/register", sitemap)
        self.assertNotIn("/login", sitemap)
        self.assertNotIn("/forgot", sitemap)
        self.assertNotIn("/gap/questions", sitemap)
        home = anon.call("/")[1]
        self.assertIn('href="/institutions"', home)
        self.assertIn("查看机构试点", home)
        library = anon.call("/library")[1]
        self.assertIn('href="/app">打开智能助理', library)
        self.assertNotIn('href="#">', home)
        self.assertIn("不承诺收益", home)
        self.assertNotIn(">年金<", home)
        self.assertNotIn("缺 350万", home)
        self.assertNotIn("医疗 200−200", home)
        self.assertIn("家庭缺口演示", home)
        self.assertIn("¥39", library)
        self.assertIn("/library", sitemap)
        self.assertNotIn("本版不标价", home)
        self.assertIn("试运行期间", library)
        self.assertIn("试运行期间", anon.call("/login")[1])
        apply_code, apply_html, _ = self.user.call("/apply")
        self.assertEqual(apply_code, 200, apply_html)
        self.assertIn("试运行期间", apply_html)
        self.assertIn("不构成投保", anon.call("/privacy")[1])
        self.assertIn("hc_vid", anon.call("/privacy")[1])
        self.assertNotIn("一切责任概不负责", anon.call("/privacy")[1])
        terms = anon.call("/terms")[1]
        self.assertIn("不表示已经获得监管许可", terms)
        self.assertIn("不构成投保、退保或理财建议", terms)
        app = (ROOT / "web" / "app.html").read_text(encoding="utf-8")
        self.assertIn("已等待", app)
        self.assertIn('maxlength="500"', app)


if __name__ == "__main__":
    unittest.main()
