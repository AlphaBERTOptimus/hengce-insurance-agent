"""第三批保单整理 + 家庭保障年检（不存敏感数据版）用例。

python3 -m unittest tests.test_policy_organize  （在 local-test 目录下）
或 python3 -m pytest tests/test_policy_organize.py
覆盖：抽参（多张/单位换算/中文数字/月缴换算）、汇总复算、缺失明示未计入、
保费不重复计、存量流量不混减、年检增减、无上年数据、日期边界、隐私与审核。
"""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import policy_organize as po  # noqa: E402

TODAY = date(2026, 12, 21)
FAMILY = ("爸爸的重疾险保额50万年缴6000元交20年保障终身，"
          "妈妈的医疗险保额200万元年缴800元交1年保障1年，"
          "本人的定期寿险保额100万月缴500元交10年保障30年")


class TestParse(unittest.TestCase):
    def test_multi_policy_extraction(self):
        policies = po.parse_policies(FAMILY)
        self.assertEqual(len(policies), 3)
        dad, mom, me = policies
        self.assertEqual((dad["member"], dad["category"]), ("爸爸", "重疾险"))
        self.assertEqual(dad["coverage_yuan"], 500000)
        self.assertEqual(dad["annual_premium_yuan"], 6000)
        self.assertEqual(dad["pay_years"], 20)
        self.assertEqual(dad["term_label"], "终身")
        self.assertEqual(dad["missing_fields"], [])
        self.assertEqual((mom["member"], mom["category"]), ("妈妈", "医疗险"))
        self.assertEqual(mom["coverage_yuan"], 2000000)
        self.assertEqual(mom["term_years"], 1)
        self.assertEqual(me["category"], "寿险")
        self.assertEqual(me["monthly_premium_yuan"], 500)
        self.assertEqual(me["annual_premium_yuan"], 6000)  # 月缴×12
        self.assertEqual(me["term_years"], 30)
        for p in policies:
            self.assertEqual(p["schema_version"], po.SCHEMA_VERSION)
            self.assertIs(p["persist"], False)

    def test_unit_conversion_and_chinese_numerals(self):
        p = po.parse_policies("重疾险保额五十万年缴六千元交二十年保障终身")[0]
        self.assertEqual(p["coverage_yuan"], 500000)
        self.assertEqual(p["annual_premium_yuan"], 6000)
        self.assertEqual(p["pay_years"], 20)
        p = po.parse_policies("意外险保额1.5万元年缴3千元交5年保障5年")[0]
        self.assertEqual(p["coverage_yuan"], 15000)
        self.assertEqual(p["annual_premium_yuan"], 3000)
        p = po.parse_policies("医疗险保额500000元年缴800元")[0]
        self.assertEqual(p["coverage_yuan"], 500000)

    def test_shorthand_and_reversed_amount(self):
        self.assertEqual(po.parse_policies("重疾险50万年缴6000元")[0]["coverage_yuan"], 500000)
        self.assertEqual(po.parse_policies("50万重疾险年缴6000元")[0]["coverage_yuan"], 500000)
        self.assertEqual(po.parse_policies("保额50万的重疾险年缴6000元")[0]["coverage_yuan"], 500000)

    def test_per_policy_quantity_expands(self):
        policies = po.parse_policies("两份重疾险每份保额50万年缴各3000元交20年保障终身")
        self.assertEqual(len(policies), 2)
        summary = po.summarize(policies)
        self.assertEqual(summary["policy_count"], 2)
        self.assertEqual(summary["total_coverage_yuan"], 1000000)
        self.assertEqual(summary["annual_premium_yuan"], 6000)


class TestMissingExplicit(unittest.TestCase):
    def test_missing_coverage_not_zero(self):
        result = po.generate("重疾险年缴6000元交20年保障终身", "organize", today=TODAY)
        p = result["policies"][0]
        self.assertIsNone(p["coverage_yuan"])
        self.assertIn("保额", p["missing_fields"])
        # 全部保额缺失时合计为 None，不冒充 0
        self.assertIsNone(result["summary"]["total_coverage_yuan"])
        self.assertEqual(result["summary"]["coverage_missing_count"], 1)
        self.assertIn("未计入", result["report_html"])

    def test_coverage_without_unit_not_guessed(self):
        p = po.parse_policies("重疾险保额50年缴6000元")[0]
        self.assertIsNone(p["coverage_yuan"])
        self.assertTrue(any("单位" in n for n in p["notes"]))

    def test_premium_without_frequency_not_counted_as_annual(self):
        result = po.generate("重疾险保额50万保费6000元交20年保障终身", "organize", today=TODAY)
        p = result["policies"][0]
        self.assertEqual(p["premium_unknown_freq_yuan"], 6000)
        self.assertIsNone(p["annual_premium_yuan"])
        self.assertIsNone(result["summary"]["annual_premium_yuan"])
        self.assertIn("频率未标注", result["report_html"])

    def test_unknown_category_not_guessed(self):
        result = po.generate("一份保险保额50万年缴6000元交20年", "organize", today=TODAY)
        self.assertIsNone(result["policies"][0]["category"])
        self.assertIn("险种", result["policies"][0]["missing_fields"])
        self.assertEqual(result["summary"]["categories_present"], [])
        self.assertIn("未标注险种", result["report_html"])

    def test_no_policy_recognized(self):
        result = po.generate("帮我整理一下保单", "organize", today=TODAY)
        self.assertEqual(result["policies"], [])
        self.assertEqual(result["summary"]["policy_count"], 0)
        self.assertIsNone(result["summary"]["total_coverage_yuan"])
        self.assertIn("未识别到保单", result["report_html"])


