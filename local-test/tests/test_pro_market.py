"""专业版全市场产品：本地验收测试。  python3 tests/test_pro_market.py

- 正式目录库 kb/catalog.db：目录 2,206 款、已入库 2,177 款（75 家保司、403,313 段，与网站口径一致），
  免费版与专业版同查全市场 3,545 款完整结果（free_tier 历史标记 30 款不再作门控），没有测试样例、没有虚构数量。目录更新时同步改这里的数字。
- 临时副本里加入一款「测试样例」（虚构文本，只专业版可见），起本地服务（只监听 127.0.0.1），
  证明：免费账号查全市场真实产品、问不到测试样例，专业账号问得到；专业版「责任免除 / 给付比例」入口免费账号 403。
- 抽 4 款产品问责任免除、给付比例：要点已入库的命中要点文件段落；
  给付比例要点未入库的（覆盖缺口，见 ratio_status）如实标注，不冒充要点。
- 页面和回答里没有禁用词。
"""
import http.cookiejar
import json
import os
import shutil
import socket
import sqlite3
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
sys.path.insert(0, str(ROOT))
from hengce_core import catalog as cat  # noqa: E402

_NAME = "\u9ec4\u6e58\u5f71"  # 本人姓名，不写明文
BANNED = tuple(part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip()) + (_NAME,)
SAMPLE = "【测试样例】星河演示专业版测试重疾险"
# (产品编号, 产品名, 责任免除问题, 给付比例问题)
PICKS = [
    ("HC-F30-01", "中英人寿爱守护C款重大疾病保险"),
    ("HC-F30-10", "中意一生容安重大疾病保险"),
    ("HC-F30-20", "中信保诚附加「优悦长伴」长期医疗保险A款（费率可调）"),
    ("HC-F30-27", "同方全球「臻世宝2026」互联网终身寿险"),
]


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
                raw = r.read().decode("utf-8"); code = r.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8"); code = e.code
        try:
            return code, json.loads(raw)
        except json.JSONDecodeError:
            return code, raw


class RealCatalog(unittest.TestCase):
    def test_catalog_is_the_30(self):
        c = cat.connect(ROOT / "kb" / "catalog.db")
        s = cat.stats(c)
        self.assertEqual(s["catalog_products"], 3574)
        self.assertEqual(s["kb_products"], 3545)
        self.assertEqual(s["free_tier_products"], 30)
        self.assertEqual(s["insurers"], 86)
        self.assertEqual(s["passages"], 426367)
        self.assertEqual(s["test_products"], 0)
        self.assertEqual(s["exclusion_in_kb"], 2435)
        self.assertEqual(s["ratio_in_kb"], 420)
        cols = [r[1] for r in c.execute("PRAGMA table_info(products)")]
        for col in cat.CATALOG_COLUMNS + ("free_tier", "kb_status", "exclusion_status", "ratio_status"):
            self.assertIn(col, cols)
        self.assertEqual(len(cat.allowed_ids(c, "free")), 3545)
        self.assertEqual(len(cat.allowed_ids(c, "pro")), 3545)
        # 仓库只存 catalog.db.gz 分片（每片 <20MB）：只有分片时 connect 必须自动拼接解压出可用库
        parts = sorted((ROOT / "kb").glob("catalog.db.gz.part*"))
        self.assertTrue(parts, "kb/catalog.db.gz.part* 分片缺失，仓库推送会丢条款库")
        for p in parts:
            self.assertLess(p.stat().st_size, 20 * 1024 * 1024, f"{p.name} 仍过大，GitHub Blob API 推不上")
        # 解压出的原库近 200MB，/tmp 是小 tmpfs 放不下，临时目录建在仓库盘上
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            target = Path(td) / "catalog.db"
            for p in parts:
                shutil.copy(p, Path(td) / p.name)
            unpacked = cat.connect(target)
            self.assertEqual(cat.stats(unpacked)["insurers"], 86)
            self.assertEqual(cat.stats(unpacked)["kb_products"], 3545)
            unpacked.close()


