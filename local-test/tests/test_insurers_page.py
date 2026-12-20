"""支持的保险公司 TAB：页面/接口/CSV 下载，数字随库自动生成不写死。"""
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class InsurersPage(unittest.TestCase):
    def test_page_and_routes(self):
        page = (WEB / "insurers.html").read_text(encoding="utf-8")
        self.assertIn("<title>支持的保险公司 ·", page)
        self.assertIn('href="/insurers" aria-current="page"', page)
        self.assertIn("支持的保险公司", page)
        self.assertIn('id="ins-search"', page)
        self.assertIn("fetch('/api/insurers')", page)
        self.assertIn('href="/api/insurers.csv"', page)
        self.assertIn("下载全部产品列表（CSV）", page)
        self.assertIn("不构成投保建议", page)
        self.assertIn("不推荐产品", page)
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('if path == "/insurers":', server)
        self.assertIn('self.page("insurers.html")', server)
        self.assertIn('if path == "/api/insurers":', server)
        self.assertIn('if path == "/api/insurers.csv":', server)
        self.assertIn('"/insurers"', server.split("urls = [")[1].split("]")[0])
        # CSV 带 UTF-8 BOM 兼容 Excel，含公司/产品/险种/状态/条款出处
        self.assertIn("\\ufeff", server)
        for col in ["保险公司", "产品名称", "险种", "在售状态", "条款出处链接"]:
            self.assertIn(col, server)
        self.assertIn("Content-Disposition", server)

    def test_counts_come_from_catalog_not_hardcoded(self):
        # 页面不写死家数/款数，靠接口按库分组生成
        page = (WEB / "insurers.html").read_text(encoding="utf-8")
        self.assertIn("insurer_count", page)
        self.assertIn("product_count", page)
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn("kb_status='已入库' AND is_test=0", server)
        con = sqlite3.connect(ROOT / "kb" / "catalog.db")
        insurers, products = con.execute(
            "SELECT COUNT(DISTINCT insurer), COUNT(*) FROM products "
            "WHERE kb_status='已入库' AND is_test=0").fetchone()
        self.assertGreaterEqual(insurers, 60)
        self.assertGreaterEqual(products, 2958)


if __name__ == "__main__":
    unittest.main()
