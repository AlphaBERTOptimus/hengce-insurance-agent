import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-test"))
from hengce_core.rag import KnowledgeIndex, Passage  # noqa: E402


def _index() -> KnowledgeIndex:
    name = "甲乙丙丁戊己庚辛"
    passage = Passage(doc="a", title="等待期", body="等待期 90 天", product=name, section="等待期")
    return KnowledgeIndex(passages=[passage])


def test_exact_name_limits_the_product():
    found = _index().search("甲乙丙丁戊己庚辛的等待期")
    assert found["product"] == "甲乙丙丁戊己庚辛"
    assert "clarify" not in found


def test_fuzzy_name_asks_before_limiting():
    found = _index().search("甲乙丙丁戊己庚壬的等待期")
    assert found["product"] == ""
    assert found["hits"] == []
    assert found["clarify"] == "你问的是《甲乙丙丁戊己庚辛》吗"
