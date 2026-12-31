"""新功能展示与入口：功能墙大卡、免登录示例、pricing 单列、工作台一句话 chips。"""
import unittest
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


class FeatureEntry(unittest.TestCase):
    def test_homepage_feature_wall_big_cards_first(self):
        text = read("index.html")
        wall = text.split('id="features"', 1)[1].split('id="insurers"', 1)[0]
        self.assertLess(wall.index("产品详情报告"), wall.index("产品对比报告"))
        self.assertLess(wall.index("产品对比报告"), wall.index("话术库"))
        self.assertEqual(wall.count("feature-big"), 2)
        for marker in ("/examples/product-detail", "/examples/product-compare",
                       "话术库", "保险金信托", "税优双额度测算", "保单整理 / 年检",
                       "生成自己的 ¥39/份", "注册送 1 份", "86 家 / 3,545 款", "/app?ask="):
            self.assertIn(marker, wall, marker)

    def test_pricing_lists_new_features_by_tier(self):
        cards = read("pricing-cards.html")
        for marker in ("产品详情报告（单列）", "产品对比报告（单列）", "话术库",
                       "保险金信托", "税优双额度测算", "保单整理 / 家庭保障年检",
                       "不存数据版", "免费范围说清", "/examples/product-detail"):
            self.assertIn(marker, cards, marker)
        pricing = read("pricing.html")
        for marker in ("<td>产品详情报告</td>", "<td>产品对比报告</td>",
                       "话术库 / 保险金信托 / 税优测算", "保单整理 / 家庭保障年检"):
            self.assertIn(marker, pricing, marker)

    def test_sample_and_library_entries(self):
        for name in ("gap.html", "library.html"):
            text = read(name)
            self.assertIn("/examples/product-detail", text, name)
            self.assertIn("/examples/product-compare", text, name)
            self.assertIn("/app?ask=", text, name)

    def test_workbench_one_sentence_entry(self):
        app = read("app.html")
        for marker in ('id="tab-ask"', 'id="ask-box"', 'id="ask-chips"', 'id="ask-p1"',
                       "/api/report/ask", "askPreview", "产品详情报告", "产品对比报告",
                       "客户说太贵了怎么回", "保险金信托门槛多少", "税优测算",
                       "保单整理", "params.get('ask')"):
            self.assertIn(marker, app, marker)

    def test_pro_monthly_first_annual_discount(self):
        cards = read("pricing-cards.html")
        self.assertIn('<p class="amt">¥249 <span>/月</span></p>', cards)
        self.assertIn("月付主推", cards)
        self.assertIn("年付优惠 ¥1,999/年（约 ¥167/月）", cards)
        self.assertNotIn("年付预付主推", cards)

    def test_server_sample_routes_and_pro_gate(self):
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/examples/product-detail"', server)
        self.assertIn('"/examples/product-compare"', server)
        self.assertIn("def sample_report", server)
        self.assertIn("完整示例 · 免登录", server)
        self.assertIn("一键生成你自己的报告", server)
        self.assertIn('mode in ("sales", "trust", "tax", "policy", "benefit")', server)
        self.assertIn('"/examples/product-detail", "/examples/product-compare"', server)  # sitemap
        # 对比示例两款都有给付比例要点（免费库内），内部词不露客户面
        self.assertIn('["HC-F30-01", "HC-F30-02"]', server)
        self.assertNotIn("看定价与门控", server)
        self.assertNotIn("门控：", read("index.html"))
        # 保单整理/年检只放专业版：定价对比表报告版列为 —
        self.assertIn("保单整理 / 家庭保障年检</td><td>—</td><td>—</td>", read("pricing.html"))

    def test_screenshot_fixes_and_institution_pricing(self):
        index = read("index.html")
        self.assertNotIn("30 秒主演示，每功能 15 秒", index)
        self.assertIn("report-detail-preview.png", index)
        self.assertIn("report-compare-preview.png", index)
        self.assertIn("insurer-badge", read("insurer-logos.js"))
        css = read("zhiquan.css")
        self.assertIn(".feature-card > .btn { margin-top:auto; }", css)
        for name in ("pricing-cards.html", "pricing.html", "institutions.html", "terms.html", "index.html"):
            text = read(name)
            self.assertNotIn("¥149/人", text, name)
            self.assertNotIn("¥119/人", text, name)
            self.assertNotIn("¥99/人", text, name)
        self.assertIn("3–9 人 ¥399/人/月", read("pricing-cards.html"))
        self.assertIn("10–29 人 ¥349/人/月", read("pricing-cards.html"))
        self.assertIn("30 人起 ¥299/人/月", read("pricing-cards.html"))
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn("report-compare-preview.png", server)
        self.assertIn("¥399/人/月", server)


if __name__ == "__main__":
    unittest.main()
