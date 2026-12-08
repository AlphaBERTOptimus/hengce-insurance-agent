"""签名会话和校验题在进程重启后仍然有效；sqlite 路径可以以后换磁盘或 DATABASE_URL。"""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core import captcha as capmod  # noqa: E402
from hengce_core import store  # noqa: E402
from hengce_core.captcha import recognize  # noqa: E402
from hengce_core.gap import calculate  # noqa: E402
from tests.captcha_helper import stamp  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(tmp: Path, port: int):
    env = dict(os.environ, HENGCE_DB=str(tmp / "u.db"), HENGCE_PORT=str(port), HENGCE_LLM="off",
               HENGCE_SECRET="restart-test-secret")
    for key in ("PORT", "DATABASE_URL", "ZHIPU_API_KEY", "OPENAI_API_KEY", "RESEND_API_KEY",
                "HENGCE_MAIL_FROM", "HENGCE_MAIL_API_URL"):
        env.pop(key, None)
    err = open(tmp / f"err-{port}.log", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=str(ROOT),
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
        raise RuntimeError((tmp / f"err-{port}.log").read_text(encoding="utf-8")[-2000:])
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
            raw = r.read()
            code = r.status
            headers = dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        code = e.code
        headers = dict(e.headers)
    text = raw.decode("utf-8", "replace")
    try:
        return code, json.loads(text), headers
    except json.JSONDecodeError:
        return code, text, headers


class Rules(unittest.TestCase):
    def test_sample_dialogue_matches_gap_formula(self):
        slots = {
            "annual_income": 30, "annual_expense": 20, "retire_age": 60,
            "life_cov": 80, "annuity_paid": 0, "ci_cov": 40, "med_cov": 200, "acc_cov": 0,
        }
        items = calculate(slots, age=38)["items"]
        self.assertEqual(items["life"]["gap"], 360)
        self.assertEqual(items["annuity"]["gap"], 350)
        self.assertEqual(items["ci"]["gap"], 80)
        self.assertEqual(items["medical"]["gap"], 0)
        self.assertEqual(items["accident"]["gap"], 300)
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        for gap in ("缺 360万", "缺 350万", "缺 80万", "缺 300万", "已覆盖"):
            self.assertIn(gap, html)
        self.assertIn(">年金<", html)
        self.assertIn("20×0.7×(85−60)", html)

    def test_sqlite_path_and_secret_hooks(self):
        saved = {key: os.environ.get(key) for key in ("HENGCE_DB", "DATABASE_URL", "HENGCE_SECRET")}
        try:
            os.environ["HENGCE_DB"] = "/tmp/hengce-explicit.db"
            os.environ["DATABASE_URL"] = "postgres://example/db"
            self.assertEqual(store.resolve_sqlite_path("/tmp/default.db"), "/tmp/hengce-explicit.db")
            os.environ.pop("HENGCE_DB")
            os.environ["DATABASE_URL"] = "sqlite:////tmp/hengce-from-url.db"
            self.assertEqual(store.resolve_sqlite_path("/tmp/default.db"), "/tmp/hengce-from-url.db")
            os.environ["DATABASE_URL"] = "postgres://example/db"
            self.assertEqual(store.resolve_sqlite_path("/tmp/default.db", "/tmp/from-ini.db"), "/tmp/from-ini.db")
            os.environ["HENGCE_SECRET"] = "unit-secret"
            self.assertEqual(store.resolve_secret("/tmp/does-not-need-to-exist/hengce.db"), "unit-secret")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_captcha_token_survives_a_memory_wipe(self):
        capmod.configure("unit-captcha-secret")
        cid, url = capmod.issue()
        self.assertTrue(url.endswith(".png"))
        png = capmod.png_of(cid)
        answer = recognize(png)
        self.assertNotIn(answer.lower(), cid.lower())
        capmod._images.clear()
        self.assertIsNone(capmod.png_of(cid))
        self.assertTrue(capmod.verify(cid, answer))
        self.assertFalse(capmod.verify(cid, answer))


class Restart(unittest.TestCase):
    def test_session_and_captcha_survive_process_restart(self):
        tmp = Path(tempfile.mkdtemp(prefix="hengce-restart-"))
        port1 = free_port()
        proc, base = start(tmp, port1)
        try:
            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
            payload = stamp(base, {"email": "restart@test.local", "password": "Restart-123", "consent": True})
            req = urllib.request.Request(base + "/api/register", data=json.dumps(payload).encode(),
                                          headers={"Content-Type": "application/json"})
            with opener.open(req, timeout=30) as r:
                self.assertEqual(r.status, 200)
            sess = next(c.value for c in jar if c.name == "hc_sess")
            self.assertIn(".", sess)
            with urllib.request.urlopen(base + "/api/captcha", timeout=10) as r:
                meta = json.loads(r.read().decode())
            with urllib.request.urlopen(base + meta["image"], timeout=10) as r:
                image = r.read()
            answer = recognize(image)
            cid = meta["id"]
        finally:
            proc.terminate()
            proc.wait(5)

        port2 = free_port()
        proc2, base2 = start(tmp, port2)
        try:
            code, me, _ = call(base2, "/api/me", cookie="hc_sess=" + sess)
            self.assertEqual(code, 200, me)
            self.assertTrue(me["logged_in"])
            self.assertEqual(me["email"], "restart@test.local")
            code, missing, _ = call(base2, meta["image"])
            self.assertEqual(code, 404, missing)
            book = {"name": "重启", "contact": "13900000000", "topics": ["家庭缺口测算"], "note": "进程换过",
                    "captcha_id": cid, "captcha_answer": answer}
            code, booked, _ = call(base2, "/api/book", book)
            self.assertEqual(code, 200, booked)
            self.assertNotIn("人机校验", json.dumps(booked, ensure_ascii=False))
            code, again, _ = call(base2, "/api/book", book)
            self.assertEqual(code, 400, again)
            self.assertIn("人机校验", again["message"])
            code, tampered, _ = call(base2, "/api/me", cookie="hc_sess=" + sess[:-1] + ("0" if sess[-1] != "0" else "1"))
            self.assertFalse(tampered["logged_in"])
            code, out, _ = call(base2, "/api/logout", {}, cookie="hc_sess=" + sess)
            self.assertEqual(code, 200, out)
            code, after, _ = call(base2, "/api/me", cookie="hc_sess=" + sess)
            self.assertFalse(after["logged_in"])
        finally:
            proc2.terminate()
            proc2.wait(5)


if __name__ == "__main__":
    unittest.main()
