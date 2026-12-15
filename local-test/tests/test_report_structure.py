import json
import unittest
from decimal import Decimal
from pathlib import Path

from hengce_core.gap_workbench.engine import calculate

ROOT = Path(__file__).resolve().parents[1]
BANNED = ("工小财", "工商银行", "ICBC")


def demo_result():
    case = json.loads((ROOT / "gap_demos" / "dual-income.json").read_text(encoding="utf-8"))
    return calculate(case)


class ReportStructureTest(unittest.TestCase):
    def test_breakdown_sums_to_need_and_support(self):
        report = demo_result()["report"]
        scene = report["death"][0]
        self.assertEqual(scene["label"], "张先生")
        need = sum(Decimal(row["exact_yuan"]) for row in scene["need_items"])
        support = sum(Decimal(row["exact_yuan"]) for row in scene["support_items"])
        self.assertEqual(need, Decimal("1220000.00"))
        self.assertEqual(support, Decimal("450000.00"))
        self.assertEqual(scene["gap_talk_yuan"], "77万元")
        self.assertEqual(scene["coverage_share"], "37%")
        shares = {row["label"]: row["share"] for row in scene["need_items"]}
        self.assertEqual(shares["房贷本金"], "74%")
        self.assertEqual(shares["教育支出合计"], "26%")

    def test_crosscheck_three_methods(self):
        rows = {row["label"]: row for row in demo_result()["report"]["crosscheck"]}
        self.assertEqual(rows["张先生"]["double_ten"], "150万元")
        self.assertEqual(rows["张先生"]["survivor"], "77万元")
        self.assertEqual(rows["张先生"]["median"], "150万元")
        self.assertIn("生命价值法", rows["张先生"]["note"])

    def test_sensitivity_and_next_steps(self):
        report = demo_result()["report"]
        details = " ".join(row["detail"] for row in report["sensitivity"]["rows"])
        self.assertIn("19.2万元", details)
        self.assertIn("84万元", details)
        self.assertTrue(any("不要先退保" in line for line in report["next_steps"]))
        self.assertTrue(any("失能" in line for line in report["not_counted"]))

    def test_no_internal_jargon_or_banned_words(self):
        result = demo_result()
        document = "\n".join(
            result["document"]["summary"] + result["document"]["analysis"] + result["document"]["appendix"]
        )
        for word in ("规则版本", "假设版本", "校验码", "输入哈希", "gap-wb-1", "demo-2026.12-a"):
            self.assertNotIn(word, document)
        for path in ("web/index.html", "web/gap.html", "web/gap.js"):
            text = (ROOT / path).read_text(encoding="utf-8")
            for word in BANNED:
                self.assertNotIn(word, text, f"{word} in {path}")

    def test_homepage_and_workbench_render_report(self):
        index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("result.report", index)
        self.assertIn("三种口径对照", index)
        gap_js = (ROOT / "web" / "gap.js").read_text(encoding="utf-8")
        self.assertIn("reportHtml", gap_js)
        self.assertIn("报告解读", gap_js)


if __name__ == "__main__":
    unittest.main()
