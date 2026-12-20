"""产品下架监控验收：规格 8 条用例逐条对应 + 存量迁移计数。

规格：workspace/proactivity/知全-产品下架监控规格-2026-12-20.md
全部用临时 sqlite 造数据，不碰 kb/catalog.db。
"""
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hengce_core import product_status as ps  # noqa: E402

INSURER = "测试人寿保险股份有限公司"


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE products(product_id TEXT PRIMARY KEY, insurer TEXT NOT NULL,"
        " product_name TEXT NOT NULL UNIQUE, category TEXT NOT NULL DEFAULT '',"
        " sales_status TEXT NOT NULL DEFAULT '', clause_url TEXT NOT NULL DEFAULT '',"
        " is_test INTEGER NOT NULL DEFAULT 0)")
    return conn


def add(conn, pid, name, sales_status="在售（官网在售栏目，2026-12-20 核对）",
        insurer=INSURER):
    conn.execute("INSERT INTO products(product_id,insurer,product_name,sales_status)"
                 " VALUES(?,?,?,?)", (pid, insurer, name, sales_status))
    conn.commit()


def seed_one_source(conn, insurer=INSURER, channel="all"):
    ps.ensure_status_schema(conn)
    cur = conn.execute(
        "INSERT INTO insurer_sources(insurer,list_url,fetch_method,channel)"
        " VALUES(?,?,?,?)", (insurer, "https://example.com/list", "static", channel))
    conn.commit()
    return cur.lastrowid


def state_of(conn, pid):
    return conn.execute(
        "SELECT sales_state,state_checked_at,off_sale_at,state_missing_streak"
        " FROM products WHERE product_id=?", (pid,)).fetchone()


