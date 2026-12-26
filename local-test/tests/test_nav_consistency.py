"""去 AI 感收尾一致性回归：全站公开页统一导航、旧话术清零、文案与门控一致。

背景：新版只改了首页/定价/示例报告/测算方法，其余公开页还是旧导航与旧话术，
点过去像两个站。本测试锁定统一后的口径，防止再漂移。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

# 公开页 -> 导航里应高亮的 href（不在导航里的页面不高亮，如机构/隐私/找回密码）
NAV_PAGES = {
    "index.html": "/",
    "gap.html": "/examples",
    "gap-guide.html": "/gap/guide",
    "pricing.html": "/pricing",
    "library.html": "/library",
    "insurers.html": "/insurers",
    "gap-workbench.html": None,
    "gap-data.html": None,
    "institutions.html": None,
    "privacy.html": None,
    "terms.html": None,
    "refund.html": None,
    "forgot.html": None,
}
EXPECTED_NAV = [
    ("/", "首页"),
    ("/examples", "示例报告"),
    ("/gap/guide", "测算方法"),
    ("/pricing", "定价"),
    ("/library", "条款"),
    ("/insurers", "支持的保险公司"),
    ("/login", "登录"),
    ("/register", "注册"),
]


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


def nav_anchors(text):
    block = re.search(r'<nav id="site-nav">(.*?)</nav>', text, re.S)
    assert block, "missing site-nav"
    anchors = []
    for attrs, label in re.findall(r"<a ([^>]*)>([^<]+)</a>", block.group(1)):
        href = re.search(r'href="([^"]+)"', attrs).group(1)
        anchors.append((href, label.strip(), 'aria-current="page"' in attrs))
    return anchors


class NavConsistency(unittest.TestCase):
    def test_all_public_pages_share_new_nav(self):
        for name, current in NAV_PAGES.items():
            anchors = nav_anchors(read(name))
            self.assertEqual([(h, label) for h, label, _ in anchors], EXPECTED_NAV, name)
            highlighted = [h for h, _, on in anchors if on]
            self.assertEqual(highlighted, [current] if current else [], name)

    def test_library_nav_label_is_clause_only(self):
        # 用户拍板：导航只用「条款」两字，英文 Clause；解释性正文可保留全称说清
        for path in WEB.glob("*.html"):
            self.assertNotIn(">条款资料库</a>", path.read_text(encoding="utf-8"), path.name)
        library = read("library.html")
        self.assertIn("<title>条款 ·", library)
        self.assertIn('<p class="kicker">条款</p>', library)
        en = (WEB / "i18n" / "en.json").read_text(encoding="utf-8")
        self.assertIn('"Clause, private beta"', en)
        self.assertNotIn("Clause library", en)

    def test_no_old_labels_or_demo_wording(self):
        banned = ["家庭分析", "样例报告", "方法与数据", "演示验证版", "演示环境",
                  "演示期间", "个人演示", "资料库站点", "每天 30 次",
                  "微信扫码登录", "/#contact", "/library#pricing"]
        targets = list(WEB.glob("*.html")) + list((WEB / "i18n").glob("*.json"))
        targets.append(ROOT / "server.py")
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for phrase in banned:
                self.assertNotIn(phrase, text, f"{phrase} still in {path.name}")

    def test_login_quota_matches_gate(self):
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        free_daily = int(re.search(r"^FREE_DAILY = (\d+)", server, re.M).group(1))
        login = read("login.html")  # /register 与 /login 同页
        self.assertIn(f"每天 {free_daily} 次", login)
        self.assertIn("全市场 86 家 / 3,545 款", login)
        self.assertNotIn("30 次", login)
        # 定价页免费档与门控同一口径
        self.assertIn(f"{free_daily} 次/天，全市场 86 家 / 3,545 款", read("pricing.html"))

    def test_library_has_no_duplicate_pricing_cards(self):
        library = read("library.html")
        self.assertNotIn("__PRICING_CARDS__", library)
        self.assertNotIn("price-card", library)
        self.assertIn('href="/pricing"', library)
        # 原有功能保留：示例问题、问答入口、预约表单
        self.assertIn("data-q=", library)
        self.assertIn("打开智能助理", library)
        self.assertIn('id="contact"', library)
        self.assertIn('id="book"', library)
        # 完整四档只在定价页
        self.assertIn("__PRICING_CARDS__", read("pricing.html"))

    def test_institutions_price_links_to_pricing(self):
        text = read("institutions.html")
        self.assertIn('完整价格见<a href="/pricing">定价页的机构版</a>', text)
        self.assertIn('href="/pricing">查看机构版价格', text)
        self.assertIn('href="/library#contact"', text)  # 联系开通仍走预约表单

    def test_forgot_contact_points_to_library_booking(self):
        forgot = read("forgot.html")
        self.assertIn('href="/library#contact"', forgot)
        self.assertNotIn("在首页", forgot)
        # 首页确实没有预约表单，条款页有
        self.assertNotIn('id="contact"', read("index.html"))
        self.assertIn('id="contact"', read("library.html"))

    def test_trial_notice_kept_in_plain_words(self):
        # 重启可能清空是真实情况，不能删掉隐瞒，只改大白话
        for name in ("login.html", "apply.html", "library.html"):
            text = read(name)
            self.assertIn("试运行期间", text, name)
            self.assertIn("重启后可能清空", text, name)
            self.assertIn("请勿填证件号、银行卡", text, name)
        guide = read("gap-guide.html")
        self.assertIn("试运行期间", guide)
        self.assertIn("重启后可能清空", guide)

    def test_compliance_wording_kept(self):
        for name in ("index.html", "pricing.html", "library.html", "login.html"):
            text = read(name)
            self.assertIn("不构成投保建议", text, name)
        for name in ("index.html", "pricing.html", "library.html"):
            self.assertIn("不推荐产品", read(name), name)


if __name__ == "__main__":
    unittest.main()
