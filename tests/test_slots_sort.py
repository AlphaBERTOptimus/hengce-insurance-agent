from insurance_assistant.slots import extract_screen_args


def test_sort_follows_the_field_the_user_named():
    by_coverage = extract_screen_args("保额最高的重疾险")
    assert by_coverage["sort_by"] == "coverage_amount"
    assert by_coverage["sort_order"] == "desc"

    by_premium = extract_screen_args("保费最低的医疗险")
    assert by_premium["sort_by"] == "annual_premium"
    assert by_premium["sort_order"] == "asc"

    default = extract_screen_args("有哪些重疾险")
    assert default["sort_by"] == "annual_premium"
    assert default["sort_order"] == "asc"
