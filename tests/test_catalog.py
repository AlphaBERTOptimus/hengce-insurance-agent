import csv
import io

from insurance_assistant.catalog import category_counts, products, screen_products
from insurance_assistant.rule_router import classify_rule
from insurance_assistant.toolbox import execute_intents


def test_catalog_shape():
    rows = products()
    assert len(rows) == 27
    assert category_counts() == {
        "重疾险": 7,
        "医疗险": 6,
        "寿险": 4,
        "意外险": 5,
        "年金险": 5,
    }
    assert all(row["sample"] is True for row in rows)


def test_aliases_do_not_collide():
    aliases = []
    for product in products():
        for alias in product["aliases"]:
            aliases.append((alias, product["id"]))
    texts = [alias for alias, _ in aliases]
    assert len(texts) == len(set(texts))
    for alias, owner in aliases:
        for product in products():
            if product["id"] == owner:
                assert alias in product["name"]
            else:
                assert alias not in product["name"]


def test_hero_critical_illness_under_5000():
    result = screen_products(categories=["重疾险"], max_annual_premium=5000)
    names = [item["name"] for item in result["products"]]
    assert result["matched"] == 5
    assert names[0] == "青禾童安重疾险"
    assert "澄安守护终身重疾险" in names
    assert "锦川多次赔终身重疾险" not in names
    assert "北辰银保终身重疾险" not in names


def test_waiver_lifetime_for_age_30():
    result = screen_products(
        categories=["重疾险"],
        age=30,
        waiver=True,
        min_coverage_wan=30,
        coverage_period="终身",
    )
    assert result["matched"] == 4
    assert [item["id"] for item in result["products"]] == ["CI-02", "CI-01", "CI-06", "CI-04"]


def test_single_pay_excluded_from_annual_filter():
    result = screen_products(categories=["年金险"], min_annual_premium=10000)
    names = [item["name"] for item in result["products"]]
    assert "澄安即期年金（演示）" not in names
    assert "北辰养老年金（演示）" in names


def test_waiting_period_medical():
    result = screen_products(categories=["医疗险"], max_waiting_days=59)
    assert result["matched"] == 5
    assert all(item["waiting_days"] <= 59 for item in result["products"])


def test_execute_hero_query_cites_process():
    query = "帮我找年缴保费低于5000的重疾险，再说说怎么买"
    decision = classify_rule(query)
    assert decision.effective_intents == ["product_research", "business_process"]
    traces = execute_intents(decision.effective_intents, query, branch=decision.branch)
    screen = next(item for item in traces if item["name"] == "screen_products")
    kb = next(item for item in traces if item["name"] == "search_process_kb")
    assert screen["result"]["matched"] == 5
    assert kb["result"]["passages"][0]["doc"].startswith("01-")


def test_csv_export_row_count():
    from insurance_assistant.catalog import to_csv

    rows = list(csv.reader(io.StringIO(to_csv())))
    assert rows[0][0] == "id"
    assert len(rows) == 28
