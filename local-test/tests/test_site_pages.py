"""去 AI 感改造回归：多页路由、统一导航、真实照片与图注、无 AI 生成图。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PAGES = ["index.html", "pricing.html", "gap.html", "gap-guide.html"]
# 全站 5 张照片（首页超宽幅 / 面谈 / 家庭 / 夫妻 / 定价信任位），源图长边均 ≥3077px，
# 编辑级选图：前景清晰背景虚化、窗光、暖色调，亚洲客户真实场景不摆拍。
PHOTOS = {
    "photo-hero-wide.webp": "Mikhail Nilov / Pexels",
    "photo-meeting-advisor.webp": "Mikhail Nilov / Pexels",
    "photo-family-home.webp": "ANTONI SHKRABA production / Pexels",
    "photo-advisor-talk.webp": "Alexander Suhorucov / Pexels",
    "photo-pricing-advisor.webp": "RDNE Stock project / Pexels",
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
            for href, label in [("/", "首页"), ("/examples", "示例报告"),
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

    def test_photos_not_reused_across_pages(self):
        # 每张人物照片全站只出现一次，首页与内页不重复
        joined = "".join(read(p) for p in PAGES)
        for filename in PHOTOS:
            self.assertEqual(joined.count(filename), 1, filename)
        self.assertNotIn("Kampus Production", joined)

    def test_photos_keep_native_aspect_ratio(self):
        # 四张交付图均为 3077x2051（3:2，源图长边≥5472 向下缩，2 倍高清不拉大），首页超宽幅 3077x1330，容器同比例不拉伸
        css = read("zhiquan.css")
        self.assertIn("aspect-ratio: 3 / 2; object-fit: cover; object-position: center;", css)
        self.assertNotIn("aspect-ratio: 14 / 9", css)
        self.assertNotIn("aspect-ratio: 4 / 3", css)
        gap_css = read("gap.css")
        self.assertIn(".intro .photo img { aspect-ratio: 3 / 2;", gap_css)
        self.assertNotIn(".intro .photo img { max-height:", gap_css)
        joined = "".join(read(p) for p in PAGES)
        self.assertEqual(joined.count('width="3077" height="2051"'), len(PHOTOS) - 1)
        self.assertEqual(joined.count('width="3077" height="1330"'), 1)
        self.assertIn("aspect-ratio: 3077 / 1330", css)
        # 示例报告与测算方法不再放照片，产品界面和结论当主角
        self.assertNotIn("photo-", read("gap.html"))
        self.assertNotIn("photo-", read("gap-guide.html"))

    def test_photo_sections_wide_like_hero(self):
        # 后面几张照片向首页宽屏靠：容器与 photo-band 同宽 2179，图占 7/12，左右不留空
        css = read("zhiquan.css")
        self.assertIn(".wrap.split-photo { max-width: 1538px; padding: 0 20px; grid-template-columns: minmax(320px, 5fr) 7fr; gap: 56px; }", css)
        self.assertIn(".wrap.split-photo-rev { grid-template-columns: 7fr minmax(320px, 5fr); }", css)
        self.assertIn(".split-photo .photo img { max-width: none; border-radius: 10px; }", css)
        self.assertIn(".wrap.split-photo, .wrap.split-photo-rev { grid-template-columns: 1fr;", css)
        self.assertEqual(read("index.html").count("split-photo"), 4)  # 3 处，其中 1 处 rev
        self.assertEqual(read("pricing.html").count("split-photo"), 1)

    def test_dark_section_buttons_light_text(self):
        # 深绿底按钮必须是浅字：选择器权重须压过 a.btn-ghost 的深色字
        css = read("zhiquan.css")
        self.assertIn("a.btn-light, button.btn-light { color: #f4f1ea;", css)
        self.assertIn("a.btn-light:hover", css)
        self.assertIn("a.btn-light:focus-visible", css)
        for name in PAGES:
            if "btn-light" in read(name):
                self.assertIn("cta-dark", read(name), name)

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
        for marker in ["hero-center", "browser", "data-strip", "3,545", "426,367",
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

    def test_nav_and_cta_not_duplicated(self):
        # 导航只留「示例报告」看样子，右侧主按钮是行动型「免费开始分析」
        for name in PAGES:
            text = read(name)
            self.assertIn('href="/gap/workbench">免费开始分析<', text, name)
            self.assertNotIn("体验示例", text, name)
            self.assertNotIn("样例报告", text, name)
            self.assertNotIn("体验虚构家庭", text, name)

    def test_original_sun_logo_everywhere(self):
        # 原版标志（主人设计）：「知」的口是金色半圆太阳+七道光线，全站只用这一版
        mark = (WEB / "brand" / "logo-mark.svg").read_text(encoding="utf-8")
        self.assertIn("#c9a45c", mark)
        self.assertIn("<line", mark)  # 七道圆头光线
        self.assertIn("A 108.0 108.0", mark)  # 金色半圆太阳
        for name in ["logo.png", "logo-mark-512.png", "logo-mark-32.png",
                     "apple-touch-icon.png", "favicon.ico", "logo-horizontal.svg",
                     "logo-horizontal-on-dark.svg"]:
            self.assertTrue((WEB / "brand" / name).is_file(), name)
        readme = (WEB / "brand" / "README.md").read_text(encoding="utf-8")
        self.assertIn("金色半圆太阳", readme)
        # 页眉统一走 brand.json 的原版 logo.png（带版本号防旧图缓存），
        # 登录页深底用同一图形的浅色字标版
        brand = (WEB / "brand.json").read_text(encoding="utf-8")
        self.assertIn("/brand/logo.png?v=", brand)
        for name in PAGES + ["library.html", "privacy.html", "terms.html",
                             "refund.html", "forgot.html", "gap-workbench.html",
                             "institutions.html", "org.html", "app.html"]:
            self.assertIn("__BRAND_LOGO__", read(name), name)
        self.assertIn("/brand/logo-horizontal-on-dark.svg?v=", read("login.html"))
        # favicon / OG 引用带版本号，避免浏览器留着上一版图标
        for name in PAGES + ["login.html"]:
            self.assertIn("/favicon.ico?v=", read(name), name)
        # 上一版试验图标不得再出现在任何用户页面与品牌文件里
        for path in list(WEB.glob("*.html")) + list(WEB.glob("*.js")) + \
                list((WEB / "brand").glob("*.svg")) + [WEB / "brand" / "README.md"]:
            self.assertNotIn("缺口环", path.read_text(encoding="utf-8"), str(path))

    def test_chat_header_and_message_form_layout(self):
        # 助手头部只留原版图标+「知全助手」，不再叠字标重复「知全」
        contact = (WEB / "gap-contact.js").read_text(encoding="utf-8")
        self.assertNotIn("logo-lockup", contact)
        self.assertIn('class="logo-mark" src="/brand/logo-mark-32.png?v=', contact)
        self.assertIn("<b>__BRAND_ASSISTANT__</b><span>自动回复</span>", contact)
        # 悬浮入口用圆形客服头像+「问知全」标签，不再拿太阳 logo 当联系按钮
        launcher = contact.split('id="gap-launcher"', 1)[1].split("</button>", 1)[0]
        self.assertIn('aria-label="联系知全客服，打开自动回复"', contact)
        self.assertIn('class="gap-launcher-avatar"', launcher)
        self.assertIn('class="gap-launcher-label">问知全</span>', launcher)
        self.assertNotIn("logo-mark", launcher)
        # 联系入口样式全站共享一份，住在 zhiquan.css；gap.css 不再重复定义，
        # 免得 gap 页同时加载两份 CSS 时互相覆盖、公开页又没有样式
        css = (WEB / "zhiquan.css").read_text(encoding="utf-8")
        gap_css = (WEB / "gap.css").read_text(encoding="utf-8")
        for gone in [".gap-launcher", ".gap-pop", ".gap-chat",
                     ".has-gap-contact", ".gap-captcha"]:
            self.assertNotIn(gone, gap_css, gone)
        # 组件依赖的变量在 zhiquan.css 自带（公开页不加载 gap.css）
        for var in ["--r-card: 4px;", "--r-control: 6px;", "--green-bg: #e7f3ec;"]:
            self.assertIn(var, css, var)
        # 留言发送按钮在公开页没有 gap.css 的 .primary 全局规则，自带深绿底
        self.assertIn(".gap-pop-card .primary { min-height: 44px;", css)
        self.assertIn("background: var(--pine); color: #fff;", css)
        # 移动端尺寸与安全区和 gap 页同一套
        self.assertIn("bottom: calc(12px + env(safe-area-inset-bottom)); height: 52px;", css)
        self.assertIn(".has-gap-contact { padding-bottom: 80px; }", css)
        # 留言表单：同意勾选同行左对齐、验证码一行对齐（防 label grid 盖掉 flex）
        for marker in [".gap-launcher { position: fixed; right: 20px;",
                       "height: 56px;", "border-radius: 999px;",
                       "background: var(--pine); color: #fff8e8;",
                       ".gap-launcher-avatar { width: 44px; height: 44px;",
                       "border-radius: 50%; background: #f4f1ea;",
                       ".gap-launcher:focus-visible { outline: 3px solid #c9a45c;",
                       ".gap-launcher { right: 12px;"]:
            self.assertIn(marker, css, marker)
        self.assertIn(".gap-pop-card label.gap-consent { display: flex;", css)
        self.assertIn('.gap-pop-card label.gap-consent input[type="checkbox"]', css)
        # 同意句一行放得下，不留「合作。」孤行；窄屏均衡换行防孤行
        self.assertIn("<span>联系方式仅用于回复留言与沟通试用</span>", contact)
        self.assertNotIn("我知道联系方式只用于回复这条留言和沟通试用合作", contact)
        self.assertIn("text-wrap: balance; }", css)
        self.assertIn("联系方式仅用于回复预约与沟通试用", read("library.html"))
        self.assertIn("text-wrap:balance", read("login.html"))
        self.assertIn(".gap-captcha-row { display: flex; align-items: center;", css)
        self.assertIn('class="gap-captcha-row"', contact)
        # 同类验证码行：资料库预约、找回密码
        # 聊天窗免责声明不得被 flex 压扁溢出窗外（「健康信息」突出来）：
        # 只有消息区可收缩，免责声明/气泡完整换行
        self.assertIn(".gap-chat > * { flex: none;", css)
        self.assertIn(".gap-log { flex: 1 1 120px; min-height: 0;", css)
        self.assertIn(".gap-disclaimer { margin: 8px 0 0; }", css)
        self.assertIn("overflow-wrap: anywhere; }", css)
        self.assertIn("请勿输入客户身份或健康信息", contact)
        self.assertIn('class="cap-row"', read("library.html"))
        self.assertIn(".cap-row { display: flex; align-items: center;",
                      (WEB / "zhiquan.css").read_text(encoding="utf-8"))

    def test_login_page_compact_and_consistent(self):
        text = (WEB / "login.html").read_text(encoding="utf-8")
        for marker in ["智能体提问采集", "算清家庭保障缺口", "注册送 1 份报告额度",
                       "条款问答每天 5 次（免费库 30 款）",
                       "试运行期间，系统重启后可能清空，请勿填证件号、银行卡。",
                       "/brand/logo-horizontal-on-dark.svg"]:
            self.assertIn(marker, text, marker)
        for gone in ["注册账号", "查看条款资料", "每天 30 次"]:
            self.assertNotIn(gone, text, gone)

    def test_login_side_panel_fixed_when_switching_tabs(self):
        # 切到注册表单变高时，左侧标题卖点不得被撑下去：
        # 左栏固定一屏高并 sticky 钉住，卖点在栏内 auto 边距居中，
        # 位置只跟窗口高度有关；移动端单列恢复静态高度
        text = (WEB / "login.html").read_text(encoding="utf-8")
        self.assertIn("position:sticky;top:0;align-self:start;"
                      "height:100vh;height:100dvh}", text)
        self.assertIn('<div class="pitch"><h1>智能体提问采集', text)
        self.assertIn(".side .pitch{margin-block:auto}", text)
        self.assertNotIn("flex-direction:column;justify-content:space-between}",
                         text)
        self.assertIn(".side{position:static;height:auto;", text)
        self.assertIn(".side .pitch{margin-block:0}", text)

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

    def test_demo_note_contrast_and_guide_stream_demos(self):
        css = read("zhiquan.css")
        # 深色演示区说明条：浅米底配深字，不得再浅字压浅底
        self.assertIn(".demo-dark .demo-note { color: var(--pine);", css)
        self.assertNotIn(".demo-note { color: #c9d2c8;", css)
        # 图注/辅助小字加深到可读（WCAG AA 左右）
        self.assertIn("--muted: #57635c;", css)
        self.assertIn(".photo figcaption { margin-top: 6px; font-size: 11px; color: var(--muted); }", css)
        self.assertNotIn("#9aa39d", css)
        guide = read("gap-guide.html")
        # 工作台四块流式演示一段；三个案例只留案例卡（2026-12-21 用户要求删重复视频）
        self.assertEqual(guide.count("data-stream-demo>"), 1)
        for marker in ["工作台四块", "不用看说明书，看一遍操作", "第一块 · 家庭总览",
                       "第二块 · 优先事项", "第三块 · 情景分析", "第四块 · 预览 PDF 再下载",
                       "data-pdf-preview", "下一页", "确认无误，下载 PDF",
                       "三个虚构案例", "点开任意一个自己试", "看点：房贷和教育怎么算出 77 万元缺口",
                       "看点：已有保障到期后，缺口怎么变大", "看点：答不上来标待核实，不乱算",
                       "暂停演示", "prefers-reduced-motion: reduce",
                       "/gap/workbench?demo=dual-income", "/gap/workbench?demo=single-income",
                       "/gap/workbench?demo=unknown-fields"]:
            self.assertIn(marker, guide, marker)
        for gone in ["四种填法", "系统不按金额排序", "浏览器不另行计算", "确认就失效",
                     "结果应是待核实", "月供不计入缺口", "需要的期限前到期",
                     "仅使用虚构案例进行验证", "写好的规则"]:
            self.assertNotIn(gone, guide, gone)

    def test_stream_bubble_contrast(self):
        css = read("zhiquan.css")
        # 流式演示在深绿底上：气泡必须自带浅字色，不能继承页面深字
        # （首页靠 demo-dark 浅字掩盖，测算方法页不在深色区会深字压深底）
        self.assertIn(".stream-phone { background: #10261f; color: #f4f1ea;", css)
        self.assertIn("justify-self: start; color: #f4f1ea; }", css)
        self.assertIn(".msg-agent small { color: #e3c07f; opacity: 1; }", css)
        self.assertIn(".msg-broker small { color: #e3c07f; opacity: 1; }", css)
        self.assertIn(".msg-user small { color: var(--muted); opacity: 1; }", css)
        self.assertIn("letter-spacing: .18em; color: #e3c07f; }", css)

        def lum(hex_color):
            rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

        def contrast(fg, bg):
            hi, lo = sorted([lum(fg), lum(bg)], reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        def composite(fg, alpha, bg):
            f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
            b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
            return "#%02x%02x%02x" % tuple(round(alpha * x + (1 - alpha) * y) for x, y in zip(f, b))

        phone = "#10261f"
        agent_bg = composite("#f4f1ea", 0.1, phone)
        broker_bg = composite("#c9a45c", 0.16, phone)
        for fg, bg in [("#f4f1ea", agent_bg), ("#e3c07f", agent_bg),
                       ("#f4f1ea", broker_bg), ("#e3c07f", broker_bg),
                       ("#e3c07f", phone), ("#18221e", "#f4f1ea"), ("#57635c", "#f4f1ea")]:
            self.assertGreaterEqual(contrast(fg, bg), 4.5, f"{fg} on {bg}")

    def test_sample_report_visual_layout(self):
        # 示例报告正文与上方工作卡片同一视觉语言：KPI 卡/清单卡/环图条形，
        # 不再纯文字堆叠、不用竖线拼标签、按钮不飘在文字中间
        text = read("gap.html")
        report = text.split('id="report"', 1)[1].split('class="boundary"', 1)[0]
        for marker in ["sample-priorities", "sample-kpis", "sample-kpi-wide",
                       "sample-cover", "donut-wrap", "sample-bars",
                       "sample-basis", "sample-rows", "虚构案例",
                       "77万元", "107万元", "74万元", "61万元", "30万元",
                       "122万元", "45万元", "覆盖 37%", "房贷本金 90万元 · 74%",
                       "建议参照中位数", "150万元", "189万元",
                       'data-open="basis-a"', 'data-open="basis-b"']:
            self.assertIn(marker, report, marker)
        for gone in ["以下文字摘自", "同一套数字", "重要性高｜", "· 按当前假设计算 ·"]:
            self.assertNotIn(gone, report, gone)
        css = read("gap.css")
        for marker in [".sample-kpis { display: grid;",
                       ".sample-kpi b { font-size: clamp(30px, 4vw, 42px);",
                       ".sample-detail-btn { margin-top: auto;",
                       ".sample-grid { display: grid; grid-template-columns: 1fr 1fr;",
                       ".sample-kpi, .sample-kpi-wide { grid-column: span 6; }"]:
            self.assertIn(marker, css, marker)
        self.assertIn("/gap.css?v=20261221b", text)

    def test_cache_busting_and_no_banned_terms(self):
        for name in PAGES:
            text = read(name)
            self.assertIn("zhiquan.css?v=20261221d", text, name)
            for banned in ["工小财", "工商银行"]:
                self.assertNotIn(banned, text, f"{banned} in {name}")

    def test_contact_launcher_on_public_pages(self):
        # 首页/定价/条款/机构是经纪人决定试用付费的地方，也要有「问知全」入口，
        # 与 gap 系列页同一个 gap-contact.js，不另写一套
        public = ["index.html", "pricing.html", "library.html", "institutions.html"]
        for name in public:
            text = read(name)
            self.assertEqual(text.count('/gap-contact.js?v=20261221b'), 1, name)
            # 留言弹窗人机校验靠 captcha.js，每页只引一次且在联系脚本之前
            self.assertEqual(text.count('src="/captcha.js"'), 1, name)
            self.assertLess(text.index('src="/captcha.js"'),
                            text.index("/gap-contact.js"), name)
            # 公开页只加载 zhiquan.css（组件样式已迁入），不为入口多加载 gap.css
            self.assertIn("/zhiquan.css?v=20261221d", text, name)
            self.assertNotIn("/gap.css", text, name)
        # 条款页预约表单自己的验证码与留言弹窗互不干扰：各挂各的元素 id
        library = read("library.html")
        self.assertIn("mountCaptcha({img:'book-cap'", library)
        contact = (WEB / "gap-contact.js").read_text(encoding="utf-8")
        self.assertIn('img: "gap-captcha-img"', contact)
        # gap 系列页保持原入口，版本与公开页一致；客户问卷页不放经纪人联系入口
        for name in ["gap.html", "gap-guide.html", "gap-data.html",
                     "gap-workbench.html"]:
            text = read(name)
            self.assertEqual(text.count('/gap-contact.js?v=20261221b'), 1, name)
            self.assertEqual(text.count('src="/captcha.js"'), 1, name)
            self.assertIn("/zhiquan.css?v=20261221d", text, name)
            self.assertIn("/gap.css?v=20261221b", text, name)
        self.assertNotIn("gap-contact.js", read("gap-q.html"))
        # 全站 CSS/JS 引用同一版本号，防缓存拿到旧样式配新脚本
        for path in WEB.glob("*.html"):
            text = path.read_text(encoding="utf-8")
            for asset in ["zhiquan.css?v=", "gap.css?v=", "gap-contact.js?v="]:
                for chunk in text.split(asset)[1:]:
                    self.assertTrue(chunk.startswith(("20261221b", "20261221d")),
                                    f"{path.name} {asset}{chunk[:12]}")

    def test_first_screen_compact_all_public_pages(self):
        # 首屏一眼看清：压缩留白/标题，核心入口与结论不埋第二屏
        css = read("zhiquan.css")
        for marker in [".hero-center { padding: 34px 0 36px",
                       ".page-head { padding: 30px 0 2px",
                       ".screen { padding: 40px 0; }",
                       "min-height: 60px",
                       ".q-list { display: grid; grid-template-columns: 1fr 1fr",
                       ".method-strip, .tier-strip",
                       "#plans.screen { padding-top: 20px; }"]:
            self.assertIn(marker, css, marker)
        self.assertNotIn("padding: 76px 0 64px", css)
        self.assertNotIn("padding: 64px 0 8px", css)
        gap_css = read("gap.css")
        for marker in [".intro section { padding: 40px 0 0; }",
                       ".intro h1 { font-size: 40px",
                       ".intro-kpis"]:
            self.assertIn(marker, gap_css, marker)
        self.assertNotIn("padding: 84px 0 0", gap_css)
        # 条款页：说明压成一句+小字，示例问题紧随标题
        library = read("library.html")
        self.assertIn("3,545 款产品条款直接问", library)
        self.assertLess(library.index("3,545 款"), library.index("data-q="))
        self.assertNotIn("从这几句开始", library)
        # 机构页：三档价与开通入口在说明卡之前
        inst = read("institutions.html")
        self.assertIn('class="tier-strip"', inst)
        self.assertLess(inst.index("tier-strip"), inst.index("团队能用到什么"))
        self.assertLess(inst.index("留手机或微信，开通机构版"),
                        inst.index("团队能用到什么"))
        # 测算方法：三口径结论与入口在长说明之前
        guide = read("gap-guide.html")
        self.assertIn('class="method-strip"', guide)
        self.assertLess(guide.index("method-strip"), guide.index("三种口径，互相校验"))
        # 示例报告：结论数字在首屏 hero 内
        gap = read("gap.html")
        self.assertIn('class="intro-kpis"', gap)
        self.assertLess(gap.index("intro-kpis"), gap.index("从客户关心的问题开始"))

    def test_full_site_audit_leftovers(self):
        # 全网检查：旧名/内部术语清零，法务与找回页也有「问知全」入口
        for path in WEB.glob("*.html"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("条款资料库", text, path.name)
            self.assertNotIn("防篡改", text, path.name)
        self.assertNotIn("校验码", read("privacy.html"))
        for name in ["privacy.html", "terms.html", "refund.html", "forgot.html"]:
            text = read(name)
            self.assertEqual(text.count('/gap-contact.js?v=20261221b'), 1, name)
            self.assertEqual(text.count('src="/captcha.js"'), 1, name)
            self.assertLess(text.index('src="/captcha.js"'),
                            text.index("/gap-contact.js"), name)
        self.assertIn('name="viewport"', read("forbidden.html"))
        zh = (WEB / "i18n" / "zh.json").read_text(encoding="utf-8")
        self.assertNotIn("防篡改", zh)


if __name__ == "__main__":
    unittest.main()
