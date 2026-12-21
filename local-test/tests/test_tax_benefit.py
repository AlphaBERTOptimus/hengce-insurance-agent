"""税优双额度测算验收：规格 6 用例逐个对数字 + 年收入情景 + 缺参追问。

规格：workspace/proactivity/知全-税优双额度测算规格与验收用例-2026-12-20.md
节税额必须扣除前后税额相减，禁止可扣额 × 边际税率（用例 2、3 防错）。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import consumer_review as cr  # noqa: E402
from hengce_core import tax_benefit as tb  # noqa: E402


class SpecCases(unittest.TestCase):
    """规格第三节验收用例表，逐个写、数字逐个对。"""

    def test_case_1_full_amount_in_30pct_bracket(self):
        r = tb.calculate(500000, 12000, 2400, True)
        self.assertEqual(r["deductible_total"], 14400)
        self.assertEqual(r["tax_saving"], 4320)
        # 个养分开报：当年少缴 3,600，领取本金部分 3% 约 360，不相抵。
        self.assertEqual(r["pension_current_year_tax_saving"], 3600)
        self.assertEqual(r["health_current_year_tax_saving"], 720)
        self.assertEqual(r["pension_withdrawal_tax_rate"], 0.03)
        self.assertEqual(r["pension_withdrawal_tax_on_principal_estimate"], 360)
        self.assertNotIn("net_benefit", r)

    def test_case_2_crossing_bracket_not_marginal_rate(self):
        r = tb.calculate(150000, 12000, 2400, True)
        self.assertEqual(r["deductible_total"], 14400)
        self.assertEqual(r["tax_saving"], 2040)   # 跨 20%→10% 档
        self.assertNotEqual(r["tax_saving"], 2880)  # 14400×20% 的错算法
        self.assertEqual(r["tax_saving"], r["tax_before"] - r["tax_after"])
        self.assertEqual(
            r["pension_current_year_tax_saving"]
            + r["health_current_year_tax_saving"], r["tax_saving"])

    def test_case_3_low_income_capped_at_zero(self):
        r = tb.calculate(10000, 12000, 2400, True)
        self.assertEqual(r["deductible_total"], 14400)
        self.assertEqual(r["deductible_effective"], 10000)
        self.assertEqual(r["taxable_income_after"], 0)
        self.assertEqual(r["tax_saving"], 300)

    def test_case_4_actual_amounts_below_limits(self):
        r = tb.calculate(400000, 8000, 1800, True)
        self.assertEqual(r["deductible_total"], 9800)
        self.assertEqual(r["tax_saving"], 2450)   # 25% 档据实扣除

    def test_case_5_no_tax_code_health_part_zero(self):
        r = tb.calculate(400000, 12000, 2400, False)
        self.assertEqual(r["health_deductible"], 0)
        self.assertEqual(r["health_current_year_tax_saving"], 0)
        self.assertEqual(r["deductible_total"], 12000)
        self.assertEqual(r["tax_saving"], 3000)   # 只有个养部分

    def test_case_6_multiple_policies_capped_2400(self):
        r = tb.calculate(400000, 0, 5000, True,
                         health_policies=[2000, 2000, 1000])
        self.assertEqual(r["health_premium_total"], 5000)
        self.assertEqual(r["health_policy_count"], 3)
        self.assertEqual(r["health_deductible"], 2400)  # 不叠加封顶
        self.assertEqual(r["tax_saving"], 600)


class TaxFunction(unittest.TestCase):
    def test_seven_brackets_quick_deduction(self):
        # 每档上限处税额连续，速算扣除数取规格标准值。
        self.assertEqual(tb.tax_amount(0), 0)
        self.assertEqual(tb.tax_amount(36000), 1080)          # 3%
        self.assertEqual(tb.tax_amount(144000), 11880)        # 10% − 2520
        self.assertEqual(tb.tax_amount(300000), 43080)        # 20% − 16920
        self.assertEqual(tb.tax_amount(420000), 73080)        # 25% − 31920
        self.assertEqual(tb.tax_amount(660000), 145080)       # 30% − 52920
        self.assertEqual(tb.tax_amount(960000), 250080)       # 35% − 85920
        self.assertEqual(tb.tax_amount(1000000), 268080)      # 45% − 181920

    def test_midyear_effective_marked_pending_not_prorated(self):
        r = tb.calculate(400000, 12000, 2400, True,
                         health_policies=[{"premium": 2400,
                                           "has_tax_code": True,
                                           "effective_month": 7}])
        # 不按月份折算猜数，标待核实、按实际扣除凭证为准。
        self.assertEqual(r["health_deductible"], 2400)
        self.assertTrue(any("待核实" in t for t in r["pending_verification"]))
        self.assertIn("待核实", r["report_html"])
        self.assertIn("未按月份折算", r["report_html"])

    def test_unknown_tax_code_health_part_zero(self):
        r = tb.calculate(400000, 12000, 2400, None)
        self.assertEqual(r["health_deductible"], 0)
        self.assertTrue(any("待确认" in t for t in r["pending_verification"]))


class ReportHtml(unittest.TestCase):
    def test_report_labels_and_consumer_review(self):
        r = tb.calculate(500000, 12000, 2400, True)
        report = r["report_html"]
        self.assertIsInstance(report, str)
        self.assertIn(cr.AI_LABEL, report)          # AI 标识
        self.assertIn("按现行政策测算", report)
        self.assertIn("不承诺节税金额", report)
        self.assertIn("产品入口", report)            # 内嵌产品入口提示
        self.assertIn("产品研究", report)
        self.assertIn("4,320", report)
        self.assertIn("当年少缴", report)            # 个养两笔分开报
        self.assertIn("领取时计税", report)
        self.assertIn("经营所得", report)            # 适用范围注明
        review = cr.review(report)
        self.assertTrue(review["ok"], review["findings"])
        self.assertTrue(review["clean"], review["findings"])
        self.assertTrue(r["review"]["ok"])


class ParseQuestion(unittest.TestCase):
    def test_full_sentence_calculates(self):
        out = tb.parse_question(
            "应纳税所得额50万，个人养老金缴了1万2，税优健康险保费2400元，"
            "有税优识别码，能省多少税？")
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["params"]["taxable_income"], 500000)
        self.assertEqual(out["params"]["pension_paid"], 12000)
        self.assertEqual(out["params"]["health_premium"], 2400)
        self.assertIs(out["params"]["has_tax_code"], True)
        self.assertEqual(out["tax_saving"], 4320)
        self.assertIsNone(out["follow_up_question"])

    def test_annual_income_only_scenario_no_precise_number(self):
        out = tb.parse_question(
            "年收入50万，个人养老金缴了1.2万，税优健康险保费2400有识别码，"
            "能省多少？")
        self.assertEqual(out["status"], "scenario_only")
        self.assertIsNone(out["tax_saving"])       # 不给假精确数
        self.assertIsNone(out["result"])
        self.assertTrue(out["scenario_table"])
        # 情景表用假设应纳税所得额，不把年收入 50 万当应纳税所得额。
        assumed = [row["assumed_taxable_income"]
                   for row in out["scenario_table"]]
        self.assertNotIn(500000, assumed)
        self.assertIn("应纳税所得额", out["follow_up_question"])
        self.assertIn("专项附加扣除", out["follow_up_question"])
        self.assertIn("情景", out["report_html"])
        self.assertIn(cr.AI_LABEL, out["report_html"])
        self.assertTrue(cr.review(out["report_html"])["clean"])

    def test_missing_params_one_follow_up_sentence(self):
        out = tb.parse_question("应纳税所得额50万，个人养老金缴了12000，能省多少？")
        self.assertEqual(out["status"], "needs_follow_up")
        self.assertIsNone(out["tax_saving"])
        self.assertIn("health_premium", out["missing"])
        follow_up = out["follow_up_question"]
        self.assertIn("税优健康险保费", follow_up)
        self.assertEqual(follow_up.count("？"), 1)   # 只追问一句
        self.assertNotIn("。", follow_up)

    def test_missing_tax_code_asks_instead_of_guessing(self):
        out = tb.parse_question(
            "应纳税所得额40万，个人养老金缴了12000，税优健康险保费2400")
        self.assertEqual(out["status"], "needs_follow_up")
        self.assertEqual(out["missing"], ["has_tax_code"])
        self.assertIn("识别码", out["follow_up_question"])

    def test_no_tax_code_sentence(self):
        out = tb.parse_question(
            "应纳税所得额40万，个人养老金缴了12000，税优健康险保费2400，"
            "没有识别码")
        self.assertEqual(out["status"], "calculated")
        self.assertIs(out["params"]["has_tax_code"], False)
        self.assertEqual(out["result"]["health_deductible"], 0)
        self.assertEqual(out["tax_saving"], 3000)


if __name__ == "__main__":
    unittest.main()