class ProductStatusAcceptance(unittest.TestCase):
    def setUp(self):
        self.conn = make_conn()
        add(self.conn, "P1", "测试人寿安康重大疾病保险")
        add(self.conn, "P2", "测试人寿守护终身寿险")
        ps.backfill(self.conn)
        self.source_id = seed_one_source(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_1_disappear_once_suspected_off(self):
        """验收1：消失 1 次 → suspected_off，仍可查带「疑似下架」，不直接消失。"""
        result = ps.diff_insurer(self.conn, INSURER, ["测试人寿守护终身寿险"],
                                 self.source_id, checked_at="2026-12-21")
        self.assertEqual(result["suspected_off"], ["测试人寿安康重大疾病保险"])
        self.assertEqual(result["off_sale"], [])
        row = state_of(self.conn, "P1")
        self.assertEqual(row[0], ps.SUSPECTED_OFF)
        self.assertEqual(row[3], 1)  # 连续消失次数
        product = self.conn.execute(
            "SELECT * FROM products WHERE product_id='P1'").fetchone()
        self.assertEqual(ps.state_label(product), "疑似下架")
        self.assertTrue(ps.is_comparable(product))       # 仍进对比/列表（带提示）
        self.assertTrue(ps.is_clause_queryable(product))  # 条款仍可查
        # 在清单里的产品刷新为在售并更新核对日期
        self.assertEqual(state_of(self.conn, "P2")[:2], (ps.ON_SALE, "2026-12-21"))
        # 进复核队列
        n = self.conn.execute(
            "SELECT COUNT(*) FROM review_queue WHERE product_id='P1'"
            " AND reason='suspected_off' AND status='open'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_2_disappear_twice_off_sale_excluded_but_clause_queryable(self):
        """验收2：连续 2 次消失 → off_sale，对比排除，条款问答仍可查并标注。"""
        ps.diff_insurer(self.conn, INSURER, ["测试人寿守护终身寿险"],
                        self.source_id, checked_at="2026-12-21")
        result = ps.diff_insurer(self.conn, INSURER, ["测试人寿守护终身寿险"],
                                 self.source_id, checked_at="2026-12-22")
        self.assertEqual(result["off_sale"], ["测试人寿安康重大疾病保险"])
        row = state_of(self.conn, "P1")
        self.assertEqual(row[0], ps.OFF_SALE)
        self.assertEqual(row[2], "2026-12-22")  # 停售日期
        product = self.conn.execute(
            "SELECT * FROM products WHERE product_id='P1'").fetchone()
        self.assertFalse(ps.is_comparable(product))       # 对比/在售列表排除
        self.assertTrue(ps.is_clause_queryable(product))  # 条款问答仍可查
        self.assertTrue(ps.state_label(product).startswith("已停售"))

    def test_3_new_product_goes_to_candidate_queue(self):
        """验收3：清单新产品 → 补库候选队列（含保司、产品名、清单出处）。"""
        result = ps.diff_insurer(
            self.conn, INSURER,
            ["测试人寿安康重大疾病保险", "测试人寿守护终身寿险", "测试人寿新锐年金保险"],
            self.source_id, checked_at="2026-12-21")
        self.assertEqual(result["new_candidates"], ["测试人寿新锐年金保险"])
        row = self.conn.execute(
            "SELECT insurer,product_name,source_id,first_seen_at FROM ingest_candidates"
        ).fetchone()
        self.assertEqual(tuple(row), (INSURER, "测试人寿新锐年金保险",
                                      self.source_id, "2026-12-21"))

    def test_4_rename_pairing_not_auto_judged(self):
        """验收4：改名（旧名消失、新名高度相似）→ 配对提示，不自动判一停一新。"""
        result = ps.diff_insurer(
            self.conn, INSURER,
            ["测试人寿安康重大疾病保险（2025版）", "测试人寿守护终身寿险"],
            self.source_id, checked_at="2026-12-21")
        self.assertEqual(len(result["rename_pairs"]), 1)
        pair = result["rename_pairs"][0]
        self.assertEqual(pair["old_name"], "测试人寿安康重大疾病保险")
        self.assertEqual(pair["new_name"], "测试人寿安康重大疾病保险（2025版）")
        self.assertGreaterEqual(pair["similarity"], ps.RENAME_THRESHOLD)
        self.assertEqual(result["suspected_off"], [])     # 旧款不判疑似下架
        self.assertEqual(result["new_candidates"], [])    # 新名不进补库候选
        self.assertEqual(state_of(self.conn, "P1")[0], ps.ON_SALE)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM review_queue WHERE reason='rename_candidate'"
            " AND status='open'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_5_fetch_failure_keeps_state_and_manual_queue_after_3(self):
        """验收5：抓取失败状态不变、计数+1；连败 3 次进人工队列。"""
        for i in (1, 2, 3):
            out = ps.record_fetch_failure(self.conn, self.source_id,
                                          failed_at=f"2026-12-{20 + i}",
                                          error="HTTP 403")
            self.assertEqual(out["consecutive_failures"], i)
            self.assertEqual(out["manual_queue"], i >= 3)
        self.assertEqual(state_of(self.conn, "P1")[0], ps.ON_SALE)  # 状态不变
        n = self.conn.execute(
            "SELECT COUNT(*) FROM review_queue WHERE reason='fetch_failure'"
            " AND status='open'").fetchone()[0]
        self.assertEqual(n, 1)
        # 成功差分后失败计数清零、人工队列关闭
        ps.diff_insurer(self.conn, INSURER,
                        ["测试人寿安康重大疾病保险", "测试人寿守护终身寿险"],
                        self.source_id, checked_at="2026-12-24")
        failures = self.conn.execute(
            "SELECT consecutive_failures FROM insurer_sources WHERE id=?",
            (self.source_id,)).fetchone()[0]
        self.assertEqual(failures, 0)

    def test_6_clause_hash_change_keeps_state(self):
        """验收6：条款哈希变化但清单仍在售 → 只记版本更新事件，状态不变。"""
        first = ps.record_clause_hash(self.conn, "P1", "hash-a", checked_at="2026-12-21")
        self.assertFalse(first["changed"])  # 首次是建基线
        out = ps.record_clause_hash(self.conn, "P1", "hash-b", checked_at="2026-12-22")
        self.assertTrue(out["changed"])
        self.assertEqual(out["state"], ps.ON_SALE)
        row = state_of(self.conn, "P1")
        self.assertEqual(row[0], ps.ON_SALE)
        self.assertEqual(row[1], "2026-12-20")  # 核对日期不被哈希检查刷新
        events = [r[0] for r in self.conn.execute(
            "SELECT event_type FROM status_events WHERE product_id='P1' ORDER BY id")]
        self.assertEqual(events, ["clause_hash_baseline", "clause_version_changed"])
        same = ps.record_clause_hash(self.conn, "P1", "hash-b", checked_at="2026-12-23")
        self.assertFalse(same["changed"])

    def test_7_unknown_labelled_and_baseline_queue_grouped(self):
        """验收7：unknown 明示标注「在售状态待复核」，基线队列按保司分组、头部优先。"""
        conn = make_conn()
        add(conn, "A1", "平安某产品甲", sales_status="", insurer="平安人寿保险股份有限公司")
        add(conn, "A2", "平安某产品乙", sales_status="", insurer="平安人寿保险股份有限公司")
        add(conn, "B1", "国寿某产品", sales_status="", insurer="中国人寿保险股份有限公司")
        add(conn, "C1", "太保某产品", sales_status="", insurer="太保寿险")
        add(conn, "D1", "小公司某产品", sales_status="", insurer="某小保险公司")
        add(conn, "E1", "友邦某产品", sales_status="在售待复核（清单接口未取到，2026-12-20）",
            insurer="友邦人寿保险有限公司")
        ps.backfill(conn)
        for pid in ("A1", "B1", "E1"):
            product = conn.execute(
                "SELECT * FROM products WHERE product_id=?", (pid,)).fetchone()
            self.assertEqual(product["sales_state"], ps.UNKNOWN)
            self.assertEqual(ps.state_label(product), "在售状态待复核")
        queue = ps.baseline_queue(conn)
        # 只含空状态的基线款（友邦待复核不算基线），平安>国寿>太保>其他
        self.assertEqual([(q["insurer"], q["count"]) for q in queue], [
            ("平安人寿保险股份有限公司", 2),
            ("中国人寿保险股份有限公司", 1),
            ("太保寿险", 1),
            ("某小保险公司", 1),
        ])
        self.assertEqual([q["priority"] for q in queue], [1, 2, 3, None])
        conn.close()

    def test_8_footer_date_from_max_checked_at(self):
        """验收8：页脚日期取 state_checked_at 最大值，不写死；过期文案带天数。"""
        add(self.conn, "P3", "测试人寿旧核对产品",
            sales_status="在售（官网在售栏目，2026-12-03 核对）")
        ps.backfill(self.conn)
        self.assertEqual(ps.latest_checked_at(self.conn), "2026-12-20")
        self.assertEqual(ps.footer_label(self.conn), "产品状态核对至12月20日")
        ps.diff_insurer(self.conn, INSURER,
                        ["测试人寿安康重大疾病保险", "测试人寿守护终身寿险",
                         "测试人寿旧核对产品"],
                        self.source_id, checked_at="2027-01-05")
        self.assertEqual(ps.footer_label(self.conn), "产品状态核对至1月5日")
        stale = {"sales_state": ps.ON_SALE, "state_checked_at": "2026-12-01"}
        self.assertEqual(ps.state_label(stale, today="2026-12-21"),
                         "状态核对已过期20天")
        fresh = {"sales_state": ps.ON_SALE, "state_checked_at": "2026-12-20"}
        self.assertEqual(ps.state_label(fresh, today="2026-12-21"), "在售")

    def test_channel_mismatch_refuses_diff(self):
        """防误杀：渠道不同不差分（渠道专属不等于停售）。"""
        with self.assertRaises(ValueError) as ctx:
            ps.diff_insurer(self.conn, INSURER, [], self.source_id,
                            checked_at="2026-12-21", channel="银保")
        self.assertIn("渠道不一致", str(ctx.exception))
        self.assertEqual(state_of(self.conn, "P1")[0], ps.ON_SALE)


class MigrationCounts(unittest.TestCase):
    def test_backfill_classification_and_counts(self):
        conn = make_conn()
        add(conn, "M1", "甲产品", "在售（官网在售栏目，2026-12-20 核对）")
        add(conn, "M2", "乙产品", "在售（官网公开信息披露·产品基本信息在售栏目，2026-12-03 核对）")
        add(conn, "M3", "丙产品", "在售（官网在售栏目，2026-12-20 核对；条款文件日期 2026-06-10）")
        add(conn, "M4", "丁产品", "在售待复核（官网清单接口未取到，2026-12-20）")
        add(conn, "M5", "戊产品", "官网公开披露PDF（清单页412待浏览器复核，2026-12-20）")
        add(conn, "M6", "己产品", "")
        add(conn, "M7", "庚产品", "已停售（2026-11-30 停止销售）")
        counts = ps.backfill(conn)
        self.assertEqual(counts["on_sale"], 3)
        self.assertEqual(counts["unknown"], 3)
        self.assertEqual(counts["off_sale"], 1)
        self.assertEqual(counts["suspected_off"], 0)
        self.assertEqual(counts["total"], 7)
        self.assertEqual(counts["baseline"], 1)
        self.assertEqual(counts["review"], 2)
        # 核对日期抽取：取核对日期，不取条款文件日期
        self.assertEqual(state_of(conn, "M1")[1], "2026-12-20")
        self.assertEqual(state_of(conn, "M2")[1], "2026-12-03")
        self.assertEqual(state_of(conn, "M3")[1], "2026-12-20")
        self.assertEqual(state_of(conn, "M7")[2], "2026-11-30")  # 停售日期
        # 原自由文本保留为备注不删
        text = conn.execute(
            "SELECT sales_status FROM products WHERE product_id='M4'").fetchone()[0]
        self.assertIn("待复核", text)
        # 幂等：再跑不重复迁移、不改已判状态
        counts2 = ps.backfill(conn)
        self.assertEqual(counts2["migrated"], 0)
        self.assertEqual(counts2["on_sale"], 3)
        conn.close()

    def test_seed_sources_known_and_manual(self):
        conn = make_conn()
        add(conn, "S1", "前海某产品", insurer="前海人寿保险股份有限公司")
        add(conn, "S2", "昆仑某产品", insurer="昆仑健康保险股份有限公司")
        add(conn, "S3", "未知源某产品", insurer="某未知保险公司")
        coverage = ps.seed_sources(conn)
        self.assertEqual(coverage["total"], 3)
        self.assertEqual(coverage["with_url"], 2)
        self.assertEqual(coverage["manual_pending"], 1)
        rows = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT insurer,list_url,fetch_method FROM insurer_sources")}
        self.assertEqual(rows["前海人寿保险股份有限公司"],
                         ("https://foresealife.com/publicInfo.html", "browser"))
        self.assertEqual(rows["昆仑健康保险股份有限公司"][1], "browser")
        self.assertEqual(rows["某未知保险公司"], ("", "manual"))  # 不编造 URL
        # 幂等且不覆盖人工登记
        conn.execute("UPDATE insurer_sources SET list_url='https://manual.example/list',"
                     "fetch_method='static' WHERE insurer='某未知保险公司'")
        conn.commit()
        ps.seed_sources(conn)
        url = conn.execute("SELECT list_url FROM insurer_sources"
                           " WHERE insurer='某未知保险公司'").fetchone()[0]
        self.assertEqual(url, "https://manual.example/list")
        conn.close()

    def test_ensure_schema_idempotent(self):
        conn = make_conn()
        first = ps.ensure_status_schema(conn)
        self.assertIn("sales_state", first["added_columns"])
        second = ps.ensure_status_schema(conn)
        self.assertEqual(second["added_columns"], [])
        conn.close()


if __name__ == "__main__":
    unittest.main()
