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

    def test_years_button_feedback(self):
        js = read("gap.js")
        self.assertIn("yearsFeedback", js)
        self.assertIn("已改成 ", js)
        self.assertIn('sceneAnchor = "result"', js)


if __name__ == "__main__":
    unittest.main()
