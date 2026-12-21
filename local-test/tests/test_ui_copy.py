"""UI 文案与 logo 墙回归：删内部术语、logo 彩色、工具栏换行、年数按钮反馈。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def read(name):
    return (WEB / name).read_text(encoding="utf-8")


class UiCopy(unittest.TestCase):
    def test_removed_copy_everywhere(self):
        banned = ["商标归各公司所有", "已收录保险公司产品", "收录其公开条款",
                  "校验码是", "本次优先讨论事项", "不是监管标准",
                  "规则版本 gap-wb-1", "假设版本 demo-2026"]
        for path in list(WEB.rglob("*.html")) + list(WEB.rglob("*.js")) + list(WEB.rglob("*.json")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for phrase in banned:
                self.assertNotIn(phrase, text, f"{phrase} still in {path.name}")

    def test_logo_wall_color_and_pause(self):
        css = read("zhiquan.css")
        self.assertNotIn("grayscale", css)
        self.assertIn("animation-play-state: paused", css)

    def test_toolbar_wraps_no_overlap(self):
        css = read("gap.css")
        self.assertIn(".toolbar { display: flex; flex-wrap: wrap;", css)
        self.assertIn(".pane { min-width: 0; }", css)

    def test_pricing_cards_aligned(self):
        css = read("zhiquan.css")
        # 四列等高、头部各行定高、按钮底部对齐
        self.assertIn(".price-grid { display: grid; grid-template-columns: repeat(4, 1fr);", css)
        self.assertIn("align-items: stretch", css)
        self.assertIn(".price-card .fine {", css)
        self.assertIn("min-height: calc(13px * 1.55 * 3)", css)
        self.assertIn("min-height: calc(16px * 1.55 * 2)", css)
        self.assertIn(".price-card .body .btn { margin-top: auto; }", css)
        # 平板两列、手机单列
        self.assertIn("@media (max-width: 1080px)", css)
        self.assertIn(".price-grid { grid-template-columns: repeat(2, 1fr); }", css)
        self.assertIn("@media (max-width: 640px)", css)

    def test_primary_button_not_white_on_white(self):
        # button[data-action] 白底权重高，primary 必须用更高权重压过，否则白底白字
        css = read("gap.css")
        self.assertIn("button[data-action].primary", css)
        self.assertIn("button[data-action].secondary", css)
        self.assertNotIn("本机设置", read("gap.js"))

    def test_years_button_feedback(self):
        js = read("gap.js")
        self.assertIn("yearsFeedback", js)
        self.assertIn("已改成 ", js)
        self.assertIn('sceneAnchor = "result"', js)


if __name__ == "__main__":
    unittest.main()
