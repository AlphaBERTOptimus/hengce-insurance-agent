"""定价与门控改造：免费真钩子、报告包批次、叠加延期、机构到期降级、定价文案。"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_p0_ops import Client, free_port  # noqa: E402
from tests.captcha_helper import stamp  # noqa: E402

CST = timezone(timedelta(hours=8))


class PricingGating(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-pricing-"))
        cls.db = cls.tmp / "users.db"
        cls.port = free_port()
        env = dict(os.environ, HENGCE_DB=str(cls.db), HENGCE_PORT=str(cls.port),
                   HENGCE_LLM="off", HENGCE_ADMIN_EMAILS="admin@test.local")
        for k in ("PORT", "ZHIPU_API_KEY", "OPENAI_API_KEY", "RESEND_API_KEY",
                  "HENGCE_MAIL_FROM", "HENGCE_MAIL_API_URL"):
            env.pop(k, None)
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, cwd=ROOT,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1)
                break
            except Exception:
                time.sleep(0.05)
        cls.user, cls.admin = Client(cls.base), Client(cls.base)
        assert cls.user.call("/api/register", stamp(cls.base, {
            "email": "user@test.local", "password": "User-pw-12345", "consent": True}))[0] == 200
        assert cls.admin.call("/api/register", stamp(cls.base, {
            "email": "admin@test.local", "password": "Admin-pw-12345", "consent": True}))[0] == 200

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        rows = c.execute(q, args).fetchall()
        c.commit()
        c.close()
        return rows

    def test_01_free_hook_and_signup_credit(self):
        _, me = self.user.call("/api/me")
        self.assertEqual((me["plan"], me["plan_label"], me["daily_limit"]), ("free", "免费体验", 5))
        self.assertEqual(me["report_credits"], 1)  # 注册送 1 份
        self.assertFalse(me["trial_expired"])
        self.assertIsNotNone(me["upgrade_hint"])  # 额度 ≤2 升级引导
        _, products = self.user.call("/api/products")
        name = products["products"][0]["name"]
        code, chat = self.user.call("/api/chat", {"question": f"{name}的等待期是多久？"})
        self.assertEqual(code, 200, chat)
        self.assertTrue(chat["counted"])
        # 测算与问答合计 5 次，第 6 次 429 并带升级引导
        for _ in range(4):
            code, gap = self.user.call("/api/advisor-gap", {"name": "陈先生", "age": 38, "slots": {
                "annual_income": 36, "annual_expense": 18, "retire_age": 60}})
            self.assertEqual(code, 200, gap)
        code, gap = self.user.call("/api/advisor-gap", {"name": "陈先生", "age": 38, "slots": {
            "annual_income": 36, "annual_expense": 18, "retire_age": 60}})
        self.assertEqual(code, 429, gap)
        self.assertIn("¥1,999", gap["message"])

    def test_02_report_pack_batch_expiry(self):
        code, d = self.admin.call("/api/admin/report-credit",
                                  {"email": "user@test.local", "credits": 10, "paid_yuan": 299})
        self.assertEqual(code, 200, d)
        self.assertEqual(d["credits"], 11)
        self.assertIsNotNone(d["expires_at"])  # 10 份包默认 12 个月
        rows = self.sql("SELECT b.credits, b.expires_at, b.source FROM report_credit_batches b JOIN users u ON u.id=b.user_id WHERE u.email='user@test.local' ORDER BY b.id")
        self.assertEqual([(r["credits"], r["source"]) for r in rows], [(1, "signup"), (10, "admin")])
        exp = datetime.fromisoformat(rows[1]["expires_at"])
        self.assertGreater((exp - datetime.now(CST)).days, 360)

    def test_03_pro_year_then_month_stacks(self):
        code, d = self.user.call("/api/pro-apply", {"period": "year", "plan": "pro"})
        self.assertEqual(code, 200, d)
        _, inbox = self.admin.call("/api/admin/inbox")
        aid = inbox["applications"][0]["id"]
        code, d = self.admin.call("/api/admin/pro-apply", {"id": aid, "action": "approve"})
        self.assertEqual(code, 200, d)
        until1 = datetime.fromisoformat(d["plan_until"])
        self.assertGreater((until1 - datetime.now(CST)).days, 360)
        # 已是专业版仍可申请续费，批准后叠加 30 天
        code, d = self.user.call("/api/pro-apply", {"period": "month", "plan": "pro"})
        self.assertEqual(code, 200, d)
        _, inbox = self.admin.call("/api/admin/inbox")
        aid = inbox["applications"][0]["id"]
        code, d = self.admin.call("/api/admin/pro-apply", {"id": aid, "action": "approve"})
        until2 = datetime.fromisoformat(d["plan_until"])
        self.assertEqual((until2 - until1).days, 30)

    def test_04_org_expiry_downgrade_and_extend(self):
        member = Client(self.base)
        assert member.call("/api/register", stamp(self.base, {
            "email": "member@test.local", "password": "Member-pw-12345", "consent": True}))[0] == 200
        code, d = self.admin.call("/api/admin/org-create", {
            "name": "试点机构", "seat_limit": 5, "email": "member@test.local", "days": 14, "pilot": True})
        self.assertEqual(code, 200, d)
        org_id = d["org"]["id"]
        self.assertTrue(d["org"]["is_pilot"])
        _, me = member.call("/api/me")
        self.assertEqual(me["plan"], "pro")
        past = (datetime.now(CST) - timedelta(days=1)).isoformat(timespec="seconds")
        self.sql("UPDATE orgs SET expires_at=? WHERE id=?", (past, org_id))
        _, me = member.call("/api/me")
        self.assertEqual(me["plan"], "free")  # 到期自动降级
        code, d = self.admin.call("/api/admin/org-update", {"id": org_id, "extend_days": 365})
        self.assertEqual(code, 200, d)
        _, me = member.call("/api/me")
        self.assertEqual(me["plan"], "pro")

    def test_05_pricing_copy_and_refund_page(self):
        # 2026-12-20 拆多页：完整定价只在 /pricing，首页与条款资料库只留摘要/链接
        html = urllib.request.urlopen(self.base + "/pricing", timeout=5).read().decode()
        for want in ("¥1,999", "报告不限份", "10 份包 ¥299", "¥149", "增值服务",
                     "客户管理", "计划书分享", "同类客户模板", "每天 5 次"):
            self.assertIn(want, html, "/pricing")
        for gone in ("签约 12 个月", "季度实战训练营", "上门演示", "专人陪跑", "按人数报价"):
            self.assertNotIn(gone, html, "/pricing")
        library = urllib.request.urlopen(self.base + "/library", timeout=5).read().decode()
        self.assertIn('href="/pricing"', library)
        self.assertIn("每天可问条款 5 次", library)
        self.assertNotIn("price-card", library)  # 不再整段重复四档定价卡
        html = urllib.request.urlopen(self.base + "/refund", timeout=5).read().decode()
        self.assertIn("退款说明", html)
        self.assertIn("14 天", html)
        code, d = self.user.call("/api/pro/data")
        self.assertEqual(d["items"], [])  # 数据空壳下线


class NameOnlyBrand(unittest.TestCase):
    def test_saved_logo_stripped_for_report_tier(self):
        import server
        saved = {"firm": "示例机构", "logo": b"\x89PNG", "contact": "", "compliance": ""}
        stripped = server._name_only_brand(saved)
        self.assertEqual(stripped["firm"], "示例机构")
        self.assertIsNone(stripped["logo"])
        self.assertEqual(saved["logo"], b"\x89PNG")  # 不改原对象，专业版仍可原样采用
        self.assertIsNone(server._name_only_brand(None))


if __name__ == "__main__":
    unittest.main()
