"""现金价值表接入利益演示：对得上才展示，对不上不外推，公式按原文算，分红型不出红利。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import benefit as benmod  # noqa: E402


class CashBenefit(unittest.TestCase):
    def test_table_cell_matches_and_age_or_pay_mismatch_is_withheld(self):
        hit = benmod.demo({}, "HC-F30-01", 0, "男", 5)
        self.assertTrue(hit["ok"], hit)
        self.assertEqual(hit["rows"][0]["source_cell"], 8.74)
        self.assertEqual(hit["rows"][0]["cash_value"], 8.74)
        text = (ROOT / "kb" / "sources" / "HC-F30-01" / "cash_value.txt").read_text(encoding="utf-8")
        self.assertIn("8.74", text)
        for row in hit["rows"]:
            self.assertTrue(benmod.CASH["HC-F30-01"].cell_in_source(row["source_cell"]))
        age = benmod.demo({}, "HC-F30-01", 61, "男", 5)
        self.assertFalse(age["ok"])
        self.assertEqual(age["status"], "condition_mismatch")
        self.assertNotIn("rows", age)
        pay = benmod.demo({}, "HC-F30-01", 0, "男", 7)
        self.assertFalse(pay["ok"])
        self.assertEqual(pay["status"], "condition_mismatch")
        scaled = benmod.demo({}, "HC-F30-01", 0, "男", 5, sum_assured=1500)
        self.assertFalse(scaled["ok"])

    def test_sum_scales_only_when_header_states_the_unit(self):
        hit = benmod.demo({}, "HC-F30-01", 0, "男", 5, sum_assured=2000)
        self.assertTrue(hit["ok"], hit)
        self.assertEqual(hit["rows"][0]["source_cell"], 8.74)
        self.assertEqual(hit["rows"][0]["cash_value"], 17.48)
        self.assertIn("每1000元基本保险金额", hit["condition_text"])

    def test_formula_uses_only_parameters_written_in_the_clause(self):
        missing = benmod.demo({}, "HC-F30-20", 30, "男", 1)
        self.assertFalse(missing["ok"])
        self.assertIn("数据补充中", missing["message"])
        self.assertIn("现金价值=", missing["message"])
        hit = benmod.demo({}, "HC-F30-20", 30, "男", 1, premium=1000, elapsed_days=0, cover_days=365)
        self.assertTrue(hit["ok"], hit)
        self.assertEqual(hit["calc_note"], "按合同公式计算")
        self.assertEqual(hit["rows"][0]["cash_value"], 680)
        self.assertIn("32%", hit["formula"])
        self.assertIsNone(hit["rows"][0]["irr"])

    def test_participating_product_does_not_show_dividend_values(self):
        hit = benmod.demo({}, "HC-F30-24", 0, "男", 1)
        self.assertFalse(hit["ok"])
        self.assertIn("红利演示不展示", hit["message"])
        blob = str(hit)
        self.assertNotIn("682.20", blob)
        self.assertNotIn("697.46", blob)

    def test_manual_example_still_matches_cell_by_cell(self):
        doc = benmod.load()["HC-F30-15"]
        text = (ROOT / "kb" / "md" / "HC-F30-15-manual.md").read_text(encoding="utf-8")
        self.assertTrue(benmod.publishable(doc, text))
        hit = benmod.demo({"HC-F30-15": doc}, "HC-F30-15", 40, "男", 10)
        self.assertEqual(hit["mode"], "manual")
        self.assertEqual(hit["rows"][9]["cash_value"], 597560)


if __name__ == "__main__":
    unittest.main()
