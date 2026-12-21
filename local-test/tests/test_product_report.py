"""第一批报告计算防错用例（清单第 5 产品对比 / 8 单位四舍五入 / 13 版本有效性 / 14 小数截断）。

python3 -m pytest tests/test_product_report.py
覆盖：同类均值复算、覆盖率、差异计算、缺失明示、2/3 款边界、1/4 款拒绝、
benefit 不同条件不可横比、百分比四舍五入同源、审核层拦截、AI 标识、
免责标红、信托待核实、停售标注、时间轴抽取。
"""
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import consumer_review as cr  # noqa: E402
from hengce_core import product_report as pr  # noqa: E402

SCHEMA = """
CREATE TABLE products(product_id TEXT PRIMARY KEY, insurer TEXT, product_name TEXT,
  category TEXT, sales_status TEXT, filing_no TEXT, clause_url TEXT, manual_url TEXT,
  updated_at TEXT, exclusion_status TEXT, ratio_status TEXT, kb_status TEXT, is_test INTEGER);
CREATE TABLE passages(id INTEGER PRIMARY KEY, product_id TEXT, doctype TEXT, section TEXT,
  body TEXT, field TEXT, is_field INTEGER);
"""


def make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    products = [
        # pid, 公司, 产品名, 险种, 状态, 备案, 更新, 免责状态, 比例状态, 入库, 测试
        ("A", "甲人寿", "甲人寿安康重大疾病保险", "重疾", "在售（官网在售栏目核对）",
         "甲人寿[2025]疾病保险001号", "2026-12-20", "已入库", "已入库", "已入库", 0),
        ("B", "乙人寿", "乙人寿守护重大疾病保险", "重疾", "停售（2026-01-01 起停售）",
         "乙人寿[2023]疾病保险002号", "2026-12-19", "已入库", "要点文件未提取到", "已入库", 0),
        ("C", "丙人寿", "丙人寿无忧重大疾病保险", "重疾", "在售（官网在售栏目核对）",
         "丙人寿[2024]疾病保险003号", "2026-12-18", "未入库", "已入库", "已入库", 0),
        ("D", "丁人寿", "丁人寿百万医疗保险", "医疗", "在售", "丁人寿[2025]医疗保险001号",
         "2026-12-20", "已入库", "已入库", "已入库", 0),
        ("E", "戊人寿", "戊人寿测试重大疾病保险", "重疾", "在售", "戊人寿[2025]疾病保险009号",
         "2026-12-20", "已入库", "已入库", "已入库", 1),  # 测试产品不进同类均值
        ("F", "己人寿", "己人寿某保险", "", "", "", "", "未入库", "未入库", "已入库", 0),
    ]
    conn.executemany(
        "INSERT INTO products VALUES (?,?,?,?,?,?,'https://example.com/clause.pdf',"
        "'https://example.com/manual.pdf',?,?,?,?,?)",
        [(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9], p[10]) for p in products])
    passages = []
    # A：共 10 段（免责要点 2、比例要点 1、含等待期/犹豫期的正文段）
    passages += [("A", "产品说明书", "责任免除", "因下列情形之一，我们不承担保险责任：故意犯罪。", "责任免除", 1),
                 ("A", "产品说明书", "责任免除", "酒后驾驶导致疾病的，我们不承担保险责任。", "责任免除", 1),
                 ("A", "产品说明书", "给付比例", "轻症疾病保险金按基本保险金额的 30% 给付。", "给付比例", 1),
                 ("A", "保险条款", "等待期", "本合同等待期为合同生效之日起 90 天。", "", 0),
                 ("A", "保险条款", "犹豫期", "投保人签收合同后 15 天内为犹豫期。", "", 0)]
    passages += [("A", "保险条款", "保险责任", f"保障责任段落 {i}。", "", 0) for i in range(5)]
    # B：共 6 段（免责要点 1、比例要点 0）
    passages += [("B", "产品说明书", "责任免除", "遗传性疾病，我们不承担保险责任。", "责任免除", 1),
                 ("B", "保险条款", "宽限期", "交费宽限期为 60 天。", "", 0)]
    passages += [("B", "保险条款", "保险责任", f"保障责任段落 {i}。", "", 0) for i in range(4)]
    # C：共 4 段（免责要点 0、比例要点 2）
    passages += [("C", "产品说明书", "给付比例", "中症疾病保险金按基本保险金额的 50% 给付。", "给付比例", 1),
                 ("C", "产品说明书", "给付比例", "重症疾病保险金按基本保险金额的 100% 给付。", "给付比例", 1)]
    passages += [("C", "保险条款", "保险责任", f"保障责任段落 {i}。", "", 0) for i in range(2)]
    # D（医疗，不进重疾同类）/ E（测试，不进均值）：段数故意拉大，混入即露馅
    passages += [("D", "保险条款", "保险责任", "医疗段落。", "", 0)] * 100
    passages += [("E", "保险条款", "保险责任", "测试段落。", "", 0)] * 100
    conn.executemany(
        "INSERT INTO passages(product_id,doctype,section,body,field,is_field) VALUES (?,?,?,?,?,?)",
        passages)
    conn.commit()
    return conn


