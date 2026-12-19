"""去 AI 感改造回归：多页路由、统一导航、真实照片与图注、无 AI 生成图。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PAGES = ["index.html", "pricing.html", "gap.html", "gap-guide.html"]
PHOTOS = {
    "photo-meeting-advisor.webp": "RDNE Stock project / Pexels",
    "photo-family-home.webp": "ShotPot / Pexels",
    "photo-desk-report.webp": "Mikhail Nilov / Pexels",
}


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


class SitePages(unittest.TestCase):
    def test_pricing_route_and_sitemap(self):
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('if path == "/pricing":', server)
        self.assertIn('self.page("pricing.html")', server)
        self.assertIn('"/pricing"', server.split("urls = [")[1].split("]")[0])

    def test_unified_nav_all_pages(self):
        for name in PAGES:
            text = read(name)
            for href, label in [("/", "首页"), ("/gap#report", "示例报告"),
                                ("/gap/guide", "测算方法"), ("/pricing", "定价"),
                                ("/login", "登录"), ("/register", "注册")]:
                self.assertIn(f'href="{href}"', text, f"{name} missing {href}")
                self.assertIn(label, text, f"{name} missing {label}")
            self.assertIn('aria-current="page"', text, f"{name} nav not highlighting")

    def test_real_photos_exist_with_credit(self):
        for filename, credit in PHOTOS.items():
            path = WEB / "media" / filename
            self.assertTrue(path.is_file(), filename)
            self.assertGreater(path.stat().st_size, 20000, filename)
            self.assertEqual(path.read_bytes()[:4], b"RIFF", filename)
            joined = "".join(read(p) for p in PAGES)
            self.assertIn(filename, joined)
            self.assertIn(f"照片来源：{credit}", joined)

    def test_no_ai_generated_hero_images(self):
        for gone in ["hero-gap.jpg", "hero-boardroom.jpg", "hero-boardroom.webp",
                     "hero-boardroom-source.jpg", "report-demo.png"]:
            self.assertFalse((WEB / "media" / gone).exists(), gone)
        for name in PAGES:
            text = read(name)
            self.assertNotIn("hero-gap", text)
            self.assertNotIn("hero-boardroom", text)
            self.assertNotIn("插画", text)

    def test_homepage_structure(self):
        text = read("index.html")
        for marker in ["hero-center", "browser", "data-strip", "969", "97,016",
                       "demo-dark", "demo-toggle", "price-summary", 'id="faq"',
                       "cta-dark", 'id="pricing"', 'id="read"', 'id="change"',
                       "77万元", "不构成投保建议", "不推荐产品"]:
            self.assertIn(marker, text, marker)
        # 首页只留定价摘要，完整四档在定价页
        self.assertNotIn("__PRICING_CARDS__", text)
        self.assertIn("__PRICING_CARDS__", read("pricing.html"))

    def test_pricing_page_complete(self):
        text = read("pricing.html")
        for marker in ["compare-table", "退款口径", "14 天", "¥1,999", "¥39"]:
            self.assertIn(marker, text, marker)

    def test_method_page_content(self):
        text = read("gap-guide.html")
        for marker in ["三种口径", "双十原则", "生命价值法", "合规边界", "待核实"]:
            self.assertIn(marker, text, marker)

    def test_cache_busting_and_no_banned_terms(self):
        for name in PAGES:
            text = read(name)
            self.assertIn("zhiquan.css?v=20261220", text, name)
            for banned in ["工小财", "工商银行"]:
                self.assertNotIn(banned, text, f"{banned} in {name}")


if __name__ == "__main__":
    unittest.main()
