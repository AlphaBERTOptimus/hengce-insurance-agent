"""保险金信托：知识问答、场景模拟同源复算、对照表来源、审核层全覆盖。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import insurance_trust as trust  # noqa: E402
from hengce_core.consumer_review import review  # noqa: E402


class Knowledge(unittest.TestCase):
    def test_topics_answer_by_keyword(self):
        cases = {
            "保险金信托门槛是多少": "threshold",
            "和家族信托有什么区别": "vs_family_trust",
            "债务隔离原理是什么": "isolation",
            "设立流程怎么走": "process",
            "受益人怎么安排，未成年子女呢": "beneficiaries",
            "费用有哪些，管理费怎么收": "fees",
            "什么是保险金信托": "definition",
        }
        for question, topic in cases.items():
            out = trust.answer(question)
            self.assertEqual(out["kind"], "knowledge", question)
            self.assertEqual(out["topic"], topic, question)
            self.assertTrue(out["answer"].strip())
            self.assertEqual(out["review_findings"], [], question)
            self.assertIn("AI 生成", out["ai_label"])

    def test_unknown_is_marked_pending_not_guessed(self):
        out = trust.answer("保险金信托在火星上怎么登记")
        self.assertEqual(out["kind"], "unknown")
        self.assertIn("待核实", out["answer"])

    def test_no_recommendation_or_agency(self):
        for question in ("推荐一家信托公司", "帮我代办设立信托"):
            out = trust.answer(question)
            self.assertEqual(out["kind"], "refusal", question)
            self.assertIn("不推荐信托公司", out["answer"])
            self.assertIn("不代办", out["answer"])


class ComparisonTable(unittest.TestCase):
    def test_every_row_has_source_and_checked_date(self):
        table = trust.comparison_table()
        self.assertGreaterEqual(len(table), 5)
        for row in table:
            self.assertTrue(row["source_url"].startswith("http"), row)
            self.assertEqual(row["checked_date"], "2026-12-21", row)
            self.assertTrue(row["insurer"] and row["trust_partner"], row)
            if not row["threshold_verified"]:
                self.assertIn("待核实", row["threshold_text"], row)

    def test_verified_thresholds_are_the_checked_ones(self):
        verified = {r["insurer"] for r in trust.comparison_table()
                    if r["threshold_verified"]}
        self.assertEqual(verified, {"平安人寿", "招商信诺人寿"})
        out = trust.answer("哪些保险公司有保险金信托合作，对照表给我")
        self.assertEqual(out["kind"], "comparison_table")
        self.assertIn("2026-12-21", out["answer"])
        self.assertIn("待核实", out["answer"])
        self.assertEqual(out["review_findings"], [])


class Simulation(unittest.TestCase):
    def test_equal_installments_recompute(self):
        out = trust.simulate(amount=1_000_000, years=10)
        self.assertTrue(out["ok"], out)
        schedule = out["schedule"]
        self.assertEqual(len(schedule), 10)
        self.assertTrue(all(r["payout"] == 100_000 for r in schedule))
        self.assertEqual(sum(r["payout"] for r in schedule), 1_000_000)
        self.assertEqual(schedule[-1]["balance_after"], 0)
        # 费用与受益人拆分未提供：明示未计入，不猜
        joined = "、".join(out["not_included"])
        self.assertIn("设立费", joined)
        self.assertIn("年费", joined)
        self.assertIn("受益人拆分", joined)
        self.assertIn("未计入", out["report_html"])

    def test_fees_and_beneficiaries_recompute(self):
        people = [{"name": "女儿", "share": 0.6}, {"name": "儿子", "share": 0.4}]
        out = trust.simulate(amount=500_000, years=5, beneficiaries=people,
                             setup_fee=10_000, annual_fee_rate=0.003)
        self.assertTrue(out["ok"], out)
        data = out["data"]
        total = data["total_payout"] + data["total_fee"] + data["setup_fee"]
        self.assertAlmostEqual(total, 500_000, places=2)
        for row in out["schedule"]:
            self.assertAlmostEqual(
                sum(s["amount"] for s in row["beneficiaries"]),
                row["payout"], places=2)
        self.assertAlmostEqual(
            sum(d["amount"] for d in data["direct_beneficiaries"]),
            500_000, places=2)
        self.assertEqual(out["not_included"], [])

    def test_missing_params_no_numbers_guessed(self):
        out = trust.simulate(years=10)
        self.assertFalse(out["ok"])
        self.assertTrue(any("amount" in m for m in out["missing"]))
        self.assertEqual(out["schedule"], [])
        self.assertEqual(out["report_html"], "")
        out2 = trust.answer("帮我模拟一下保险金信托分期分配")
        self.assertEqual(out2["kind"], "simulation")
        self.assertFalse(out2["ok"])
        self.assertTrue(out2["missing"])

    def test_bad_shares_not_normalized(self):
        out = trust.simulate(amount=100_000, years=2,
                             beneficiaries=[{"name": "甲", "share": 0.5},
                                            {"name": "乙", "share": 0.3}])
        self.assertTrue(out["ok"], out)
        self.assertIn("受益人拆分", "、".join(out["not_included"]))
        self.assertNotIn("beneficiaries", out["schedule"][0])

    def test_html_bars_no_external_resources_and_escaped(self):
        out = trust.simulate(amount=300_000, years=3,
                             beneficiaries=[{"name": "<script>x</script>",
                                             "share": 1.0}])
        html_text = out["report_html"]
        self.assertIn("width:", html_text)
        self.assertNotIn("<script>", html_text)
        self.assertNotIn("<link", html_text)
        self.assertNotIn("src=", html_text)
        self.assertIn("300,000.00", html_text)
        self.assertIn("AI 生成", html_text)

    def test_answer_parses_simulation(self):
        out = trust.answer("模拟500万元分10年给两个孩子，直接给付和信托分期分配对比一下")
        self.assertEqual(out["kind"], "simulation")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["data"]["amount"], 5_000_000)
        self.assertEqual(out["data"]["years"], 10)
        self.assertEqual(len(out["schedule"]), 10)
        # 比例未给：拆分未计入
        self.assertIn("受益人拆分", "、".join(out["not_included"]))


class ReviewCoverage(unittest.TestCase):
    def test_all_outputs_pass_consumer_review(self):
        outputs = [
            trust.answer("保险金信托门槛是多少"),
            trust.answer("对照表"),
            trust.answer("模拟100万元分5年"),
            trust.answer("完全无关的问题xyz"),
            trust.simulate(amount=100_000, years=2),
        ]
        for out in outputs:
            self.assertEqual(out["review_findings"], [], out)
            for field in ("answer", "report_html"):
                if out.get(field):
                    self.assertTrue(review(out[field])["ok"], (field, out[field][:80]))


if __name__ == "__main__":
    unittest.main()
