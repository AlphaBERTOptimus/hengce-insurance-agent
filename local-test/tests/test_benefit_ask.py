"""收益演算意图服务端验收：一句话直出 POST /api/report/ask 的 benefit 模式。

规格（2026-12-31）：参数齐给数、无数据直说算不了、缺参数反问、三类各一例；
保证/非保证分开；两款逐款算、不推荐；专业版专用（免费版 403）。
"""
import http.cookiejar
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.captcha_helper import stamp  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Client:
    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     method="POST" if data is not None else "GET")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.op.open(req, timeout=120) as r:
                return r.status, json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, {"raw": raw}


class BenefitAsk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-benefit-"))
        cls.port = free_port()
        env = dict(os.environ, HENGCE_DB=str(cls.tmp / "u.db"), HENGCE_PORT=str(cls.port),
                   HENGCE_LLM="off")
        for key in ("PORT", "ZHIPU_API_KEY", "OPENAI_API_KEY", "RESEND_API_KEY",
                    "HENGCE_MAIL_FROM", "HENGCE_MAIL_API_URL"):
            env.pop(key, None)
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env,
                                    cwd=ROOT, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(1200):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1)
                break
            except Exception:
                time.sleep(0.05)
        cls.pro = Client(cls.base)
        code, body = cls.pro.call("/api/register", stamp(cls.base, {
            "email": "qa@test.local", "password": "Test-qa-1234", "consent": True}))
        assert code == 200, body
        until = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=30)).isoformat(timespec="seconds")
        conn = sqlite3.connect(cls.tmp / "u.db")
        conn.execute("UPDATE users SET plan='pro', plan_until=? WHERE email='qa@test.local'", (until,))
        conn.commit()
        conn.close()
        cls.free = Client(cls.base)
        code, body = cls.free.call("/api/register", stamp(cls.base, {
            "email": "free@test.local", "password": "Test-qa-1234", "consent": True}))
        assert code == 200, body

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def ask(self, client, question):
        code, body = client.call("/api/report/ask", {"question": question})
        self.assertEqual(code, 200, body)
        return body

    def test_params_complete_gives_numbers(self):
        body = self.ask(self.pro, "中意臻享一生（倍享版）终身寿险，40岁男交10年每年58660，第10年现金价值多少")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertTrue(body["ok"], body)
        row10 = [r for r in body["rows"] if r["year"] == 10]
        self.assertEqual(len(row10), 1)
        self.assertGreater(row10[0]["cash_value"], 0)
        self.assertIsNotNone(body["breakeven_year"])
        self.assertIn("disclaimer", body)

    def test_no_data_says_so_plainly(self):
        body = self.ask(self.pro, "百年臻自在（2025版）终身寿险（万能型），40岁男交10年每年58660，第10年现金价值多少")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertFalse(body["ok"], body)
        self.assertEqual(body["message"], "该产品无公开现金价值表，算不了。", body)

    def test_missing_params_asks(self):
        body = self.ask(self.pro, "这款增额寿第10年现金价值多少")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertTrue(body["needs_clarification"], body)
        self.assertIn("年龄", body["clarifying_question"], body)
        self.assertIn("性别", body["clarifying_question"], body)

    def test_compare_frame_computes_each_without_recommendation(self):
        # 两款表里共有的条件格：5 年交、女、22 岁。
        body = self.ask(self.pro, "中英人寿爱守护C款重大疾病保险和中英人寿爱相伴（典藏版）重大疾病保险，22岁女交5年每年1万，哪款第10年现金价值高")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertEqual(body["benefit_kind"], "compare_frame", body)
        self.assertTrue(body["no_recommendation"], body)
        self.assertEqual(len(body["results"]), 2, body)
        self.assertTrue(all(r["ok"] for r in body["results"]), body)

    def test_screen_neutral_no_ranking_no_recommendation(self):
        body = self.ask(self.pro, "收益超3%的产品有哪些")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertTrue(body["no_recommendation"], body)
        self.assertIn("不推荐", body["message"], body)

    def test_free_user_gets_pro_only(self):
        code, body = self.free.call("/api/report/ask", {"question": "这款增额寿第10年现金价值多少"})
        self.assertEqual(code, 403, body)
        self.assertEqual(body["error"], "pro_only", body)
        self.assertIn("收益演算", body["message"], body)

    def test_unit_convert_gives_factor(self):
        body = self.ask(self.pro, "中意臻享一生（倍享版）终身寿险，现金价值表按每1000元保额，我保额50万怎么换算")
        self.assertEqual(body["intent"], "benefit_calc", body)
        self.assertEqual(body["benefit_kind"], "unit_convert", body)
        self.assertIn("500 倍", body.get("unit_note", ""), body)


if __name__ == "__main__":
    unittest.main()
