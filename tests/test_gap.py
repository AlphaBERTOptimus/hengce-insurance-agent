from decimal import Decimal

from insurance_assistant.family.catalog import allocate_budget, match_member, screen_rates
from insurance_assistant.family.compliance import check_plan, standard_statements
from insurance_assistant.family.gap import (
    CI_INCOME_YEARS,
    DISCOUNT_RATE,
    EDUCATION_PER_YEAR,
    INCOME_REPLACEMENT,
    annuity_factor,
    calculate_gap,
    yuan,
)
from insurance_assistant.family.pdf_report import build_pdf
from insurance_assistant.family.planner import plan_family
from insurance_assistant.family.profile import sample_family


def test_double_ten_and_budget_are_exact():
    gap = calculate_gap(sample_family())
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    wife = next(item for item in gap["members"] if item["role"] == "妻子")
    child = next(item for item in gap["members"] if item["role"] == "子女")
    assert gap["premium_budget"] == 40_000
    assert husband["methods"]["double_ten"]["term_life"] == 250_000 * 10
    assert wife["methods"]["double_ten"]["term_life"] == 150_000 * 10
    assert husband["methods"]["double_ten"]["critical"] == 250_000 * CI_INCOME_YEARS
    assert child["methods"]["double_ten"]["term_life"] == 0
    assert child["methods"]["double_ten"]["medical"] == 2_000_000


def test_human_life_value_matches_annuity():
    gap = calculate_gap(sample_family())
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    factor = annuity_factor(60 - 35, DISCOUNT_RATE)
    expected = yuan(Decimal(250_000) * INCOME_REPLACEMENT * factor)
    assert husband["human_life_value"] == expected
    assert husband["methods"]["human_life"]["term_life"] == expected


def test_survivor_pool_uses_debt_education_and_living_cost():
    profile = sample_family()
    gap = calculate_gap(profile)
    education = EDUCATION_PER_YEAR * (22 - 8)
    living = yuan(Decimal(400_000) * INCOME_REPLACEMENT * annuity_factor(14))
    expected_pool = 1_500_000 + education + living - 200_000
    assert gap["inputs"]["education_reserve"] == education
    assert gap["inputs"]["living_pv"] == living
    assert gap["inputs"]["survivor_pool"] == expected_pool
    shares = sum(item["methods"]["survivor"]["term_life"] for item in gap["members"])
    assert shares == expected_pool


def test_sample_plan_pdf_is_a_draft_between_8_and_12_pages(tmp_path):
    result = plan_family({}, "用示例家庭做家庭保障规划", use_sample=True)
    assert result["complete"] is True
    assert result["plan"]["compliance"]["ok"] is True
    path = build_pdf(result["plan"], tmp_path / "draft.pdf")
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    assert 8 <= len(reader.pages) <= 12
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "草稿，不得发给客户" in text
    assert "若需替换已有保单，请勿先退保" in text
    assert "示例费率，非真实报价" in text
    assert "持牌中介顾问" in text
    assert "佣金" in text


def test_match_uses_rate_table_not_a_guess():
    gap = calculate_gap(sample_family())
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    options = screen_rates(
        category="定期寿险",
        age=35,
        gender="男",
        target_coverage=husband["recommended"]["term_life"],
    )
    assert options
    assert options[0]["premium"] == min(item["premium"] for item in options)
    assert "示例费率" in options[0]["rate_note"]
    picked = match_member(husband)
    assert any(item["category"] == "定期寿险" and item["status"] == "matched" for item in picked)
    allocation = allocate_budget(picked, gap["premium_budget"])
    assert allocation["spent"] <= gap["premium_budget"]


def test_compliance_blocks_real_company_wording():
    plan = {
        "sample": True,
        "methods": ["double_ten", "human_life", "survivor"],
        "statements": standard_statements(draft=True) + ["请购买中国平安的产品"],
        "advisor_name": "",
    }
    result = check_plan(plan, draft=True)
    assert result["ok"] is False


def test_compliance_scans_reasons_and_highlights():
    plan = {
        "sample": True,
        "methods": ["double_ten", "human_life", "survivor"],
        "statements": standard_statements(draft=True),
        "advisor_name": "",
        "allocation": {
            "kept": [{"reason": "这款推荐购买", "highlights": ["保障说明"]}],
            "deferred": [],
        },
    }
    result = check_plan(plan, draft=True)
    assert result["ok"] is False
    assert any(item["id"] == "no_sales_claim" and not item["pass"] for item in result["items"])
