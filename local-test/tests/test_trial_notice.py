"""免费试用到期提醒：剩 2 天、剩 1 天、到期当天各一次；到期后仍可登录，问答返回续用说明。

没配发信时不报错。配了发信时同一档只发一次。
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_pro_market import Client, free_port  # noqa: E402
from tests.captcha_helper import stamp  # noqa: E402

CST = timezone(timedelta(hours=8))


def set_trial(db_path, email, when: datetime):
    c = sqlite3.connect(db_path)
    c.execute("UPDATE users SET trial_ends=? WHERE email=?", (when.isoformat(timespec="seconds"), email))
    c.commit()
    c.close()


class TrialNotice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-trial-"))
        cls.users = cls.tmp / "users.db"
        cls.port = free_port()
        env = dict(os.environ, HENGCE_DB=str(cls.users), HENGCE_PORT=str(cls.port), HENGCE_LLM="off")
        env.pop("ZHIPU_API_KEY", None)
        env.pop("OPENAI_API_KEY", None)
        env.pop("RESEND_API_KEY", None)
        env.pop("HENGCE_MAIL_FROM", None)
        cls.log = open(cls.tmp / "server.log", "w")
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=cls.log, stderr=subprocess.STDOUT, cwd=str(ROOT))
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1)
                break
            except Exception:
                time.sleep(0.1)
        cls.user = Client(cls.base)
        assert cls.user.call("/api/register", stamp(cls.base, {
            "email": "trial@test.local", "password": "Trial-pw-12345", "consent": True}))[0] == 200

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.log.close()

    def me(self):
        code, d = self.user.call("/api/me")
        self.assertEqual(code, 200, d)
        return d

    def test_fresh_trial_has_no_notice(self):
        set_trial(self.users, "trial@test.local", datetime.now(CST) + timedelta(days=7))
        d = self.me()
        self.assertEqual(d["plan"], "free")
        self.assertEqual(d["trial_days_left"], 7)
        self.assertFalse(d["trial_expired"])
        self.assertIsNone(d["trial_notice"])
        self.assertIsNone(d["renewal"])

    def test_two_days_and_one_day_each_once(self):
        set_trial(self.users, "trial@test.local", datetime.now(CST) + timedelta(days=1, hours=12))
        first = self.me()
        self.assertEqual(first["trial_days_left"], 2)
        self.assertEqual(first["trial_notice"]["key"], "d2")
        self.assertIn("1,149.5", first["trial_notice"]["message"])
        self.assertEqual(first["trial_notice"]["cta"], "回复邮件或联系我们开通")
        self.assertEqual(first["trial_notice"]["href"], "/#contact")
        self.assertEqual(self.user.call("/api/trial-notice", {"key": "d2"})[0], 200)
        self.assertIsNone(self.me()["trial_notice"])

        set_trial(self.users, "trial@test.local", datetime.now(CST) + timedelta(hours=12))
        one = self.me()
        self.assertEqual(one["trial_days_left"], 1)
        self.assertEqual(one["trial_notice"]["key"], "d1")
        self.assertIn("还剩 1 天", one["trial_notice"]["message"])
        self.user.call("/api/trial-notice", {"key": "d1"})
        self.assertIsNone(self.me()["trial_notice"])

    def test_expiry_day_then_graceful_block(self):
        set_trial(self.users, "trial@test.local", datetime.now(CST) - timedelta(minutes=1))
        d = self.me()
        self.assertTrue(d["trial_expired"])
        self.assertTrue(d["logged_in"])
        self.assertEqual(d["trial_notice"]["key"], "d0")
        self.assertIn("今天到期", d["trial_notice"]["message"])
        self.assertEqual(d["renewal"]["title"], "免费试用已结束")
        self.assertIn("1,149.5", d["renewal"]["offer"])
        self.assertIn("仍然可以登录", d["renewal"]["message"])
        self.assertEqual(d["renewal"]["href"], "/#contact")
        code, products = self.user.call("/api/products")
        self.assertEqual(code, 200, products)
        self.assertGreaterEqual(len(products["products"]), 30)
        code, chat = self.user.call("/api/chat", {"question": "中意臻享一生（倍享版）终身寿险的等待期是多久？"})
        self.assertEqual((code, chat.get("error")), (403, "trial_expired"))
        self.assertIn("问答和测算已暂停", chat["message"])
        self.assertIn("1,149.5", chat["message"])
        self.assertEqual(chat["contact_path"], "/#contact")
        self.assertNotIn("出错", chat["message"])
        code, gap = self.user.call("/api/advisor-gap", {"name": "陈先生", "age": 38, "slots": {
            "annual_income": 36, "annual_expense": 18, "retire_age": 60}})
        self.assertEqual(gap.get("error"), "trial_expired")
        self.user.call("/api/trial-notice", {"key": "d0"})
        self.assertIsNone(self.me()["trial_notice"])
        self.assertIsNotNone(self.me()["renewal"])

        set_trial(self.users, "trial@test.local", datetime.now(CST) - timedelta(days=2))
        later = self.me()
        self.assertIsNone(later["trial_notice"])
        self.assertEqual(later["renewal"]["title"], "免费试用已结束")
        log = (self.tmp / "server.log").read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("Traceback", log)

    def test_value_example_is_labeled(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        section = html.split('id="value-example"', 1)[1].split("</section>", 1)[0]
        self.assertIn("示例 · 估算", section)
        self.assertIn("系统出结果耗时约 1.6 秒（不含人的操作）", section)
        self.assertIn("每个字段约 15 秒", section)
        self.assertIn("每个操作约 3 秒", section)
        self.assertIn("每分钟 300 字", section)
        self.assertIn("24 分钟", section)
        self.assertIn("10 分钟", section)
        self.assertIn("2,798", section)
        self.assertIn("51 分钟", section)
        self.assertIn("每句结论都点开核对一次", section)
        self.assertNotIn("摘要", section)
        self.assertNotIn("实测", section)
        self.assertNotIn("1.61", section)
        self.assertNotIn("2 小时 45", section)
        self.assertNotIn("客户说", section)
        for bad in ("Yvonne", "Flora", "黄湘影", *(part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip())):
            self.assertNotIn(bad, html)


class Sink(BaseHTTPRequestHandler):
    box = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        Sink.box.append(json.loads(self.rfile.read(n).decode()))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"id":"ok"}')

    def log_message(self, fmt, *args):
        return


class TrialMail(unittest.TestCase):
    def test_configured_mail_sends_once_and_missing_config_is_skipped(self):
        from hengce_core.mailer import configured_mailer
        self.assertIsNone(configured_mailer())
        port = free_port()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), Sink)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        tmp = Path(tempfile.mkdtemp(prefix="hengce-trial-mail-"))
        users = tmp / "users.db"
        sport = free_port()
        env = dict(os.environ, HENGCE_DB=str(users), HENGCE_PORT=str(sport), HENGCE_LLM="off",
                   RESEND_API_KEY="re_test_not_a_real_key", HENGCE_MAIL_FROM="衡策 <noreply@example.com>",
                   HENGCE_MAIL_API_URL=f"http://127.0.0.1:{port}/emails")
        env.pop("ZHIPU_API_KEY", None)
        env.pop("OPENAI_API_KEY", None)
        log = open(tmp / "server.log", "w")
        proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=log, stderr=subprocess.STDOUT, cwd=str(ROOT))
        base = f"http://127.0.0.1:{sport}"
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(base + "/api/me", timeout=1)
                    break
                except Exception:
                    time.sleep(0.1)
            user = Client(base)
            self.assertEqual(user.call("/api/register", stamp(base, {
                "email": "mailtrial@test.local", "password": "Trial-pw-12345", "consent": True}))[0], 200)
            token = Sink.box[-1]["text"].split("token=", 1)[1].split()[0]
            urllib.request.urlopen(base + "/verify?token=" + token, timeout=10).read()
            self.assertEqual(user.call("/api/login", stamp(base, {
                "email": "mailtrial@test.local", "password": "Trial-pw-12345"}))[0], 200)
            set_trial(users, "mailtrial@test.local", datetime.now(CST) + timedelta(days=1, hours=12))
            before = len(Sink.box)
            code, first = user.call("/api/me")
            self.assertEqual(code, 200)
            self.assertEqual(first["trial_notice"]["key"], "d2")
            self.assertEqual(len(Sink.box) - before, 1)
            text = Sink.box[-1]["text"]
            self.assertIn("1,149.5", text)
            self.assertIn("/#contact", text)
            self.assertIn("衡策 · 保险经纪人助理", text)
            self.assertNotIn("Yvonne", text)
            code, second = user.call("/api/me")
            self.assertEqual(second["trial_notice"]["key"], "d2")
            self.assertEqual(len(Sink.box) - before, 1)
            log_text = (tmp / "server.log").read_text(encoding="utf-8", errors="replace")
            self.assertNotIn("Traceback", log_text)
        finally:
            proc.terminate()
            proc.wait(5)
            log.close()
            httpd.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
