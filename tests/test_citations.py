import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-test"))
from hengce_core.citations import review_citations  # noqa: E402


def test_citation_index_must_exist():
    reviewed = review_citations("等待期是90天[9]", ["等待期为90天"])
    assert reviewed["action"] == "downgrade"
    assert reviewed["ok"] is False
    assert "9" in reviewed["issues"]


def test_numbers_must_appear_in_the_cited_passage():
    reviewed = review_citations("等待期是180天[1]。", ["等待期为90天"])
    assert reviewed["action"] == "annotate"
    assert "180" in reviewed["issues"]
    assert "未出现" in reviewed["answer"]


def test_aligned_citation_is_kept():
    reviewed = review_citations("等待期是90天[1]。", ["等待期为90天"])
    assert reviewed["ok"] is True
    assert reviewed["action"] == "keep"
    assert reviewed["issues"] == []
