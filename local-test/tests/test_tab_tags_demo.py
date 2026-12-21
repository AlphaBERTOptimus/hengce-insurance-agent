"""TAB 标签丰富 + 功能墙流式演示 + 30 秒主视频。"""
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class TabTags(unittest.TestCase):
    def test_tag_rules_only_verified(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from hengce_core import product_tags as t
        self.assertIn("护理险", t.product_tags("某公司", "某终身护理保险", "重疾"))
        self.assertIn("护理险", t.product_tags("某公司", "某产品", "护理"))
        self.assertIn("高端医疗", t.product_tags("某公司", "某高端医疗保险", "医疗"))
        self.assertIn("个人养老金保险", t.product_tags("某公司", "某专属商业养老保险", "年金"))
        # 普通养老年金不冒充个人养老金，普通医疗不冒充税优
        self.assertNotIn("个人养老金保险", t.product_tags("某公司", "某养老年金保险", "年金"))
        self.assertNotIn("税优健康险", t.product_tags("某公司", "某医疗保险", "医疗"))
        # 名称明示税优才标，入库后前端按款数自动显示该筛选
        self.assertIn("税优健康险", t.product_tags("某公司", "某税优健康保险", "医疗"))
        # 信托公司级：对照表 7 家命中，其余不编
        self.assertIsNotNone(t.trust_info("平安人寿保险股份有限公司"))
        self.assertIsNotNone(t.trust_info("太保寿险"))
        self.assertIsNone(t.trust_info("某不存在的公司"))
        self.assertIn("可对接保险金信托",
                      t.product_tags("招商信诺人寿保险有限公司", "某年金", "年金"))

    def test_tag_counts_from_catalog(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from hengce_core import product_tags as t
        con = sqlite3.connect(f"file:{ROOT / 'kb' / 'catalog.db'}?mode=ro", uri=True)
        counts = {}
        for insurer, name, cat in con.execute(
                "SELECT insurer, product_name, category FROM products "
                "WHERE kb_status='已入库' AND is_test=0"):
            for tag in t.product_tags(insurer, name, cat or ""):
                counts[tag] = counts.get(tag, 0) + 1
        self.assertGreater(counts.get("护理险", 0), 50)
        self.assertGreater(counts.get("高端医疗", 0), 10)
        self.assertGreaterEqual(counts.get("个人养老金保险", 0), 1)
        self.assertGreater(counts.get("可对接保险金信托", 0), 100)
        self.assertEqual(counts.get("税优健康险", 0), 0)

    def test_page_csv_and_api(self):
        page = (WEB / "insurers.html").read_text(encoding="utf-8")
        for marker in ('id="ins-tags"', "ins-chip", "tagCount(f.label) > 0", "可对接保险金信托",
                       "保险金信托：合作", "含标签与信托门槛", "p.tags", "g.trust"):
            self.assertIn(marker, page, marker)
        # 税优待核实标签与解释已隐藏（款数为 0 时不渲染）
        self.assertNotIn("税优健康险待核实", page)
        self.assertNotIn("库内暂无税优识别码", page)
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        for marker in ("product_tags", "tag_filters", '"产品标签"', '"保险金信托门槛"',
                       "trust_info"):
            self.assertIn(marker, server, marker)


class FeatureDemos(unittest.TestCase):
    def test_single_video_showcase(self):
        text = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="feature-demos"', text)
        self.assertIn("/media/demo-compare-30s.mp4", text)
        self.assertIn("保险经纪人助手", text)
        self.assertNotIn("需求分析助理", text)
        self.assertNotIn("每功能流式演示", text)
        self.assertNotIn("feat-demo", text)
        self.assertEqual(text.count("<video"), 1)
        for marker in ("对比报告、详情报告、税优测算、保险金信托、话术库",
                       "report-compare-preview.png"):
            self.assertIn(marker, text, marker)
        video = WEB / "media" / "demo-compare-30s.mp4"
        poster = WEB / "media" / "demo-compare-poster.jpg"
        self.assertTrue(video.is_file() and video.stat().st_size > 50000)
        self.assertTrue(poster.is_file())
        tool = (ROOT / "tools" / "make_demo_video.py").read_text(encoding="utf-8")
        order = [tool.index(x) for x in
                 ("产品对比报告", "产品详情报告", "税优双额度测算", "保险金信托", "话术库")]
        self.assertEqual(order, sorted(order))
        for marker in ("当年少缴 4,320 元", "门槛查证 100 万元", "照着说就行",
                       "signing_frame", "logo_frame", "保险经纪人助手"):
            self.assertIn(marker, tool, marker)
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('".mp4": "video/mp4"', server)


if __name__ == "__main__":
    unittest.main()