def benefit(age=40, gender="男", pay=10, irr5=1.23, irr10=2.34):
    return {"condition": {"age": age, "gender": gender, "pay_years": pay},
            "condition_text": f"{age} 周岁 · {gender} · 年交 {pay} 年",
            "points": [{"year": 5, "irr": irr5, "gold": 0.9, "cash_value": 9000, "cum_premium": 10000},
                       {"year": 10, "irr": irr10, "gold": 1.1, "cash_value": 22000, "cum_premium": 20000}],
            "breakeven_year": 10, "source": {}}


class CategoryMath(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()

    def test_category_mean_recomputed_from_rows(self):
        stats = pr.category_stats(self.conn, "重疾")
        # 同类只算 A/B/C：D 是医疗、E 是测试产品，都不进均值
        self.assertEqual((stats["product_count"], stats["insurer_count"]), (3, 3))
        self.assertEqual(stats["avg_passages"], 6.7)          # (10+6+4)/3=6.66…→6.7
        self.assertEqual(stats["avg_exclusion_items"], 1.0)   # (2+1+0)/3
        self.assertEqual(stats["avg_ratio_items"], 1.0)       # (1+0+2)/3

    def test_coverage_rate_and_half_up_rounding(self):
        stats = pr.category_stats(self.conn, "重疾")
        self.assertEqual(stats["exclusion_coverage_pct"], 66.7)   # 2/3
        self.assertEqual(stats["ratio_coverage_pct"], 66.7)
        self.assertEqual(pr.pct(1, 16), 6.3)        # 6.25 四舍五入进位，不是银行家舍入 6.2
        self.assertEqual(pr.round_half_up(2.5, 0), 3)
        self.assertEqual(pr.round_half_up("20.95", 1), 21.0)  # 不用 int 截断
        self.assertIsNone(pr.pct(1, 0))             # 分母为 0 不冒充 0%
        self.assertIsNone(pr.pct(None, 3))

    def test_detail_diff_uses_same_source_numbers(self):
        report = pr.detail_report(self.conn, "A")
        self.assertEqual(report.data["passage_count"], 10)
        self.assertIn("+3.3 段", report)            # 10 - 6.7（展示均值），同源可复算
        self.assertGreaterEqual(report.count("66.7%"), 2)   # 图表与表格同一覆盖率
        self.assertGreaterEqual(report.count("100.0%"), 2)  # KPI 与环图同一覆盖率

    def test_compare_diff_calculation(self):
        report = pr.compare_report(self.conn, ["A", "B", "C"])
        self.assertIn("条款段数分别为 10、6、4 段，相差 6 段", report)
        self.assertIn("责任免除要点条数分别为 2、1、0 条，相差 2 条", report)
        self.assertIn('class="diff"', report)       # 差异行高亮


class MissingAndBoundaries(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()

    def test_missing_data_is_stated_not_guessed(self):
        report = pr.detail_report(self.conn, "F")
        self.assertIn("同类均值对比未计入", report)
        self.assertIn("险种字段为空", report)
        self.assertIn("未提取到，以条款原文为准", report)   # 要点 / 时间轴缺失
        self.assertIn("在售状态未标注", report)
        self.assertIn("利益演示数据未计入", report)
        self.assertIsNone(report.data["category_stats"])

    def test_timeline_extracts_original_snippet(self):
        report = pr.detail_report(self.conn, "A")
        self.assertIn("等待期为合同生效之日起 90 天", report)
        self.assertIn("2025 年", report)                       # 备案年份
        self.assertIn("保证续保", report)
        self.assertIn("未提取到，以条款原文为准", report)      # 保证续保抽不到明示

    def test_compare_two_and_three_ok(self):
        self.assertIn("产品对比报告", pr.compare_report(self.conn, ["A", "B"]))
        self.assertIn("产品对比报告", pr.compare_report(self.conn, ["A", "B", "C"]))

    def test_compare_one_and_four_rejected(self):
        with self.assertRaises(ValueError):
            pr.compare_report(self.conn, ["A"])
        with self.assertRaises(ValueError):
            pr.compare_report(self.conn, ["A", "B", "C", "D"])
        with self.assertRaises(ValueError):
            pr.compare_report(self.conn, ["A", "A"])   # 去重后只剩 1 款

    def test_unknown_product_rejected(self):
        with self.assertRaises(ValueError):
            pr.detail_report(self.conn, "NOPE")


class BenefitCompareRules(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()

    def test_different_condition_not_comparable(self):
        report = pr.compare_report(
            self.conn, ["A", "B"],
            benefit_summaries={"A": benefit(age=40, irr5=9.99), "B": benefit(age=30, irr5=8.88)})
        self.assertFalse(report.data["benefit_comparable"])
        self.assertIn("不可横比", report)
        self.assertNotIn("9.99", report)   # 条件不同不并排展示收益率数字
        self.assertNotIn("8.88", report)

    def test_partial_benefit_not_comparable(self):
        report = pr.compare_report(self.conn, ["A", "B"],
                                   benefit_summaries={"A": benefit(), "B": None})
        self.assertFalse(report.data["benefit_comparable"])
        self.assertIn("不可横比", report)
        self.assertNotIn("1.23", report)

    def test_same_condition_comparable_with_missing_year_stated(self):
        b = benefit(irr5=1.11, irr10=2.22)
        b["points"] = b["points"][:1]      # B 缺第 10 年
        report = pr.compare_report(self.conn, ["A", "B"],
                                   benefit_summaries={"A": benefit(), "B": b})
        self.assertTrue(report.data["benefit_comparable"])
        self.assertIn("1.23%", report)
        self.assertIn("未计入", report)     # 缺失年度明示，不补数字


class ConsumerReviewLayer(unittest.TestCase):
    def test_review_intercepts_violating_terms(self):
        result = cr.review("这款最好，强烈推荐购买，保证收益，稳赚不赔，必赔，全市场第一。")
        self.assertFalse(result["clean"])
        self.assertTrue(result["ok"])                       # 修订后可发布
        terms = {f["term"] for f in result["findings"]}
        self.assertTrue({"最好", "保证收益", "稳赚不赔", "必赔", "全市场第一"} <= terms)
        for term in ("最好", "保证收益", "稳赚", "必赔"):
            self.assertNotIn(term, result["revised"])

    def test_negation_is_not_a_violation(self):
        result = cr.review("本报告不推荐任何产品，不保证收益，不构成投保建议。")
        self.assertTrue(result["clean"])
        self.assertEqual(result["findings"], [])

    def test_long_quote_rewritten_not_deleted(self):
        quote = "条款原文摘录：" + "保险责任的约定以合同载明为准，" * 12 + "本产品收益最高。"
        result = cr.review(quote)
        self.assertIn("保险责任的约定", result["revised"])   # 原文保留
        self.assertNotIn("收益最高", result["revised"])
        self.assertEqual(result["findings"][0]["action"], "改中性表述")

    def test_model_callable_injection_and_failure(self):
        seen = cr.review("中性文本。", model=lambda text: [{"term": "中性", "sentence": text}])
        self.assertEqual(seen["findings"][0]["source"], "model")
        def boom(text):
            raise RuntimeError("model down")
        failed = cr.review("中性文本。", model=boom)
        self.assertFalse(failed["ok"])                      # 模型层故障不放行

    def test_report_passes_review_and_records_findings(self):
        conn = make_conn()
        groups = {"责任免除": [{"text": "这款产品最好，必赔。", "source": "甲人寿说明书", "url": ""}],
                  "给付比例": []}
        report = pr.detail_report(conn, "A", field_groups=groups)
        self.assertTrue(report.review["ok"])
        self.assertTrue(report.review["findings"])          # 审核记录可查
        self.assertNotIn("必赔", report)
        self.assertIn("本报告只整理条款事实，不推荐产品", report)
        self.assertNotIn("消费者保护审核记录", report)


class ReportContent(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()

    def test_ai_label_and_disclaimer_present(self):
        for report in (pr.detail_report(self.conn, "A"),
                       pr.compare_report(self.conn, ["A", "B"])):
            self.assertIn(cr.AI_LABEL, report)
            self.assertIn("不构成投保建议", report)
            self.assertIn("数据更新日期", report)
            self.assertNotIn("http://", report.replace("https://example.com", ""))  # 无外部资源
            self.assertNotIn("<script", report)

    def test_exclusion_red_marked(self):
        report = pr.detail_report(self.conn, "A")
        self.assertIn('class="excl"', report)
        self.assertIn("责任免除 · 不赔情形", report)
        self.assertIn("故意犯罪", report)
        self.assertIn('class="ratio"', report)

    def test_trust_fields_pending_verification(self):
        for report in (pr.detail_report(self.conn, "A"),
                       pr.compare_report(self.conn, ["A", "B"])):
            self.assertIn("保险金信托", report)
            self.assertIn("待核实（库内无数据，未计入）", report)

    def test_stopped_product_marked(self):
        detail = pr.detail_report(self.conn, "B")
        self.assertIn("停售标注", detail)
        compare = pr.compare_report(self.conn, ["A", "B"])
        self.assertIn("带停售标注", compare)

    def test_field_groups_param_overrides_db(self):
        groups = {"责任免除": [{"text": "外部传入的免责要点。", "source": "出处", "url": ""}],
                  "给付比例": [{"text": "外部传入的比例要点。", "source": "出处", "url": ""},
                               {"text": "第二条比例要点。", "source": "出处", "url": ""}]}
        report = pr.detail_report(self.conn, "A", field_groups=groups)
        self.assertEqual(report.data["exclusion_count"], 1)
        self.assertEqual(report.data["ratio_count"], 2)
        self.assertIn("外部传入的免责要点", report)


if __name__ == "__main__":
    unittest.main()
