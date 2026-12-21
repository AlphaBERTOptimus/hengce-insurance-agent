"""销售支持话术库用例：各类命中、审核 clean、禁词不出现、AI 标识。

python3 -m unittest tests.test_sales_script（在 local-test 目录下）
覆盖：11 类异议 + 报告讲解 / 面谈开场 / 朋友圈文案 / 异议预演 /
通用框架兜底的关键词选类与优先级；全部文案过 consumer_review 规则
审核无命中；推荐 / 收益承诺 / 赔付承诺等违规表述在输出中零出现
（否定语境也不写）；朋友圈文案不涉及具体产品；确定性输出。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core import consumer_review as cr  # noqa: E402
from hengce_core import sales_script as ss  # noqa: E402

# 每类一个代表问法，kind -> question。新增模板时同步加一行，
# test_all_kinds_covered 会校验与 available_kinds() 一致。
SAMPLES = {
    "objection_price": "客户说保费太贵了，怎么回？",
    "objection_social_insurance": "客户说已经有社保了，怎么跟他说？",
    "objection_think": "客户说再想想、考虑一下，怎么跟进？",
    "objection_claims_fear": "客户怕理赔难、到时候赔不了，怎么答？",
    "objection_family": "客户说家人不同意，老婆反对，怎么处理？",
    "objection_low_return": "客户觉得收益低，不如存银行，怎么回？",
    "objection_already_insured": "客户说已经买了保险、保障够了，怎么聊？",
    "objection_young_healthy": "客户说自己年轻身体好，用不上，怎么说？",
    "objection_trust": "客户说保险都是骗人的、不靠谱，怎么应对？",
    "objection_long_term": "客户嫌交费期太长，怕中途要用钱退保亏，怎么答？",
    "objection_exclusions": "客户说条款看不懂、免责太多，怎么讲？",
    "report_explain": "给我一份保障报告讲解讲稿",
    "meeting_opening": "第一次见客户，面谈开场白怎么说？",
    "moments_copy": "写一条朋友圈文案讲讲医保和商业保险的区别",
    "objection_rehearsal": "帮我做异议预演，客户可能问什么？",
    "general_meeting": "客户约了明天见面，我该怎么聊？",
}

# 输出中零出现的违规表述（与 consumer_review 词表同口径，含否定语境）。
BANNED = (
    "推荐", "保证收益", "保证回报", "保本保息", "稳赚", "保证赔付", "一定赔",
    "肯定赔", "必赔", "包赔", "零风险", "无风险", "闭眼买", "值得买",
    "不买后悔", "错过后悔", "限时抢购", "最适合", "适合你", "适合您",
    "划算", "首选", "最佳", "最优", "最好", "更好", "收益最高", "最高收益",
    "性价比最高", "行业第一", "全市场第一", "市场第一", "销量第一",
)


def output_text(result: dict) -> str:
    return "\n".join([result["title"], result["script"], *result["dont_say"]])


class TestRouting(unittest.TestCase):
    def test_all_kinds_covered(self):
        self.assertEqual(set(SAMPLES), set(ss.available_kinds()))

    def test_at_least_eight_objection_kinds(self):
        objections = [k for k in ss.available_kinds()
                      if k.startswith("objection_") and k != "objection_rehearsal"]
        self.assertGreaterEqual(len(objections), 8)

    def test_each_sample_hits_its_kind(self):
        for kind, question in SAMPLES.items():
            with self.subTest(kind=kind):
                result = ss.generate(question)
                self.assertEqual(result["kind"], kind)
                self.assertTrue(result["title"])
                self.assertGreater(len(result["script"]), 80)
                self.assertIsInstance(result["dont_say"], list)
                self.assertGreaterEqual(len(result["dont_say"]), 3)
                self.assertTrue(all(isinstance(x, str) and x for x in result["dont_say"]))

    def test_synonyms_hit_same_kind(self):
        cases = {
            "预算不够，承担不起怎么办": "objection_price",
            "客户有职工医保了": "objection_social_insurance",
            "客户说过段时间再说": "objection_think",
            "客户担心拒赔": "objection_claims_fear",
            "要跟老婆商量一下": "objection_family",
            "回报太低了": "objection_low_return",
            "单位有团险": "objection_already_insured",
            "觉得没必要买": "objection_young_healthy",
            "怕保险公司倒闭": "objection_trust",
            "钱锁定太久拿不出来": "objection_long_term",
            "等待期太长了": "objection_exclusions",
            "报告怎么讲才听得懂": "report_explain",
            "邀约话术怎么写": "meeting_opening",
            "写条社群文案": "moments_copy",
            "模拟问答演练一下": "objection_rehearsal",
        }
        for question, kind in cases.items():
            with self.subTest(question=question):
                self.assertEqual(ss.generate(question)["kind"], kind)

    def test_priority_rehearsal_and_moments_win(self):
        # 预演 / 朋友圈是交付形态，压过问句里提到的具体异议。
        self.assertEqual(ss.generate("异议预演：客户嫌太贵怎么办")["kind"],
                         "objection_rehearsal")
        self.assertEqual(ss.generate("朋友圈文案讲讲有社保还要不要买保险")["kind"],
                         "moments_copy")

    def test_priority_objection_over_report_and_opening(self):
        # 具体异议压过报告 / 开场：「报告讲解时客户嫌太贵」要的是异议答法。
        self.assertEqual(ss.generate("报告讲解时客户嫌太贵怎么答")["kind"],
                         "objection_price")
        self.assertEqual(ss.generate("面谈开场后客户说家人不同意")["kind"],
                         "objection_family")

    def test_generic_objection_goes_to_rehearsal(self):
        self.assertEqual(ss.generate("异议处理话术给我一份")["kind"],
                         "objection_rehearsal")

    def test_fallback_general_framework(self):
        for question in ("", "   ", "你好", "明天天气怎么样", "帮我看看这个"):
            with self.subTest(question=question):
                result = ss.generate(question)
                self.assertEqual(result["kind"], "general_meeting")
                self.assertIn("通用面谈框架", result["title"])

    def test_deterministic(self):
        question = SAMPLES["objection_price"]
        self.assertEqual(ss.generate(question), ss.generate(question))


class TestCompliance(unittest.TestCase):
    def test_review_clean_for_all_kinds(self):
        for kind, question in SAMPLES.items():
            with self.subTest(kind=kind):
                result = ss.generate(question)
                self.assertEqual(result["review_findings"], [])
                # 独立复扫：不依赖模块自报，全部文案过规则审核须 clean 且 ok。
                review = cr.review(output_text(result))
                self.assertTrue(review["clean"], review["findings"])
                self.assertTrue(review["ok"])

    def test_banned_terms_absent_from_output(self):
        for kind, question in SAMPLES.items():
            text = output_text(ss.generate(question))
            for term in BANNED:
                with self.subTest(kind=kind, term=term):
                    self.assertNotIn(term, text)

    def test_ai_label_present(self):
        for question in SAMPLES.values():
            result = ss.generate(question)
            self.assertEqual(result["ai_label"], cr.AI_LABEL)
            self.assertIn("AI", result["ai_label"])

    def test_moments_copy_no_specific_product(self):
        result = ss.generate(SAMPLES["moments_copy"])
        self.assertIn("不涉及具体产品", result["title"])
        self.assertGreaterEqual(result["script"].count("文案"), 3)
        # 禁说提醒明确挡住具体产品名 / 保费数字 / 投保链接。
        self.assertTrue(any("具体产品名称" in x for x in result["dont_say"]))
        for term in ("推荐", "投保链接"):
            self.assertNotIn(term, result["script"])

    def test_rehearsal_has_questions_and_compliant_answers(self):
        result = ss.generate(SAMPLES["objection_rehearsal"])
        self.assertGreaterEqual(result["script"].count("客户问"), 5)
        self.assertGreaterEqual(result["script"].count("合规答法"), 5)

    def test_dont_say_covers_claims_and_return_promises(self):
        # 每类都带共用禁说：赔付与收益不作确定性表述。
        for question in SAMPLES.values():
            dont_say = ss.generate(question)["dont_say"]
            self.assertTrue(any("赔付结果作确定性表述" in x for x in dont_say))
            self.assertTrue(any("收益或领取金额作确定性表述" in x for x in dont_say))


if __name__ == "__main__":
    unittest.main()