class Tiers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-pro-test-"))
        cls.catalog = cls.tmp / "catalog.db"
        src = cat.connect(ROOT / "kb" / "catalog.db")
        dst = sqlite3.connect(cls.catalog); src.backup(dst); dst.close(); src.close()
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "ingest.py"), "--catalog", str(cls.catalog),
                              "--insurer", "测试样例保险公司（虚构）", "--name", SAMPLE, "--category", "重疾",
                              "--source", "测试样例（虚构）", "--clause", str(ROOT / "tests" / "fixtures" / "test-sample-pro-only.md"),
                              "--test-sample"], capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        cls.users = cls.tmp / "users.db"
        cls.port = free_port()
        env = dict(os.environ, HENGCE_CATALOG=str(cls.catalog), HENGCE_DB=str(cls.users), HENGCE_PORT=str(cls.port),
                   HENGCE_LLM="off", HENGCE_ADMIN_EMAILS="admin@test.local")
        env.pop("ZHIPU_API_KEY", None); env.pop("OPENAI_API_KEY", None)
        cls.log = open(cls.tmp / "server.log", "w")
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=cls.log, stderr=subprocess.STDOUT)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(600):
            try:
                urllib.request.urlopen(cls.base + "/api/me", timeout=1); break
            except Exception:
                time.sleep(0.1)
        cls.free, cls.pro = Client(cls.base), Client(cls.base)
        assert cls.free.call("/api/register", stamp(cls.base, {"email": "free@test.local", "password": "Test-free-123", "consent": True}))[0] == 200
        assert cls.pro.call("/api/register", stamp(cls.base, {"email": "pro@test.local", "password": "Test-pro-1234", "consent": True}))[0] == 200
        subprocess.run([sys.executable, str(ROOT / "tools" / "set_plan.py"), "--email", "pro@test.local", "--plan", "pro",
                        "--months", "1", "--db", str(cls.users)], check=True, capture_output=True)
        cls.seen = []

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(5); cls.log.close()
        if os.environ.get("KEEP_LOG"):
            print((cls.tmp / "server.log").read_text())
        for text in cls.seen:
            for bad in BANNED:
                assert bad not in text, f"回答里出现禁用词 {bad}"
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ask(self, client, q):
        code, d = client.call("/api/chat", {"question": q})
        self.seen.append(json.dumps(d, ensure_ascii=False))
        self.assertEqual(code, 200, d)
        return d

    def test_listens_only_on_loopback(self):
        out = subprocess.run(["ss", "-ltnH", f"sport = :{self.port}"], capture_output=True, text=True).stdout
        self.assertIn(f"127.0.0.1:{self.port}", out)
        self.assertNotIn(f"0.0.0.0:{self.port}", out)

    def test_meta_is_self_service_real_full_market(self):
        code, d = self.free.call("/api/meta")
        self.assertEqual(code, 200, d)
        self.assertTrue(d["ok"])
        self.assertEqual(d["site"], "self-service")
        self.assertEqual(d["catalog"], "real")
        self.assertIs(d["fictional"], False)
        self.assertEqual(d["product_count"], 3545)  # 免费版同查全市场
        self.assertEqual(d["catalog_products"], 3574)
        self.assertEqual(d["kb_products"], 3545)
        self.assertIn("知全", d["note"])
        self.assertIn("真实在售产品（全市场 3545 款，免费版同查完整结果）", d["note"])
        self.assertIn("HC-F30-15", d["benefit_products"])
        self.assertIn("HC-F30-01", d["benefit_products"])
        self.assertNotIn("HC-F30-24", d["benefit_products"])

    def test_plans_and_limits(self):
        _, f = self.free.call("/api/me"); _, p = self.pro.call("/api/me")
        # 当前定价口径：免费每天 5 次；专业版每天 100 次（公平使用）
        self.assertEqual((f["plan"], f["daily_limit"], f["trial_days_left"], f["pro_fields"]), ("free", 5, 0, False))
        self.assertEqual((p["plan"], p["daily_limit"], p["pro_fields"]), ("pro", 100, True))
        self.assertEqual(f["product_count"], 3545)
        self.assertEqual(p["product_count"], 3546)  # 已入库 3545 款 + 临时测试样例

    def test_product_lists(self):
        _, f = self.free.call("/api/products"); _, p = self.pro.call("/api/products")
        fn = {x["name"] for x in f["products"]}; pn = {x["name"] for x in p["products"]}
        self.assertEqual(len(fn), 3545); self.assertNotIn(SAMPLE, fn)
        self.assertIn(SAMPLE, pn); self.assertTrue(fn < pn)

    def test_pro_only_sample(self):
        q = SAMPLE + "的责任免除是什么？"
        d = self.ask(self.free, q)
        self.assertNotEqual(d["product"], SAMPLE)
        self.assertFalse(any(x["product"] == SAMPLE for x in d["passages"]))
        self.assertFalse(any("测试样例文本" in x["excerpt"] for x in d["passages"]))
        d = self.ask(self.pro, q)
        self.assertEqual(d["product"], SAMPLE)
        self.assertIn("测试样例文本", d["passages"][0]["excerpt"])
        self.assertEqual(d["passages"][0]["section"], "2.2 责任免除")
        d = self.ask(self.pro, SAMPLE + "轻症的给付比例是多少？")
        self.assertEqual(d["passages"][0]["section"], "2.3 给付比例")

    def test_pro_fields_entry(self):
        code, d = self.free.call("/api/pro/fields")
        self.assertEqual(code, 403); self.assertEqual(d["error"], "pro_only")
        code, d = self.free.call("/api/pro/fields?product_id=HC-F30-01")
        self.assertEqual(code, 403)
        code, d = self.pro.call("/api/pro/fields")
        self.assertEqual(code, 200); self.assertEqual(len(d["products"]), 3546)  # 3545 款 + 测试样例
        for pid, name in PICKS:
            code, d = self.pro.call("/api/pro/fields?product_id=" + pid)
            self.seen.append(json.dumps(d, ensure_ascii=False))
            self.assertEqual(code, 200)
            self.assertEqual(d["product"]["name"], name)
            self.assertTrue(d["exclusion"], pid)
            # 给付比例要点覆盖不全：状态说已入库就必须有内容，未入库就如实为空
            if d["product"]["ratio_status"] == "已入库":
                self.assertTrue(d["ratio"], pid)
            else:
                self.assertEqual(d["ratio"], [], pid)
            self.assertTrue(all(x["source"] and x["url"].startswith("https://") for x in d["exclusion"] + d["ratio"]))

    def test_pro_compare(self):
        a, b, c = PICKS[0][0], PICKS[1][0], PICKS[2][0]
        # 免费版：直接调接口被拒，工作台标签也不对免费版开放
        for qs in (f"?ids={a},{b}", "", "?ids=HC-F30-01"):
            code, d = self.free.call("/api/pro/compare" + qs)
            self.assertEqual(code, 403, qs); self.assertEqual(d["error"], "pro_only")
        _, p0 = self.pro.call("/api/me")
        # 专业版选 2 款：并排返回，每列有保险公司和官方出处
        code, d = self.pro.call(f"/api/pro/compare?ids={a},{b}")
        self.seen.append(json.dumps(d, ensure_ascii=False))
        self.assertEqual(code, 200, d)
        self.assertEqual([x["product"]["name"] for x in d["columns"]], [PICKS[0][1], PICKS[1][1]])
        for col in d["columns"]:
            self.assertTrue(col["product"]["insurer"])
            self.assertTrue(col["exclusion"])
            if col["product"]["ratio_status"] == "已入库":
                self.assertTrue(col["ratio"])
            else:  # 要点未覆盖：空 + 如实标注，不编造
                self.assertEqual(col["ratio"], [])
                self.assertEqual(col["ratio_note"], "要点文件未提取到，以条款原文为准")
            for it in col["exclusion"] + col["ratio"]:
                self.assertTrue(it["source"] and it["url"].startswith("https://"))
            # 要点来自入库文件（比对时去掉空白和标点差异，如「责任免除：因」vs「责任免除因」）
            squash = lambda s: "".join(ch for ch in s if ch.isalnum())
            fields_text = squash((ROOT / "kb" / "fields" / f"{col['product']['id']}-fields.md").read_text(encoding="utf-8"))
            self.assertIn(squash(col["exclusion"][0]["text"])[:15], fields_text)
        # 3 款可以，要点和单款入口一致
        code, d3 = self.pro.call(f"/api/pro/compare?ids={a},{b},{c}")
        self.assertEqual(code, 200); self.assertEqual(len(d3["columns"]), 3)
        _, one = self.pro.call(f"/api/pro/fields?product_id={a}")
        self.assertEqual(d3["columns"][0]["exclusion"], one["exclusion"])
        self.assertEqual(d3["columns"][0]["ratio"], one["ratio"])
        # 数量不对 / 重复 / 不存在
        self.assertEqual(self.pro.call(f"/api/pro/compare?ids={a}")[0], 400)
        self.assertEqual(self.pro.call(f"/api/pro/compare?ids={a},{a}")[0], 400)
        self.assertEqual(self.pro.call(f"/api/pro/compare?ids={a},{b},{c},HC-F30-05")[0], 400)
        self.assertEqual(self.pro.call(f"/api/pro/compare?ids={a},NOPE")[0], 404)
        # 没有给付比例要点的产品：该格写明
        code, d = self.pro.call(f"/api/pro/compare?ids=HC-F30-18,{a}")
        self.assertEqual(code, 200)
        col = d["columns"][0]
        self.assertEqual(col["ratio"], [])
        self.assertEqual(col["ratio_note"], "要点文件未提取到，以条款原文为准")
        self.assertTrue(col["exclusion"] and col["exclusion_note"] == "")
        # 对比不计入每天次数
        _, p1 = self.pro.call("/api/me")
        self.assertEqual(p0["used_today"], p1["used_today"])
        self.assertEqual(p1["daily_limit"], 100)

    def test_compare_tab_only_in_pro_ui(self):
        html = (ROOT / "web" / "app.html").read_text(encoding="utf-8")
        self.assertIn('id="tab-cmp" class="hidden"', html)       # 默认隐藏
        self.assertIn("toggle('hidden', !me.pro_fields)", html)  # 只对专业版显示
        _, f = self.free.call("/api/me")
        self.assertFalse(f["pro_fields"])

    def test_exclusion_and_ratio_hit_fields(self):
        # 责任免除要点 4 款都已入库，必须命中要点文件；给付比例要点覆盖不全
        # （HC-F30-10/20 未入库）：已入库的命中要点，未入库的只要求产品对、给原文段落，
        # 不得冒充要点（from_fields 为假）。
        squash = lambda s: "".join(ch for ch in s if ch.isalnum())
        report = []
        for pid, name in PICKS:
            text = squash((ROOT / "kb" / "fields" / f"{pid}-fields.md").read_text(encoding="utf-8"))
            _, fields = self.pro.call("/api/pro/fields?product_id=" + pid)
            ratio_in = fields["product"]["ratio_status"] == "已入库"
            for q, field in ((f"{name}哪些情况不赔？责任免除有哪些？", "责任免除"),
                             (f"{name}的给付比例是多少？", "给付比例")):
                d = self.ask(self.pro, q)
                self.assertEqual(d["product"], name, q)
                top = d["passages"][0]
                if field == "责任免除" or ratio_in:
                    self.assertEqual(top["field"], field, (q, top["section"]))
                    self.assertTrue(top["from_fields"], (q, top["section"]))
                    self.assertIn(squash(top["excerpt"])[:20], text)
                    report.append(f"{pid} {field}：命中《{top['product']}》{top['doctype']}｜{top['section']}（要点文件）")
                else:
                    self.assertFalse(top["from_fields"], (q, top["section"]))
                    report.append(f"{pid} {field}：要点未入库，返回原文段落《{top['product']}》{top['section']}")
        print("\n" + "\n".join(report))

    def test_free_answers_full_market(self):
        d = self.ask(self.free, "中英人寿爱守护C款重大疾病保险哪些情况不赔？")
        self.assertEqual(d["product"], "中英人寿爱守护C款重大疾病保险")
        self.assertEqual(d["passages"][0]["field"], "责任免除")
        # 非原免费 30 款（free_tier=0）也完整出结果，不阉割
        d = self.ask(self.free, "三峡小福星优享版少儿重大疾病保险哪些情况不赔？责任免除有哪些？")
        self.assertEqual(d["product"], "三峡小福星优享版少儿重大疾病保险")
        self.assertTrue(d["passages"])
        self.assertEqual(d["passages"][0]["product"], "三峡小福星优享版少儿重大疾病保险")

    def test_z_new_insurer_auto_visible_to_pro_only(self):
        """服务运行中再入库一款（仍是测试样例）：不用重启，专业版自动能查到，免费版仍是全市场真实 3,545 款。"""
        name2 = "【测试样例】二号演示产品（虚构）"
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "ingest.py"), "--catalog", str(self.catalog),
                              "--insurer", "测试样例保险公司（虚构）", "--name", name2, "--category", "医疗",
                              "--clause", str(ROOT / "tests" / "fixtures" / "test-sample-pro-only.md"), "--test-sample"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        _, f = self.free.call("/api/me"); _, p = self.pro.call("/api/me")
        self.assertEqual(f["product_count"], 3545)
        self.assertEqual(p["product_count"], 3547)  # 3545 款 + 两款测试样例
        d = self.ask(self.pro, name2 + "的给付比例是多少？")
        self.assertEqual(d["product"], name2)
        d = self.ask(self.free, name2 + "的给付比例是多少？")
        self.assertNotEqual(d["product"], name2)

    def test_pages_have_no_banned_words(self):
        for page in ("/", "/login", "/app"):
            req = urllib.request.Request(self.base + page)
            body = self.pro.op.open(req, timeout=10).read().decode("utf-8")
            for bad in BANNED:
                self.assertNotIn(bad, body, page)
        for f in (ROOT / "web").glob("*.html"):
            t = f.read_text(encoding="utf-8")
            for bad in BANNED:
                self.assertNotIn(bad, t, f.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
