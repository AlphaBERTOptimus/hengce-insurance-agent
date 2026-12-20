"""频率限制、未配发信时的找回文案、配发信后的邮箱验证、申请专业版回跳。"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import mailer as mailmod  # noqa: E402
from tests.captcha_helper import stamp  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(tmp, extra=None):
    port = free_port()
    env = dict(os.environ, HENGCE_DB=str(tmp / "u.db"), HENGCE_PORT=str(port), HENGCE_LLM="off",
               HENGCE_SECRET="auth-round-secret")
    for key in ("PORT", "DATABASE_URL", "ZHIPU_API_KEY", "OPENAI_API_KEY", "RESEND_API_KEY",
                "HENGCE_MAIL_FROM", "HENGCE_MAIL_API_URL", "SMTP_HOST", "SMTP_FROM", "SMTP_USER", "SMTP_PASSWORD"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    err = open(tmp / "err.log", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=str(ROOT),
                            stdout=subprocess.DEVNULL, stderr=err)
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        try:
            urllib.request.urlopen(base + "/api/me", timeout=1)
            break
        except Exception:
            time.sleep(0.05)
    else:
        proc.kill()
        raise RuntimeError((tmp / "err.log").read_text(encoding="utf-8")[-2000:])
    err.close()
    return proc, base


def call(base, path, body=None, cookie=""):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
            code = r.status
            headers = r.headers
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        code = e.code
        headers = e.headers
    try:
        return code, json.loads(raw), headers
    except json.JSONDecodeError:
        return code, raw, headers


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


class Limits(unittest.TestCase):
    def test_captcha_and_forgot_windows(self):
        tmp = Path(tempfile.mkdtemp(prefix="hengce-limit-"))
        proc, base = start(tmp, {"HENGCE_CAPTCHA_PER_10MIN": "2", "HENGCE_FORGOT_PER_15MIN": "2"})
        try:
            self.assertEqual(call(base, "/api/captcha")[0], 200)
            self.assertEqual(call(base, "/api/captcha")[0], 200)
            code, body, _ = call(base, "/api/captcha")
            self.assertEqual(code, 429, body)
            self.assertIn("10 分钟", body["message"])
        finally:
            proc.terminate()
            proc.wait(5)
        proc, base = start(tmp, {"HENGCE_FORGOT_PER_15MIN": "2"})
        try:
            one = stamp(base, {"email": "a@test.local"})
            two = stamp(base, {"email": "a@test.local"})
            self.assertEqual(call(base, "/api/forgot", one)[0], 200)
            self.assertEqual(call(base, "/api/forgot", two)[0], 200)
            code, body, _ = call(base, "/api/forgot", stamp(base, {"email": "a@test.local"}))
            self.assertEqual(code, 429, body)
            self.assertIn("15 分钟", body["message"])
        finally:
            proc.terminate()
            proc.wait(5)

    def test_apply_login_round_trip(self):
        tmp = Path(tempfile.mkdtemp(prefix="hengce-apply-"))
        proc, base = start(tmp)
        try:
            opener = urllib.request.build_opener(NoRedirect)
            try:
                opener.open(base + "/apply", timeout=10)
                self.fail("anonymous /apply should redirect")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 302)
                loc = e.headers.get("Location") or ""
                self.assertIn("/login?next=", loc)
                self.assertIn("order", loc)
            page = urllib.request.urlopen(base + "/login?next=/order", timeout=10).read().decode()
            self.assertIn("登录后继续下单", page)
            self.assertIn(f'href="{base}/login"', page)
            self.assertNotIn(f'href="{base}/apply"', page)
            code, reg, hdr = call(base, "/api/register", stamp(base, {
                "email": "apply@test.local", "password": "Apply-pass-123", "consent": True}))
            self.assertEqual(code, 200, reg)
            self.assertNotIn("verification_required", reg)
            cookie = "\n".join(hdr.get_all("Set-Cookie") or [])
            self.assertIn("hc_sess=", cookie)
            sess = cookie.split("hc_sess=", 1)[1].split(";", 1)[0]
            opener = urllib.request.build_opener(NoRedirect)
            try:
                opener.open(urllib.request.Request(base + "/apply", headers={"Cookie": "hc_sess=" + sess}), timeout=10)
                self.fail("logged-in /apply should redirect to the order page")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 302)
                self.assertIn("/order", e.headers.get("Location") or "")
            code, html, _ = call(base, "/order", cookie="hc_sess=" + sess)
            self.assertEqual(code, 200, html if isinstance(html, str) else html)
            text = html if isinstance(html, str) else json.dumps(html)
            self.assertIn("订单", text)
            code, done, _ = call(base, "/api/pro-apply", {"period": "month", "note": "演示"}, cookie="hc_sess=" + sess)
            self.assertEqual(code, 200, done)
            self.assertTrue(done["ok"])
            self.assertIn("不会扣款", done["message"])
        finally:
            proc.terminate()
            proc.wait(5)


class Sink(BaseHTTPRequestHandler):
    box = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode()
        type(self).box.append(json.loads(raw))
        body = b'{"id":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


class VerifyMail(unittest.TestCase):
    def test_verification_required_only_when_mail_is_configured(self):
        saved = {k: os.environ.get(k) for k in ("RESEND_API_KEY", "HENGCE_MAIL_FROM", "SMTP_HOST", "SMTP_FROM")}
        try:
            os.environ.pop("RESEND_API_KEY", None)
            os.environ.pop("HENGCE_MAIL_FROM", None)
            os.environ["SMTP_HOST"] = "127.0.0.1"
            os.environ["SMTP_FROM"] = "衡策 <noreply@example.com>"
            self.assertIsInstance(mailmod.configured_mailer(), mailmod.SmtpMailer)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        box = []
        Sink.box = box
        sink_port = free_port()
        httpd = ThreadingHTTPServer(("127.0.0.1", sink_port), Sink)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        tmp = Path(tempfile.mkdtemp(prefix="hengce-verify-"))
        proc, base = start(tmp, {
            "RESEND_API_KEY": "re_test_not_a_real_key",
            "HENGCE_MAIL_FROM": "衡策 <noreply@example.com>",
            "HENGCE_MAIL_API_URL": f"http://127.0.0.1:{sink_port}/emails",
            "HENGCE_PUBLIC_URL": "https://hengce-assistant.onrender.com",
        })
        try:
            code, reg, hdr = call(base, "/api/register", stamp(base, {
                "email": "verify@test.local", "password": "Verify-pass-123", "consent": True}))
            self.assertEqual(code, 200, reg)
            self.assertTrue(reg.get("verification_required"))
            self.assertNotIn("hc_sess=", "\n".join(hdr.get_all("Set-Cookie") or []))
            self.assertTrue(box)
            text = box[-1]["text"]
            self.assertIn("/verify?token=", text)
            token = text.split("token=", 1)[1].split()[0]
            code, bad, _ = call(base, "/api/login", stamp(base, {"email": "verify@test.local", "password": "Verify-pass-123"}))
            self.assertEqual(code, 403, bad)
            self.assertIn("验证链接", bad["message"])
            page = urllib.request.urlopen(base + "/verify?token=" + token, timeout=10)
            self.assertEqual(page.status, 200)
            self.assertIn("邮箱已验证", page.read().decode())
            code, ok, hdr = call(base, "/api/login", stamp(base, {"email": "verify@test.local", "password": "Verify-pass-123"}))
            self.assertEqual(code, 200, ok)
            self.assertIn("hc_sess=", "\n".join(hdr.get_all("Set-Cookie") or []))
        finally:
            proc.terminate()
            proc.wait(5)
            httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
