"""预约校验、限流、去重，以及找回密码发信。"""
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hengce_core import mailer as mailmod
from tests.captcha_helper import stamp

ROOT = Path(__file__).resolve().parent.parent
BANNED = tuple(part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip()) + ("黄湘影", "Flora")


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

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.op.open(req, timeout=30) as r:
                raw = r.read().decode()
                code = r.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            code = e.code
        try:
            return code, json.loads(raw)
        except json.JSONDecodeError:
            return code, raw


def start_site(tmp, extra=None):
    port = free_port()
    env = dict(os.environ, HENGCE_DB=str(tmp / "u.db"), HENGCE_PORT=str(port), HENGCE_LLM="off",
               HENGCE_ADMIN_EMAILS="admin@test.local")
    for key in ("PORT", "ZHIPU_API_KEY", "OPENAI_API_KEY", "RESEND_API_KEY", "HENGCE_MAIL_FROM", "HENGCE_MAIL_API_URL"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    err = open(tmp / "server.err", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=err)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/me", timeout=1)
            break
        except Exception:
            time.sleep(0.05)
    else:
        proc.kill()
        err.close()
        raise RuntimeError((tmp / "server.err").read_text(encoding="utf-8"))
    err.close()
    return proc, base


class Sink(BaseHTTPRequestHandler):
    status = 200
    box = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode()
        type(self).box.append({"auth": self.headers.get("Authorization"), "body": json.loads(raw)})
        payload = b'{"id":"email_test"}'
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        return


class BookRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-book-"))
        cls.proc, cls.base = start_site(cls.tmp)
        cls.admin = Client(cls.base)
        assert cls.admin.call("/api/register", stamp(cls.base, {"email": "admin@test.local", "password": "Test-admin-123", "consent": True}))[0] == 200

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_captcha_dedup_and_hourly_limit(self):
        anon = Client(self.base)
        code, d = anon.call("/api/book", {"name": "甲", "contact": "13600000000", "topics": ["家庭缺口测算"], "note": "有房贷"})
        self.assertEqual(code, 400)
        self.assertIn("人机校验", d["message"])
        first = stamp(self.base, {"name": "甲", "contact": "136-0000-0000", "topics": ["家庭缺口测算", "核保咨询"], "note": "有房贷"})
        code, d = anon.call("/api/book", first)
        self.assertEqual(code, 200, d)
        self.assertNotIn("duplicate", d)
        again = stamp(self.base, {"name": "甲 ", "contact": "（136）00000000", "topics": ["核保咨询", "家庭缺口测算"], "note": "有 房贷"})
        code, d = anon.call("/api/book", again)
        self.assertEqual(code, 200, d)
        self.assertTrue(d.get("duplicate"))
        self.assertIn("已经收到", d["message"])
        code, other = anon.call("/api/book", stamp(self.base, {"name": "甲", "contact": "13600000000", "topics": ["家庭缺口测算", "核保咨询"], "note": "没有房贷"}))
        self.assertEqual(code, 200, other)
        self.assertNotIn("duplicate", other)
        for i in range(7):
            code, row = anon.call("/api/book", stamp(self.base, {"name": f"人{i}", "contact": f"1370000000{i}", "topics": ["旧保单体检"], "note": str(i)}))
            self.assertEqual(code, 200, row)
        code, blocked = anon.call("/api/book", stamp(self.base, {"name": "超", "contact": "13500000000", "topics": ["旧保单体检"], "note": "超"}))
        self.assertEqual(code, 429, blocked)
        self.assertIn("一小时", blocked["message"])
        _, inbox = self.admin.call("/api/admin/inbox")
        same = [b for b in inbox["bookings"] if b["contact"].replace("-", "").replace("（", "").replace("）", "") in ("13600000000", "13600000000")]
        self.assertEqual(len(same), 2)
        self.assertEqual(sum(1 for b in same if "没有房贷" in b["note"]), 1)


class MailOff(unittest.TestCase):
    def test_missing_key_does_not_pretend(self):
        saved = {k: os.environ.get(k) for k in ("RESEND_API_KEY", "HENGCE_MAIL_FROM", "HENGCE_PUBLIC_URL")}
        try:
            os.environ.pop("RESEND_API_KEY", None)
            os.environ["HENGCE_MAIL_FROM"] = "衡策 <noreply@example.com>"
            os.environ.pop("HENGCE_PUBLIC_URL", None)
            self.assertIsNone(mailmod.configured_mailer())
            self.assertEqual(mailmod.public_base(), "https://hengce-assistant.onrender.com")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class MailHarness:
    sink_status = 200

    @classmethod
    def setUpClass(cls):
        Sink.box = []
        Sink.status = cls.sink_status
        cls.sink_port = free_port()
        cls.sink = ThreadingHTTPServer(("127.0.0.1", cls.sink_port), Sink)
        cls.sink_thread_started = True
        import threading
        cls.thread = threading.Thread(target=cls.sink.serve_forever, daemon=True)
        cls.thread.start()
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-mail-"))
        cls.proc, cls.base = start_site(cls.tmp, {
            "RESEND_API_KEY": "re_test_not_a_real_key",
            "HENGCE_MAIL_FROM": "衡策 <noreply@example.com>",
            "HENGCE_MAIL_API_URL": f"http://127.0.0.1:{cls.sink_port}/emails",
            "HENGCE_PUBLIC_URL": "https://hengce-assistant.onrender.com",
        })
        cls.admin = Client(cls.base)
        cls.user = Client(cls.base)
        assert cls.admin.call("/api/register", stamp(cls.base, {"email": "admin@test.local", "password": "Test-admin-123", "consent": True}))[0] == 200
        assert cls.user.call("/api/register", stamp(cls.base, {"email": "mail@test.local", "password": "Test-user-123", "consent": True}))[0] == 200
        cls.confirm("admin@test.local", "Test-admin-123", cls.admin)
        cls.confirm("mail@test.local", "Test-user-123", cls.user)

    @classmethod
    def confirm(cls, email, password, client):
        text = next(item["body"]["text"] for item in reversed(Sink.box) if email in item["body"]["to"])
        token = text.split("token=", 1)[1].split()[0]
        with urllib.request.urlopen(cls.base + "/verify?token=" + token, timeout=10) as r:
            assert r.status == 200
        code, body = client.call("/api/login", stamp(cls.base, {"email": email, "password": password}))
        assert code == 200, body

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.sink.shutdown()


class MailSent(MailHarness, unittest.TestCase):
    sink_status = 200

    def test_registered_mail_is_sent_without_showing_the_link(self):
        before = len(Sink.box)
        anon = Client(self.base)
        code, known = anon.call("/api/forgot", stamp(self.base, {"email": "mail@test.local"}))
        code2, unknown = anon.call("/api/forgot", stamp(self.base, {"email": "nobody@test.local"}))
        self.assertEqual(code, 200)
        self.assertEqual(code2, 200)
        self.assertEqual(known["message"], unknown["message"])
        self.assertIn("重置链接会发到该邮箱", known["message"])
        self.assertNotIn("没有配置发信", known["message"])
        blob = json.dumps(known, ensure_ascii=False) + json.dumps(unknown, ensure_ascii=False)
        self.assertNotIn("/reset?", blob)
        self.assertNotIn("token", blob)
        self.assertEqual(len(Sink.box) - before, 1)
        sent = Sink.box[-1]
        self.assertEqual(sent["auth"], "Bearer re_test_not_a_real_key")
        self.assertEqual(sent["body"]["from"], "衡策 <noreply@example.com>")
        self.assertEqual(sent["body"]["to"], ["mail@test.local"])
        text = sent["body"]["text"]
        self.assertIn("知全 · 保险经纪人助理", text)
        self.assertNotIn("Yvonne", text)
        self.assertIn("https://hengce-assistant.onrender.com/reset?token=", text)
        self.assertIn("24 小时", text)
        self.assertIn("只能使用一次", text)
        for word in BANNED:
            self.assertNotIn(word, text)
            self.assertNotIn(word, sent["body"]["subject"])
        _, inbox = self.admin.call("/api/admin/inbox")
        rows = [r for r in inbox["resets"] if r["email"] == "mail@test.local"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "issued")
        code, made = self.admin.call("/api/admin/reset-link", {"id": rows[0]["id"]})
        self.assertEqual(code, 404)
        token = text.split("token=", 1)[1].split()[0]
        code, ok = anon.call("/api/reset", {"token": token, "password": "New-pass-123"})
        self.assertEqual(code, 200, ok)
        self.assertEqual(anon.call("/api/reset", {"token": token, "password": "Other-pass-123"})[0], 400)


class MailFailed(MailHarness, unittest.TestCase):
    sink_status = 500

    def test_send_failure_hides_the_link_and_leaves_admin_fallback(self):
        before = len(Sink.box)
        anon = Client(self.base)
        code, known = anon.call("/api/forgot", stamp(self.base, {"email": "mail@test.local"}))
        _, unknown = anon.call("/api/forgot", stamp(self.base, {"email": "nobody@test.local"}))
        self.assertEqual(code, 200)
        self.assertEqual(known["message"], unknown["message"])
        blob = json.dumps(known, ensure_ascii=False)
        self.assertNotIn("/reset?", blob)
        self.assertNotIn("token", blob)
        self.assertEqual(len(Sink.box) - before, 1)
        _, inbox = self.admin.call("/api/admin/inbox")
        rows = [r for r in inbox["resets"] if r["email"] == "mail@test.local"]
        self.assertEqual(rows[0]["status"], "pending")
        code, made = self.admin.call("/api/admin/reset-link", {"id": rows[0]["id"]})
        self.assertEqual(code, 200, made)
        self.assertTrue(made["reset_path"].startswith("/reset?token="))
        self.assertNotIn(made["reset_path"], blob)


if __name__ == "__main__":
    unittest.main()
