"""结构化条款：引文必须是已保存原文的连续切片，数值必须能在引文里逐字找到。"""
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core.clause_struct import STATUS_GAP, STATUS_IN, parse_items, validate_items  # noqa: E402

BANNED = ("\u9ec4\u6e58\u5f71",) + tuple(
    part.strip() for part in os.environ.get("HENGCE_BANNED_TERMS", "").split(",") if part.strip()
)
BATCH = ["HC-F30-01", "HC-F30-02", "HC-F30-03", "HC-F30-04", "HC-F30-05",
         "HC-F30-06", "HC-F30-07", "HC-F30-08", "HC-F30-09", "HC-F30-10",
         "HC-F30-11", "HC-F30-12", "HC-F30-13", "HC-F30-14", "HC-F30-15",
         "HC-F30-16", "HC-F30-17", "HC-F30-18", "HC-F30-19", "HC-F30-20",
         "HC-F30-21", "HC-F30-22", "HC-F30-23", "HC-F30-24", "HC-F30-25",
         "HC-F30-26", "HC-F30-27", "HC-F30-28", "HC-F30-29", "HC-F30-30"]


def load(pid):
    return json.loads((ROOT / "kb" / "structured" / f"{pid}.json").read_text(encoding="utf-8"))


class StructuredClauses(unittest.TestCase):
    def test_quotes_match_saved_clause_text(self):
        for pid in BATCH:
            doc = load(pid)
            text = (ROOT / doc["source_text"]["text_file"]).read_text(encoding="utf-8")
            again = parse_items(pid, text, doc["source_text"]["text_file"], doc["source_text"]["url"])
            self.assertEqual(again, doc["items"], pid)
            self.assertEqual(validate_items(text, doc["items"]), [], pid)
            self.assertTrue(any(it["status"] == STATUS_IN and it["kind"] == "保障责任" for it in doc["items"]), pid)
            self.assertTrue(any(it["status"] == STATUS_IN and it["kind"] == "责任免除" for it in doc["items"]), pid)

    def test_gap_items_have_no_fabricated_quote(self):
        for pid in BATCH:
            doc = load(pid)
            for item in doc["items"]:
                if item["status"] == STATUS_GAP:
                    self.assertEqual(item["quote"], "")
                    self.assertEqual(item["name"], STATUS_GAP)
                    self.assertEqual(item["figures"], [])
                    self.assertTrue(item["reason"])

    def test_tampered_quote_fails(self):
        doc = load("HC-F30-01")
        text = (ROOT / doc["source_text"]["text_file"]).read_text(encoding="utf-8")
        bad = json.loads(json.dumps(doc["items"]))
        target = next(it for it in bad if it["status"] == STATUS_IN)
        target["quote"] = target["quote"].replace("保险", "保障", 1)
        self.assertTrue(validate_items(text, bad))

    def test_files_and_catalog_urls(self):
        conn = sqlite3.connect(ROOT / "kb" / "catalog.db")
        for pid, cash in (("HC-F30-11", True), ("HC-F30-15", True), ("HC-F30-04", False), ("HC-F30-12", False)):
            doc = load(pid)
            kinds = {f["kind"]: f for f in doc["files"]}
            self.assertEqual(kinds["现金价值表"]["status"], STATUS_IN if cash else STATUS_GAP)
            if cash:
                row = conn.execute("SELECT cash_value_url FROM products WHERE product_id=?", (pid,)).fetchone()
                self.assertEqual(row[0], kinds["现金价值表"]["url"])
                self.assertTrue(kinds["现金价值表"]["url"].startswith("https://"))
        ten = load("HC-F30-10")
        kinds = {f["kind"]: f for f in ten["files"]}
        self.assertEqual(kinds["费率表"]["status"], STATUS_GAP)
        self.assertEqual(kinds["基本保险金额表"]["status"], STATUS_IN)
        self.assertIn("基本保险金额表", kinds["费率表"]["reason"])
        two = load("HC-F30-02")
        rate = next(f for f in two["files"] if f["kind"] == "费率表")
        self.assertEqual(rate["status"], STATUS_IN)
        self.assertIn("不是可读中文", rate["reason"])
        self.assertIn("不入库", rate["reason"])
        for pid in ("HC-F30-05", "HC-F30-13", "HC-F30-17"):
            kinds = {f["kind"]: f for f in load(pid)["files"]}
            self.assertEqual(kinds["现金价值表"]["status"], STATUS_GAP, pid)
            self.assertEqual(kinds["费率表"]["status"], STATUS_IN, pid)
        eighteen = {f["kind"]: f for f in load("HC-F30-18")["files"]}
        self.assertEqual(eighteen["现金价值表"]["status"], STATUS_IN)
        self.assertTrue(eighteen["现金价值表"]["url"].endswith(".xls"))
        five = load("HC-F30-05")
        ratio_names = [it["name"] for it in five["items"] if it["kind"] == "给付比例" and it["status"] == STATUS_IN]
        self.assertTrue(any("伤残等级" in name for name in ratio_names))
        self.assertTrue(any("骨折" in name for name in ratio_names))
        sixteen = {f["kind"]: f for f in load("HC-F30-16")["files"]}
        self.assertEqual(sixteen["费率表"]["status"], STATUS_GAP)
        self.assertEqual(sixteen["基本保险金额表"]["status"], STATUS_IN)
        self.assertTrue(sixteen["现金价值表"]["url"].endswith(".xls"))
        twenty_two = load("HC-F30-22")
        kinds = {f["kind"]: f for f in twenty_two["files"]}
        self.assertEqual(kinds["费率表"]["status"], STATUS_GAP)
        self.assertEqual(kinds["现金价值表"]["status"], STATUS_GAP)
        guarantee = [it for it in twenty_two["items"] if it["kind"] == "保证利率" and it["status"] == STATUS_IN]
        self.assertEqual(len(guarantee), 1)
        self.assertIn("最低保证利率", guarantee[0]["quote"])
        self.assertEqual([fig["raw"] for fig in guarantee[0]["figures"]], ["1%"])
        blob = "\n".join(it["quote"] + it["name"] for it in twenty_two["items"])
        self.assertNotIn("演示利率", blob)
        self.assertNotIn("结算利率", "".join(it["name"] for it in twenty_two["items"]))
        ages = [fig["raw"] for it in load("HC-F30-08")["items"] if it["kind"] == "年金领取" for fig in it["figures"] if fig["unit"] == "周岁"]
        self.assertIn("55 周岁", ages)
        self.assertIn("65 周岁", [fig["raw"] for it in twenty_two["items"] if it["kind"] == "年金领取" for fig in it["figures"]])
        nineteen = load("HC-F30-19")
        ratios = [fig["raw"] for it in nineteen["items"] if it["kind"] == "给付比例" for fig in it["figures"]]
        self.assertEqual(ratios, ["50%", "20%"])
        twenty = load("HC-F30-20")
        adjust = [it for it in twenty["items"] if it["kind"] == "费率调整" and it["status"] == STATUS_IN]
        self.assertEqual(len(adjust), 1)
        self.assertIn("上限为 30%", adjust[0]["quote"])
        self.assertIn("放弃续保", adjust[0]["quote"])
        self.assertEqual([fig["raw"] for fig in adjust[0]["figures"]], ["85%", "-10%", "30%"])
        self.assertTrue(any(g["kind"] == "院后康复赔付比例" and g["status"] == STATUS_GAP for g in twenty["gaps"]))
        payout = [it["quote"] for it in twenty["items"] if it["kind"] == "给付比例"]
        self.assertTrue(any("公立医院普通部：100%" in q and "60%" in q and "90%" in q for q in payout))
        self.assertTrue(any("离子医疗" in q and "100%" in q for q in payout))
        twenty_four = load("HC-F30-24")
        dividends = [it for it in twenty_four["items"] if it["kind"] == "分红规则" and it["status"] == STATUS_IN]
        self.assertGreaterEqual(len(dividends), 4)
        blob = "\n".join(it["quote"] for it in dividends)
        self.assertIn("红利分配是不确定的", blob)
        self.assertIn("我们不分配红利", blob)
        self.assertIn("公布现金红利储存生息利率", blob)
        self.assertNotIn("演示", blob)
        self.assertNotIn("假设", blob)
        self.assertEqual([fig for it in dividends for fig in it["figures"]], [])
        step = next(it for it in twenty_four["items"] if it["name"] == "有效保险金额")
        self.assertEqual([fig["raw"] for fig in step["figures"]], ["1.75%", "1.75%"])
        self.assertIn("（1+1.75%）", step["quote"])
        for pid in ("HC-F30-25", "HC-F30-26", "HC-F30-27", "HC-F30-28", "HC-F30-29", "HC-F30-30"):
            kinds = {f["kind"]: f for f in load(pid)["files"]}
            self.assertEqual(kinds["保险条款"]["status"], STATUS_IN, pid)
            self.assertTrue(kinds["保险条款"]["url"].startswith("https://cmsweb.aegonthtf.com/"), pid)
            self.assertEqual(kinds["费率表"]["status"], STATUS_GAP, pid)
            self.assertEqual(kinds["现金价值表"]["status"], STATUS_GAP, pid)
            self.assertEqual(kinds["费率表"]["url"], "", pid)
        twenty_six = load("HC-F30-26")
        ann = [it for it in twenty_six["items"] if it["kind"] == "年金领取" and it["status"] == STATUS_IN]
        self.assertTrue(any("起始领取年龄" == it["name"] and "五十五周岁" in it["quote"] for it in ann))
        self.assertTrue(any("0.085" in it["quote"] and "月领方式" == it["name"] for it in ann))
        self.assertFalse(any(fig["raw"] == "55 周岁" for it in ann for fig in it["figures"]))
        thirty = load("HC-F30-30")
        self.assertTrue(any(it["kind"] == "年金领取" and it["figures"] and it["figures"][0]["raw"] == "5.21%" for it in thirty["items"]))
        twenty_nine = load("HC-F30-29")
        self.assertTrue(any(it["kind"] == "给付比例" and it["status"] == STATUS_GAP for it in twenty_nine["items"]))
        self.assertFalse(any("100%" in it["quote"] for it in twenty_nine["items"] if it["kind"] == "给付比例"))

    def test_database_matches_json(self):
        conn = sqlite3.connect(ROOT / "kb" / "structured" / "items.db")
        for pid in BATCH:
            doc = load(pid)
            n = conn.execute("SELECT COUNT(*) FROM clause_items WHERE product_id=?", (pid,)).fetchone()[0]
            self.assertEqual(n, len(doc["items"]))
            text = conn.execute(
                "SELECT text FROM source_texts WHERE product_id=? AND doc_kind=?", (pid, "保险条款")).fetchone()[0]
            self.assertEqual(text, (ROOT / doc["source_text"]["text_file"]).read_text(encoding="utf-8"))

    def test_validator_script_and_banned_words(self):
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_structured.py")],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        blobs = []
        for path in (ROOT / "kb" / "structured").glob("*.json"):
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc["items"] = [{k: v for k, v in it.items() if k != "quote"} for it in doc["items"]]
            blobs.append(json.dumps(doc, ensure_ascii=False))
        for path in [ROOT / "kb" / "structured" / "SCHEMA.md",
                     ROOT / "hengce_core" / "clause_struct.py",
                     ROOT / "tools" / "build_structured.py",
                     ROOT / "tools" / "validate_structured.py"]:
            blobs.append(path.read_text(encoding="utf-8"))
        blob = "\n".join(blobs)
        for bad in BANNED:
            self.assertNotIn(bad, blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)