class TestSummaryRecalc(unittest.TestCase):
    def test_summary_recomputed_from_policies(self):
        result = po.generate(FAMILY, "organize", today=TODAY)
        policies, summary = result["policies"], result["summary"]
        self.assertEqual(summary["policy_count"], 3)
        self.assertEqual(summary["total_coverage_yuan"],
                         sum(p["coverage_yuan"] for p in policies))
        self.assertEqual(summary["total_coverage_yuan"], 3500000)
        self.assertEqual(summary["annual_premium_yuan"],
                         sum(p["annual_premium_yuan"] for p in policies))
        self.assertEqual(summary["annual_premium_yuan"], 12800)
        self.assertEqual(summary["category_coverage_yuan"],
                         {"重疾险": 500000, "医疗险": 2000000, "寿险": 1000000})
        # 分类小计相加 = 总额（同源），且总额不是小计再叠加一遍
        self.assertEqual(sum(summary["category_coverage_yuan"].values()),
                         summary["total_coverage_yuan"])

    def test_rounding_same_source(self):
        # 1.005 万 + 2.005 万：元口径精确相加 30100，万元展示同源派生
        result = po.generate("重疾险保额1.005万年缴100元，意外险保额2.005万年缴100元",
                             "organize", today=TODAY)
        self.assertEqual(result["summary"]["total_coverage_yuan"], 30100)
        self.assertIn("3.01 万元（30,100 元）", result["report_html"])
        self.assertEqual(po.fmt_wan(10050), "1.01 万元")  # 四舍五入，不截断

    def test_premium_not_double_counted(self):
        # 年缴 + 月缴同时写：只计年缴一次
        result = po.generate("重疾险保额50万年缴6000元月缴500元交20年保障终身",
                             "organize", today=TODAY)
        self.assertEqual(result["summary"]["annual_premium_yuan"], 6000)
        # 总保费是累计口径，不并入年缴合计
        result = po.generate("重疾险保额50万年缴6000元交20年总保费12万元保障终身",
                             "organize", today=TODAY)
        self.assertEqual(result["policies"][0]["total_premium_yuan"], 120000)
        self.assertEqual(result["summary"]["annual_premium_yuan"], 6000)
        # 趸交不计入年缴流量
        result = po.generate("年金险保额20万趸交10万元保障终身", "organize", today=TODAY)
        self.assertEqual(result["policies"][0]["single_premium_yuan"], 100000)
        self.assertIsNone(result["summary"]["annual_premium_yuan"])


class TestOrganizeReport(unittest.TestCase):
    def test_report_sections_and_privacy(self):
        result = po.generate(FAMILY, "保单整理", today=TODAY)
        html = result["report_html"]
        for section in ("保单清单", "按险种汇总", "保障结构图", "缴费时间轴"):
            self.assertIn(section, html)
        self.assertIn("bar-fill w", html)  # HTML/CSS 条形（CSS 类宽度，无行内 style）
        self.assertNotIn("style=", html)
        self.assertIn("年缴保费合计", html)
        self.assertIn("存量", html)
        self.assertIn("流量", html)
        self.assertIn("不相减", html)  # 存量/流量不混减的口径说明
        # 隐私：明示不保存，结构预留 schema_version / persist=False
        self.assertIn("不保存、不落库", result["privacy_note"])
        self.assertIn("关闭页面后即删除", html)
        self.assertIs(result["persist"], False)
        self.assertIs(result["summary"]["persist"], False)
        self.assertEqual(result["schema_version"], po.SCHEMA_VERSION)
        # AI 标识 + 消费者保护审核
        self.assertIn("AI 生成", result["ai_label"])
        self.assertIn(result["ai_label"], html)
        self.assertTrue(result["review_ok"])
        self.assertEqual(result["review_findings"], [])

    def test_invalid_kind_rejected(self):
        with self.assertRaises(ValueError):
            po.generate(FAMILY, "对比报告", today=TODAY)


