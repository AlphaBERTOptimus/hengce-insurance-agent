from decimal import Decimal

from insurance_assistant.family.gap import calculate_gap
from insurance_assistant.family.hk import (
    REAL_NAMES,
    illustration_rows,
    load_hk_catalog,
    match_hk_member,
    sample_hk_family,
)
from insurance_assistant.family.money import convert_amount
from insurance_assistant.family.pdf_report import build_pdf
from insurance_assistant.family.planner import plan_family
from insurance_assistant.family.profile import sample_family


def test_fx_uses_the_stated_rate_and_refuses_cny():
    assert convert_amount(7_800, "HKD", "USD") == 1_000
    assert convert_amount(1_000, "USD", "HKD") == 7_800
    assert convert_amount(1_200_000, "HKD", "HKD") == 1_200_000
    assert convert_amount(1_200_000, "HKD", "USD") == int((Decimal(1_200_000) / Decimal("7.8")).quantize(Decimal("1")))
    try:
        convert_amount(100, "CNY", "USD")
    except ValueError:
        return
    raise AssertionError("CNY must stay outside the Hong Kong converter")


def test_hk_sample_gap_is_deterministic_and_cn_budget_is_unchanged():
    profile = sample_hk_family()
    assert profile["household_income"] == 1_200_000
    assert profile["mortgage"] == 4_500_000
    assert profile["liquid_assets"] == 800_000
    assert [item["age"] for item in profile["members"]] == [36, 34, 6]
    gap = calculate_gap(profile, market="hk")
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    assert gap["premium_budget"] == 120_000
    assert gap["inputs"]["education_reserve"] == 80_000 * (22 - 6)
    assert husband["methods"]["double_ten"]["term_life"] == 720_000 * 10
    assert husband["recommended"]["medical"] == 4_000_000
    assert calculate_gap(sample_family())["premium_budget"] == 40_000


def test_illustration_is_a_fixed_formula_not_a_promise():
    rows = illustration_rows(18_000, 20)
    assert [row["year"] for row in rows] == [10, 20, 30]
    assert rows[0]["premiums_paid"] == 180_000
    assert rows[0]["zero_rate_cash_value"] < rows[0]["illustrated_cash_value"]
    assert "並非保證回報" in rows[0]["assumption"]
    again = illustration_rows(18_000, 20)
    assert again == rows


def test_hk_catalog_is_fictional_and_covers_the_five_lines():
    document = load_hk_catalog()
    products = document["products"]
    assert 12 <= len(products) <= 20
    categories = {item["category"] for item in products}
    assert categories == {"定期人壽", "危疾保險", "高端醫療", "意外保障", "多元貨幣儲蓄"}
    blob = document["disclaimer"] + "".join(item["name"] + item["company"] for item in products)
    for name in REAL_NAMES:
        assert name not in blob
    assert all(item["fictional"] and item["sample"] for item in products)
    savings = [item for item in products if item["category"] == "多元貨幣儲蓄"]
    assert savings
    assert all(set(item["policy_currencies"]) == {"HKD", "USD"} for item in savings)


def test_match_picks_the_lowest_example_premium():
    gap = calculate_gap(sample_hk_family(), market="hk")
    husband = next(item for item in gap["members"] if item["role"] == "丈夫")
    picked = match_hk_member(husband)
    life = next(item for item in picked if item["category"] == "定期人壽")
    assert life["status"] == "matched"
    assert "示例費率" in life["rate_note"]


def test_hk_plan_pdf_is_traditional_and_does_not_replace_the_mainland_plan(tmp_path):
    hk = plan_family({}, "用示例家庭做家庭保障规划", use_sample=True, market="hk", currency="HKD")
    assert hk["complete"] is True
    assert hk["plan"]["market"] == "hk"
    assert hk["plan"]["currency"] == "HKD"
    assert hk["plan"]["base_currency"] == "HKD"
    assert hk["plan"]["compliance"]["ok"] is True
    assert hk["plan"]["allocation"]["spent"] <= hk["plan"]["gap"]["premium_budget"]
    assert len(hk["plan"]["comparisons"]["critical"]) == 3
    assert len(hk["plan"]["comparisons"]["savings"]) == 3
    assert "不得發給客戶" in hk["answer"]

    path = build_pdf(hk["plan"], tmp_path / "hk.pdf")
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    assert 8 <= len(reader.pages) <= 14
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    flat = " ".join(text.split())
    assert "草稿，不得發給客戶" in text
    assert "Benefit Illustration" in flat
    assert "切勿先行退保" in text
    assert "持牌顧問確認與簽署欄" in text
    assert "1 USD = 7.8 HKD" in text
    assert "並非保證回報" in text
    for name in ("友邦", "保誠", "宏利", "中國平安"):
        assert name not in text

    mainland = plan_family({}, "用示例家庭做家庭保障规划", use_sample=True)
    assert mainland["plan"].get("market") != "hk"
    assert mainland["plan"]["gap"]["premium_budget"] == 40_000
    assert "不要发给客户" in mainland["answer"]
