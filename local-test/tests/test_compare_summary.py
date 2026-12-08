"""对比结论摘要：去空白不超过 300 字，每句都有出处，出处文字来自对比正文。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from hengce_core.compare_summary import COVER_ID, COVER_TEXT, plain, summarize  # noqa: E402

BANNED_TONE = ("推荐", "更好", "优势", "劣势", "适合", "划算", "首选")


def col(pid, exclusion=None, ratio=None, benefit=None, exclusion_note="未入库", ratio_note="未入库", benefit_note="未入库"):
    return {
        "product": {"id": pid, "name": pid},
        "exclusion": exclusion or [],
        "ratio": ratio or [],
        "benefit": benefit,
        "exclusion_note": exclusion_note,
        "ratio_note": ratio_note,
        "benefit_note": benefit_note,
    }


def body_plain(columns, blocks):
    parts = [COVER_TEXT]
    for c in columns:
        for it in (c.get("exclusion") or []) + (c.get("ratio") or []):
            parts.append(it.get("text") or "")
        parts.append(c.get("exclusion_note") or "")
        parts.append(c.get("ratio_note") or "")
        parts.append(c.get("benefit_note") or "")
        if c.get("benefit"):
            parts.append(c["benefit"].get("condition_text") or "")
    for b in blocks:
        if b["id"] == COVER_ID:
            parts.append(b["text"])
    return plain("".join(parts))


class SummaryRules(unittest.TestCase):
    def test_every_sentence_cites_body_text_and_stays_within_300(self):
        columns = [
            col("A", exclusion=[{"text": "因下列情形之一不承担保险责任。"}],
                ratio=[{"text": "轻症给付比例为 30%。"}],
                benefit={"condition_text": "40 周岁 · 男 · 年交 10 年"}),
            col("B"),
        ]
        out = summarize(columns)
        self.assertLessEqual(out["chars"], 300)
        self.assertEqual(out["chars"], len(plain(out["text"])))
        blob = body_plain(columns, out["blocks"])
        ids = {b["id"]: b["text"] for b in out["blocks"]}
        self.assertTrue(out["sentences"])
        for s in out["sentences"]:
            self.assertTrue(s["text"])
            self.assertIn(s["source_id"], ids)
            cited = plain(ids[s["source_id"]])
            self.assertTrue(cited)
            self.assertIn(cited, blob)
            for bad in BANNED_TONE:
                self.assertNotIn(bad, s["text"])
        joined = "".join(s["text"] for s in out["sentences"])
        self.assertIn("第1款给付比例写明30%", joined)
        self.assertIn("第2款条款未写这项给付比例", joined)
        self.assertIn("第1款责任免除1条", joined)
        self.assertNotIn("首条起笔", joined)
        self.assertNotIn("保障责任2条", joined)
        ratio_block = next(b for b in out["blocks"] if b["id"] == "cmp-ratio-A")
        self.assertIn("30%", ratio_block["text"])
        for s in out["sentences"]:
            self.assertTrue(s.get("source_ids") or s.get("source_id"))

    def test_over_limit_drops_tail_but_keeps_sources(self):
        columns = [col("A", exclusion=[{"text": "一二三四五六七八九十"}])]
        out = summarize(columns, max_chars=20)
        self.assertLessEqual(out["chars"], 20)
        ids = {b["id"] for b in out["blocks"]}
        for s in out["sentences"]:
            self.assertIn(s["source_id"], ids)


if __name__ == "__main__":
    unittest.main(verbosity=2)
