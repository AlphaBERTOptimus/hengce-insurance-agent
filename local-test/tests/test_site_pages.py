"""去 AI 感改造回归：多页路由、统一导航、真实照片与图注、无 AI 生成图。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PAGES = ["index.html", "pricing.html", "gap.html", "gap-guide.html"]
PHOTOS = {
    "photo-meeting-advisor.webp": "RDNE Stock project / Pexels",
    "photo-family-home.webp": "ShotPot / Pexels",
    "photo-advisor-talk.webp": "Kampus Production / Pexels",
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

    def test_streaming_demo(self):
        text = read("index.html")
        for marker in ["stream-wrap", "stream-feed", "stream-view", "msg-agent",
                       "msg-user", "msg-broker", "msg-report", "msg-chips",
                       "stream-line", "data-goto", "demo-toggle",
                       "prefers-reduced-motion", "IntersectionObserver",
                       "智能体怎么工作", "提问、生成、讲解，一条链",
                       "122万元", "45万元", "77万元", "待核实", "虚构示例"]:
            self.assertIn(marker, text, marker)
        self.assertNotIn("demo-step", text)
        css = read("zhiquan.css")
        for marker in [".stream-phone", ".stream-feed.anim", "@media (prefers-reduced-motion: reduce)"]:
            self.assertIn(marker, css, marker)

    def test_faq_full_width_two_columns(self):
        text = read("index.html")
        self.assertIn("faq-grid", text)
        self.assertNotIn("wrap narrow", text)
        css = read("zhiquan.css")
        self.assertIn(".faq-grid { display: grid; grid-template-columns: 1fr 1fr;", css)
        self.assertIn(".questions { display: grid; grid-template-columns: repeat(3, 1fr);", css)

    def test_old_desk_photo_removed(self):
        self.assertFalse((WEB / "media" / "photo-desk-report.webp").exists())
        for name in PAGES:
            self.assertNotIn("photo-desk-report", read(name))
            self.assertNotIn("Mikhail Nilov", read(name))

    def test_nav_and_cta_not_duplicated(self):
        # 导航只留「示例报告」看样子，右侧主按钮是行动型「免费开始分析」
        for name in PAGES:
            text = read(name)
            self.assertIn('href="/gap/workbench">免费开始分析<', text, name)
            self.assertNotIn("体验示例", text, name)
            self.assertNotIn("样例报告", text, name)
            self.assertNotIn("体验虚构家庭", text, name)

    def test_new_gap_ring_logo(self):
        # 缺口环标记：米白环 + 金色缺口段，全站资产同源，旧太阳标记清零
        mark = (WEB / "brand" / "logo-mark.svg").read_text(encoding="utf-8")
        self.assertIn("#c9a45c", mark)
        self.assertIn("#f4f1ea", mark)
        self.assertNotIn("<line", mark)
        for name in ["logo.png", "logo-mark-512.png", "logo-mark-32.png",
                     "apple-touch-icon.png", "favicon.ico", "logo-horizontal.svg",
                     "logo-horizontal-on-dark.svg"]:
            self.assertTrue((WEB / "brand" / name).is_file(), name)
        self.assertIn("缺口环", (WEB / "brand" / "README.md").read_text(encoding="utf-8"))

    def test_login_page_compact_and_consistent(self):
        text = (WEB / "login.html").read_text(encoding="utf-8")
        for marker in ["智能体提问采集", "算清家庭保障缺口", "注册送 1 份报告额度",
                       "条款问答每天 5 次（免费库 30 款）",
                       "试运行期间，系统重启后可能清空，请勿填证件号、银行卡。",
                       "/brand/logo-horizontal-on-dark.svg"]:
            self.assertIn(marker, text, marker)
        for gone in ["注册账号", "查看条款资料", "每天 30 次"]:
            self.assertNotIn(gone, text, gone)

    def test_boundary_section_plain_language(self):
        text = read("gap.html")
        for marker in ["boundary-list", "boundary-cta", "本页是虚构案例",
                       "医疗和意外只核对有没有保障", "要经纪人审核",
                       "不构成投保建议", 'id="gap-leave"']:
            self.assertIn(marker, text, marker)
        for name in PAGES + ["gap-data.html"]:
            body = read(name)
            self.assertNotIn("保险库", body, name)
            self.assertNotIn("防篡改", body, name)
        self.assertNotIn("防篡改", (WEB / "gap.js").read_text(encoding="utf-8"))

    def test_no_internal_dev_language_on_user_pages(self):
        for name in PAGES + ["gap-data.html", "login.html", "library.html"]:
            body = read(name)
            for word in ["本版", "窄屏", "横屏", "不嵌入", "防篡改", "保险库", "演示验证版"]:
                self.assertNotIn(word, body, f"{word} in {name}")
        guide = read("gap-guide.html")
        self.assertIn("手机上也能用", guide)
        self.assertIn("导入时先检查文件", guide)

    def test_cache_busting_and_no_banned_terms(self):
        for name in PAGES:
            text = read(name)
            self.assertIn("zhiquan.css?v=20261220b", text, name)
            for banned in ["工小财", "工商银行"]:
                self.assertNotIn(banned, text, f"{banned} in {name}")


if __name__ == "__main__":
    unittest.main()
