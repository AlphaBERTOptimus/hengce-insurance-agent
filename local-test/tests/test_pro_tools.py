"""专业版新增：利益演示、产品对比的利益指标、数据六项、获客（分享链接 / 需求大厅 / 客户管理 / 业绩看板）。

python3 tests/test_pro_tools.py

- 免费账号调所有新接口都是 403；未登录 401。
- 没有可展示现金价值表的产品 / 条件不一致：返回「数据补充中」，响应里没有任何利益数字。
- 能对上已入库说明书的产品（目前只有 HC-F30-15）：现金价值与说明书一致，IRR 独立复算一致。
- HC-F30-07 的文件还在，但有一格现金价值对不上已入库正文，接口不展示数字。
- 数据六项全部「尚未收录」，不出现数字记录。
- 获客数据按账号隔离；业绩看板只汇总自己录入的数字；分享链接只读、可停用、不含账号信息。
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from tests.captcha_helper import stamp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
from hengce_core import benefit as benmod  # noqa: E402
from hengce_core import catalog as cat  # noqa: E402
from test_pro_market import BANNED, Client, free_port  # noqa: E402

PRO_GET = ["/api/pro/benefit/products", "/api/pro/plans", "/api/pro/data", "/api/pro/clients", "/api/pro/needs", "/api/pro/dashboard"]
PRO_POST = {"/api/pro/benefit": {"product_id": "HC-F30-07", "age": 40, "gender": "男", "pay_years": 10},
            "/api/pro/plans": {"product_id": "HC-F30-07", "age": 40, "gender": "男", "pay_years": 10},
            "/api/pro/plans/delete": {"id": 1}, "/api/pro/share": {"plan_id": 1}, "/api/pro/share/revoke": {"plan_id": 1},
            "/api/pro/clients": {"name": "王先生"}, "/api/pro/clients/delete": {"id": 1},
            "/api/pro/needs": {"title": "重疾"}, "/api/pro/needs/delete": {"id": 1}}
BENEFIT_KEYS = ("rows", "irr", "gold", "cash_value", "points")


def independent_irr(prem, pay, year, cv):
    """另写一遍：牛顿法 + 年初交费，用来核对 benefit.irr。"""
    r = 0.02
    for _ in range(100):
        f = sum(-prem * (1 + r) ** (year - t) for t in range(min(year, pay))) + cv
        df = sum(-prem * (year - t) * (1 + r) ** (year - t - 1) for t in range(min(year, pay)))
        r -= f / df
    return r


class ProTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-pro-tools-"))
        cls.catalog = cls.tmp / "catalog.db"
        src = cat.connect(ROOT / "kb" / "catalog.db")
        dst = sqlite3.connect(cls.catalog); src.backup(dst); dst.close(); src.close()
        cls.users = cls.tmp / "users.db"
        cls.port = free_port()
        env = dict(os.environ, HENGCE_CATALOG=str(cls.catalog), HENGCE_DB=str(cls.users), HENGCE_PORT=str(cls.port), HENGCE_LLM="off")
        env.pop("ZHIPU_API_KEY", None); env.pop("OPENAI_API_KEY", None)
        cls.log = open(cls.tmp / "server.log", "w")
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=cls.log, stderr=subprocess.STDOUT)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1); break
            except Exception:
                time.sleep(0.1)
        cls.anon, cls.free, cls.pro, cls.pro2 = Client(cls.base), Client(cls.base), Client(cls.base), Client(cls.base)
        for c, e in ((cls.free, "free"), (cls.pro, "pro"), (cls.pro2, "pro2")):
            assert c.call("/api/register", stamp(cls.base, {"email": f"{e}@test.local", "password": "Test-pw-12345", "consent": True}))[0] == 200
        for e in ("pro", "pro2"):
            cls.set_plan(e, "pro")
        cls.seen = []

    @classmethod
    def set_plan(cls, e, plan):
        subprocess.run([sys.executable, str(ROOT / "tools" / "set_plan.py"), "--email", f"{e}@test.local", "--plan", plan]
                       + (["--months", "1"] if plan == "pro" else []) + ["--db", str(cls.users)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(5); cls.log.close()
        if os.environ.get("KEEP_LOG"):
            print((cls.tmp / "server.log").read_text())
        for text in cls.seen:
            for bad in BANNED:
                assert bad not in text, f"出现禁用词 {bad}"
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, client, path, body=None):
        code, d = client.call(path, body)
        self.seen.append(json.dumps(d, ensure_ascii=False) if not isinstance(d, str) else d)
        return code, d

    # ---- 档位
    def test_free_gets_403_everywhere(self):
        for path in PRO_GET:
            code, d = self.call(self.free, path)
            self.assertEqual((code, d.get("error")), (403, "pro_only"), path)
            self.assertEqual(self.anon.call(path)[0], 401, path)
        for path, body in PRO_POST.items():
            code, d = self.call(self.free, path, body)
            self.assertEqual((code, d.get("error")), (403, "pro_only"), path)
            self.assertEqual(self.anon.call(path, body)[0], 401, path)
        _, me = self.free.call("/api/me")
        self.assertFalse(me["pro_tools"])
        _, me = self.pro.call("/api/me")
        self.assertTrue(me["pro_tools"])

    def test_pro_can_enter_all(self):
        for path in PRO_GET:
            code, d = self.call(self.pro, path)
            self.assertEqual(code, 200, (path, d)); self.assertTrue(d["ok"])

    def test_ui_entries(self):
        html = (ROOT / "web" / "app.html").read_text(encoding="utf-8")
        for tid, label in (("tab-ben", "利益演示"), ("tab-cmp", "产品对比"), ("tab-data", "数据"), ("tab-acq", "获客")):
            self.assertIn(f'id="{tid}" class="hidden">{label}</button>', html)
        for sid, label in (("s-plans", "分享链接"), ("s-needs", "需求大厅"), ("s-clients", "客户管理"), ("s-dash", "业绩看板")):
            self.assertRegex(html, rf'id="{sid}"[^>]*>[^<]*{label}')
        self.assertIn("toggle('hidden', !me.pro_tools)", html)
        _, d = self.pro.call("/api/pro/data")
        self.assertEqual([x["name"] for x in d["items"]], ["产品排行", "保险公司评分", "分红实现率", "万能险结算利率", "偿付能力", "地区保费"])

    # ---- 利益演示
    def test_benefit_not_collected_has_no_numbers(self):
        _, lst = self.call(self.pro, "/api/pro/benefit/products")
        collected = {p["id"] for p in lst["products"] if p["condition"]}
        self.assertEqual(collected, {"HC-F30-15"})
        self.assertEqual(lst["collected"], 1)
        withheld = next(p for p in lst["products"] if p["id"] == "HC-F30-07")
        self.assertEqual(withheld["status"], "数据补充中")
        self.assertIsNone(withheld["condition"])
        for pid in ("HC-F30-01", "HC-F30-07", "HC-F30-08", "HC-F30-24"):  # 列错位、对不上，或没有表
            code, d = self.call(self.pro, "/api/pro/benefit", {"product_id": pid, "age": 40, "gender": "男", "pay_years": 10})
            self.assertEqual(code, 200); self.assertFalse(d["ok"]); self.assertEqual(d["status"], "not_collected")
            self.assertIn("数据补充中", d["message"])
            blob = json.dumps(d, ensure_ascii=False)
            for k in BENEFIT_KEYS:
                self.assertNotIn(k, d)
            self.assertNotIn("5230", blob)
            self.assertNotIn("1000000", blob)
            self.assertNotIn("1,000,000", blob)
        # 有表的产品，条件不一致：不外推
        for args in ((30, "男", 10), (40, "女", 10), (40, "男", 5)):
            code, d = self.call(self.pro, "/api/pro/benefit", {"product_id": "HC-F30-15", "age": args[0], "gender": args[1], "pay_years": args[2]})
            self.assertFalse(d["ok"]); self.assertEqual(d["status"], "condition_mismatch"); self.assertIn("不做推算", d["message"])
            self.assertIn("数据补充中", d["message"])
            for k in BENEFIT_KEYS:
                self.assertNotIn(k, d)
        self.assertEqual(self.pro.call("/api/pro/benefit", {"product_id": "HC-F30-15", "age": "x", "gender": "男", "pay_years": 10})[0], 400)

    def test_benefit_matches_manual(self):
        doc07 = json.loads((ROOT / "kb" / "benefit" / "HC-F30-07.json").read_text("utf-8"))
        doc15 = json.loads((ROOT / "kb" / "benefit" / "HC-F30-15.json").read_text("utf-8"))
        text07 = (ROOT / "kb" / "md" / "HC-F30-07-manual.md").read_text("utf-8")
        text15 = (ROOT / "kb" / "md" / "HC-F30-15-manual.md").read_text("utf-8")
        self.assertFalse(benmod.publishable(doc07, text07))  # 第 65 年现金价值不在已入库正文里
        self.assertTrue(benmod.publishable(doc15, text15))
        _, p0 = self.pro.call("/api/me")
        code, d = self.call(self.pro, "/api/pro/benefit", {"product_id": "HC-F30-15", "age": 40, "gender": "男", "pay_years": 10})
        self.assertEqual(code, 200); self.assertTrue(d["ok"], d)
        rows = {r["year"]: r for r in d["rows"]}
        for y, cv, cum in ((1, 12240, 58660), (10, 597560, 586600), (60, 957150, 586600)):
            self.assertEqual((rows[y]["cash_value"], rows[y]["cum_premium"]), (cv, cum), y)
        for r in d["rows"]:
            self.assertAlmostEqual(r["irr"], round(independent_irr(58660, 10, r["year"], r["cash_value"]) * 100, 2), places=2)
            self.assertAlmostEqual(r["gold"], r["cash_value"] / r["cum_premium"], places=3)
        self.assertEqual(d["breakeven_year"], 10)
        self.assertNotIn(11, rows)  # 原表没有的年度不补
        self.assertIn("不构成投保建议", d["disclaimer"])
        self.assertTrue(d["source"]["url"].startswith("https://"))
        _, p1 = self.pro.call("/api/me")
        self.assertEqual(p1["used_today"], p0["used_today"] + 1)  # 测算计次

    def test_benefit_json_rebuilds_from_pdf(self):
        pdf_dir = Path("/workspace/hengce-free30/pdfs")
        if not (pdf_dir / "HC-F30-07_manual.pdf").exists():
            self.skipTest("本机没有原始 PDF")
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "extract_benefit.py"), "--check", "--pdf-dir", str(pdf_dir)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_bad_benefit_file_rejected(self):
        d = self.tmp / "bad"; d.mkdir(exist_ok=True)
        doc = json.loads((ROOT / "kb" / "benefit" / "HC-F30-07.json").read_text("utf-8"))
        doc["rows"][3]["cum_premium"] += 1  # 自检不过
        (d / "x.json").write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
        self.assertEqual(benmod.load(d), {})

    # ---- 产品对比
    def test_compare_benefit(self):
        code, d = self.call(self.pro, "/api/pro/compare?ids=HC-F30-15,HC-F30-01")
        self.assertEqual(code, 200)
        self.assertFalse(d["benefit_same_condition"])
        self.assertIn("不能直接横比", d["benefit_note"])
        shown, hidden = d["columns"]
        self.assertTrue(shown["benefit"]["points"]); self.assertEqual(shown["benefit_note"], "")
        self.assertIn("exclusion", shown)
        pts = {p["year"]: p for p in shown["benefit"]["points"]}
        self.assertEqual(pts[10]["cash_value"], 597560)
        self.assertIsNone(hidden["benefit"]); self.assertIn("数据补充中", hidden["benefit_note"])
        self.assertTrue(hidden["exclusion"])
        code, d = self.call(self.pro, "/api/pro/compare?ids=HC-F30-01,HC-F30-10")
        self.assertFalse(d["benefit_same_condition"])
        for col in d["columns"]:
            self.assertIsNone(col["benefit"]); self.assertIn("数据补充中", col["benefit_note"])
            self.assertTrue(col["exclusion"])
        self.assertIn("数据补充中", d["benefit_note"])
        code, d = self.call(self.pro, "/api/pro/compare?ids=HC-F30-07,HC-F30-01")
        self.assertFalse(d["benefit_same_condition"]); self.assertIn("数据补充中", d["benefit_note"])
        for col in d["columns"]:
            self.assertIsNone(col["benefit"])

    def test_compare_summary_cites_body(self):
        code, d = self.call(self.pro, "/api/pro/compare?ids=HC-F30-15,HC-F30-14,HC-F30-01")
        self.assertEqual(code, 200, d)
        summary = d["summary"]
        self.assertLessEqual(summary["chars"], 300)
        self.assertEqual(summary["chars"], len("".join(summary["text"].split())))
        self.assertGreaterEqual(len(summary["sentences"]), 4)
        blocks = {b["id"]: b["text"] for b in summary["blocks"]}
        parts = []
        for col in d["columns"]:
            for it in col["exclusion"] + col["ratio"]:
                parts.append(it["text"])
            parts.append(col["exclusion_note"])
            parts.append(col["ratio_note"])
            parts.append(col["benefit_note"])
            if col["benefit"]:
                parts.append(col["benefit"]["condition_text"])
        parts.append(blocks["cmp-cover"])
        blob = "".join("".join(p.split()) for p in parts if p)
        for s in summary["sentences"]:
            self.assertTrue(s["text"] and s["source_id"])
            self.assertIn(s["source_id"], blocks)
            cited = "".join(blocks[s["source_id"]].split())
            self.assertTrue(cited)
            self.assertIn(cited, blob)
            for bad in ("推荐", "更好", "优势", "适合", "划算"):
                self.assertNotIn(bad, s["text"])
        texts = "".join(s["text"] for s in summary["sentences"])
        self.assertIn("保障责任未入库。", texts)
        self.assertIn("第2款给付比例未入库。", texts)
        self.assertIn("第1款现金价值有说明书示例。", texts)
        self.assertIn("第3款现金价值未入库。", texts)

    # ---- 数据
    def test_data_not_collected(self):
        _, d = self.call(self.pro, "/api/pro/data")
        self.assertEqual(len(d["items"]), 6)
        for it in d["items"]:
            self.assertEqual(it["status"], "尚未收录"); self.assertEqual(it["records"], [])
            self.assertTrue(it["missing"])
            self.assertIsNone(re.search(r"\d+(\.\d+)?\s*%", it["missing"] + it.get("note", "")))  # 不出现任何百分比数字

    # ---- 获客
    def test_crm_isolation_and_dashboard(self):
        _, dash0 = self.call(self.pro2, "/api/pro/dashboard")
        self.assertEqual((dash0["clients_total"], dash0["deal_premium_sum"], dash0["conversion"]), (0, 0, None))
        code, c1 = self.call(self.pro, "/api/pro/clients", {"name": "王先生", "status": "已成交", "deal_premium": 12000})
        self.assertEqual(code, 200)
        self.call(self.pro, "/api/pro/clients", {"name": "李女士"})
        self.assertEqual(self.pro.call("/api/pro/clients", {"name": ""})[0], 400)
        self.assertEqual(self.pro.call("/api/pro/clients", {"name": "x", "deal_premium": "abc"})[0], 400)
        code, n1 = self.call(self.pro, "/api/pro/needs", {"title": "孩子重疾", "category": "重疾", "client_id": c1["id"]})
        self.assertEqual(code, 200)
        _, needs = self.call(self.pro, "/api/pro/needs")
        self.assertEqual(needs["needs"][0]["client_name"], "王先生")
        # 另一个专业版账号看不到、改不了、删不掉
        _, other = self.call(self.pro2, "/api/pro/clients"); self.assertEqual(other["clients"], [])
        _, other = self.call(self.pro2, "/api/pro/needs"); self.assertEqual(other["needs"], [])
        self.assertEqual(self.pro2.call("/api/pro/clients", {"id": c1["id"], "name": "改掉"})[0], 400)
        self.assertEqual(self.pro2.call("/api/pro/clients/delete", {"id": c1["id"]})[0], 404)
        self.assertEqual(self.pro2.call("/api/pro/needs/delete", {"id": n1["id"]})[0], 404)
        _, dash = self.call(self.pro, "/api/pro/dashboard")
        self.assertEqual(dash["clients_total"], 2); self.assertEqual(dash["clients_by_status"]["已成交"], 1)
        self.assertEqual(dash["deal_premium_sum"], 12000); self.assertEqual(dash["conversion"], 50.0)
        self.assertEqual(dash["needs_by_status"]["待跟进"], 1)
        # 编辑 / 删除
        self.assertEqual(self.pro.call("/api/pro/needs", {"id": n1["id"], "title": "孩子重疾", "status": "方案中"})[0], 200)
        self.assertEqual(self.pro.call("/api/pro/needs/delete", {"id": n1["id"]})[0], 200)

    def test_plan_and_share_link(self):
        code, d = self.call(self.pro, "/api/pro/plans", {"product_id": "HC-F30-01", "age": 40, "gender": "男", "pay_years": 10})
        self.assertEqual(code, 400)  # 没有现金价值表的不能存
        code, d = self.call(self.pro, "/api/pro/plans", {"product_id": "HC-F30-07", "age": 40, "gender": "男", "pay_years": 10, "title": "对不上的不保存"})
        self.assertEqual(code, 400)
        code, d = self.call(self.pro, "/api/pro/plans", {"product_id": "HC-F30-15", "age": 40, "gender": "男", "pay_years": 10, "title": "测试计划书"})
        self.assertEqual(code, 200); pid = d["id"]
        self.assertEqual(self.pro2.call("/api/pro/share", {"plan_id": pid})[0], 404)  # 别人的计划书不能分享
        code, s = self.call(self.pro, "/api/pro/share", {"plan_id": pid})
        self.assertEqual(code, 200); self.assertTrue(s["path"].startswith("/s/"))
        page = urllib.request.urlopen(self.base + s["path"], timeout=10).read().decode("utf-8")  # 未登录也能看只读页
        self.seen.append(page)
        for must in ("测试计划书", "597,560", "不构成投保建议", "衡策 · 保险经纪人助理", "官方原文"):
            self.assertIn(must, page)
        self.assertNotIn("pro@test.local", page)
        _, plans = self.call(self.pro, "/api/pro/plans")
        self.assertEqual(plans["plans"][0]["share_views"], 1)
        # 专业版到期后，分享页失效
        self.set_plan("pro", "free")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + s["path"], timeout=10)
        self.set_plan("pro", "pro")
        self.assertEqual(self.pro.call("/api/pro/share/revoke", {"plan_id": pid})[0], 200)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + s["path"], timeout=10)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + "/s/not-a-real-token-xyz", timeout=10)

    def test_no_banned_words_in_new_files(self):
        for f in [ROOT / "web" / "app.html", ROOT / "server.py"] + list((ROOT / "hengce_core").glob("*.py")) + list((ROOT / "kb" / "benefit").glob("*.json")):
            t = f.read_text(encoding="utf-8")
            if f.name == "server.py":  # server.py 里有禁用词替换表，单独只查新增代码段
                t = t[t.index("# ---- 专业版：利益演示"):t.index("def advisor_gap")] + t[t.index("PRO_GET = {"):t.index("# ---------------------------------------------------------------- admin")]
            for bad in BANNED:
                self.assertNotIn(bad, t, f.name)
        for f in [ROOT / "web" / "app.html"] + list((ROOT / "hengce_core").glob("*.py")):
            t = f.read_text(encoding="utf-8")
            for bad in ("资质", "牌照", "备案号齐全", "持牌", "认证顾问"):
                self.assertNotIn(bad, t, f.name)


if __name__ == "__main__":
    import urllib.error  # noqa: F401
    unittest.main(verbosity=2)
