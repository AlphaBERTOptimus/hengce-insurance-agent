import pytest

from insurance_assistant.rag import search_kb


@pytest.mark.parametrize(
    ("query", "prefix"),
    [
        ("保险怎么买，从咨询到承保", "01-"),
        ("健康告知应该怎么填", "02-"),
        ("犹豫期是什么，犹豫期内退保怎么算", "03-"),
        ("出险后理赔要准备什么材料", "04-"),
        ("什么是销售行为可回溯，双录呢", "05-"),
        ("适当性管理先了解客户的收入", "06-"),
        ("不得把利益演示说成承诺收益", "07-"),
    ],
)
def test_top_passage_matches_document(query, prefix):
    result = search_kb(query, top_k=3)
    assert result["passages"], query
    assert result["passages"][0]["doc"].startswith(prefix)
