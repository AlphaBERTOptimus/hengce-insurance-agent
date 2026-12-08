"""单人缺口测算：公式样例、话术抽取和文案模板。"""
from insurance_assistant.family.advisor_gap import (
    SAMPLE_EXPECTED, SAMPLE_SLOTS, calculate, extract_slots, missing_required,
    validate, run,
)


def test_sample_formulas():
    result = calculate(SAMPLE_SLOTS, age=35)
    for key, expected in SAMPLE_EXPECTED.items():
        assert result["items"][key]["gap"] == expected, key
    assert result["items"]["life"]["need"] == 500
    assert result["items"]["annuity"]["need"] == 350
    assert result["items"]["ci"]["need"] == 180


def test_slot_parsing_labels():
    slots = extract_slots("年收入50万，支出20万，60岁退休，寿险100，年金10，重疾30，医疗0，意外50")
    assert int(slots["annual_income"]) == 50
    assert int(slots["retire_age"]) == 60
    assert int(slots["acc_cov"]) == 50


def test_unit_conversion():
    from decimal import Decimal

    from insurance_assistant.family.advisor_gap import _to_wan, extract_slots, validate
    assert _to_wan("500000元") == 50
    assert _to_wan("50w") == 50
    assert _to_wan("50万元") == 50
    assert _to_wan("50") == 50
    assert _to_wan("8千") == Decimal("0.8")
    assert _to_wan("8000元") == Decimal("0.8")
    slots = extract_slots("收入8000元，支出5000元，60岁退休")
    assert slots["annual_income"] == Decimal("0.8")
    assert slots["annual_expense"] == Decimal("0.5")
    warned = validate({"annual_income": 10001, "annual_expense": 20, "retire_age": 60}, age=35)
    assert any("1 亿" in item for item in warned)
    exact = validate({"annual_income": 10000, "annual_expense": 20, "retire_age": 60}, age=35)
    assert not any("1 亿" in item for item in exact)


def test_validation_and_missing():
    assert missing_required({"annual_income": 50}) == ["annual_expense", "retire_age"]
    assert any("50–70" in e for e in validate({"annual_income": 50, "annual_expense": 20, "retire_age": 45}, age=35))
    assert validate({"annual_income": 50, "annual_expense": 20, "retire_age": 60}, age=35) == []


def test_full_run_text():
    out = run("张先生", 35, dict(SAMPLE_SLOTS))
    assert "【张先生 · 保险保障缺口测算结果】" in out["text"]
    assert "寿险" in out["text"] and "400万元" in out["text"]
    assert "不构成投保建议" in out["text"]


def test_zero_gap_item():
    slots = dict(SAMPLE_SLOTS, med_cov=200)
    out = run("张先生", 35, slots)
    assert "保障充足（应备200万元，已备200万元）" in out["text"]