class TestAnnualCheck(unittest.TestCase):
    def test_no_previous_data_explicit(self):
        result = po.generate(FAMILY, "annual", today=TODAY)
        self.assertIsNone(result["comparison"])
        self.assertIn("无上年数据", result["report_html"])
        self.assertIn("不编造上年数字", result["report_html"])

    def test_delta_stock_and_flow_separate(self):
        previous = po.generate(
            "爸爸的重疾险保额40万年缴6000元交20年保障终身，"
            "妈妈的医疗险保额200万元年缴800元交1年保障1年",
            "organize", today=date(2025, 12, 21))["summary"]
        result = po.generate(FAMILY, "家庭保障年检", previous=previous, today=TODAY)
        rows = {r["metric"]: r for r in result["comparison"]["rows"]}
        # 存量：重疾保额 +10 万（+25.0%）；寿险上年未见（完整快照按 0）+100 万
        self.assertEqual(rows["重疾险保额"]["delta"], 100000)
        self.assertEqual(rows["重疾险保额"]["delta_pct"], 25.0)
        self.assertEqual(rows["寿险保额"]["previous"], 0)
        self.assertEqual(rows["寿险保额"]["delta"], 1000000)
        self.assertIsNone(rows["寿险保额"]["delta_pct"])  # 上年为 0 不算百分比
        self.assertEqual(rows["保额算术合计"]["delta"], 1100000)
        # 流量：年缴 6800 -> 12800，增 6000；不与保额存量混减
        self.assertEqual(rows["年缴保费合计"]["kind"], "流量（每年）")
        self.assertEqual(rows["年缴保费合计"]["delta"], 6000)
        self.assertEqual(rows["保单份数"]["delta"], 1)
        self.assertIn("与上年对比", result["report_html"])

    def test_previous_missing_field_not_treated_as_zero(self):
        # 上年汇总不是完整快照、且没给年缴：增减未计入，不把缺失当 0
        previous = {"policy_count": 2, "total_coverage_yuan": 2400000,
                    "category_coverage_yuan": {"重疾险": 400000}}
        result = po.generate(FAMILY, "annual", previous=previous, today=TODAY)
        rows = {r["metric"]: r for r in result["comparison"]["rows"]}
        self.assertIsNone(rows["年缴保费合计"]["delta"])
        self.assertIn("上年该项未提供", rows["年缴保费合计"]["note"])
        self.assertIsNone(rows["医疗险保额"]["delta"])  # 上年未提供该险种，非 0

    def test_gap_hints_category_only(self):
        result = po.generate(FAMILY, "annual", today=TODAY)
        self.assertEqual([h["category"] for h in result["gap_hints"]], ["意外险"])
        self.assertIn("类别空缺", result["report_html"])
        self.assertIn("不推荐任何产品", result["report_html"])
        # 四类齐全时无空缺提示
        full = FAMILY + "，孩子的意外险保额20万年缴200元交1年保障1年"
        result = po.generate(full, "annual", today=TODAY)
        self.assertEqual(result["gap_hints"], [])
        self.assertIn("未见类别空缺", result["report_html"])


class TestDateBoundaries(unittest.TestCase):
    def test_leap_day_anniversary_and_last_payment(self):
        result = po.generate(
            "重疾险保额50万年缴6000元交3年保障终身2024年2月29日投保",
            "annual", today=date(2026, 2, 28))
        pay = [r for r in result["reminders"] if r["type"] == "缴费"][0]
        # 2024-02-29 起交 3 期：2024/2025-02-28/2026-02-28，今天缴费剩余 0 天
        self.assertEqual(pay["date"], "2026-02-28")
        self.assertEqual(pay["days_left"], 0)
        self.assertIn("末次缴费 2026-02-28", result["report_html"])

    def test_expiry_within_365_days_inclusive(self):
        result = po.generate(
            "医疗险保额200万年缴800元交1年保障1年2026年12月21日投保",
            "annual", today=TODAY)
        expiry = [r for r in result["reminders"] if r["type"] == "到期"][0]
        self.assertEqual(expiry["date"], "2027-12-21")
        self.assertEqual(expiry["days_left"], 365)
        self.assertIn("一年内到期", expiry["note"])

    def test_month_day_payment_and_missing_dates(self):
        result = po.generate(
            "重疾险保额50万年缴6000元交20年保障终身每年3月5日缴费，"
            "意外险保额20万年缴200元",
            "annual", today=TODAY)
        pays = [r for r in result["reminders"] if r["type"] == "缴费"]
        self.assertEqual(pays[0]["date"], "2027-03-05")  # 今年 3 月 5 日已过，顺延明年
        self.assertTrue(any(r["date"] == "" and "未计入" in r["note"] for r in pays))
        self.assertIn("到期 / 缴费提醒清单", result["report_html"])

    def test_invalid_date_not_counted(self):
        p = po.parse_policies("重疾险保额50万年缴6000元2026年2月30日投保")[0]
        self.assertEqual(p["start_date"], "")
        self.assertTrue(any("无效" in n for n in p["notes"]))


if __name__ == "__main__":
    unittest.main()
