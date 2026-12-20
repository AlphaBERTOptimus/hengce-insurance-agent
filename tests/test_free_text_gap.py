"""Free-text family gap questions: routing, parsing, and existing-cover deduction."""

from insurance_assistant.family.planner import plan_family
from insurance_assistant.family.profile import empty_profile, merge_utterance, missing_question
from insurance_assistant.rule_router import classify_rule

EXAMPLE_1 = "帮我做下家庭保险缺口计算，我38岁，年收入30万，家庭年收入50万，孩子10岁，房贷100万，我已经买了百万医疗险，还需要买什么？"
EXAMPLE_2 = "帮我做家庭保险缺口计算：我38岁女，年收入30万；丈夫40岁男，年收入20万；儿子10岁。房贷100万，我已经买了百万医疗险，还需要买什么？"
WEAK_CUE = "我38岁，年收入30万，已经买了百万医疗险，还需要买什么？"
PER_MEMBER = "帮我做家庭保险缺口计算。我32岁女，年收入15万；丈夫34岁男，年收入25万。房贷200万。我重疾20万，丈夫定寿80万，儿子6岁意外10万。没有百万医疗。还缺什么保险？"
HOUSEHOLD_ONLY = "帮我算保障缺口。家庭年收入60万，我40岁男，妻子38岁女，没有负债，没有保障。还需要买什么？"
MISSING_DEBT = "帮我做家庭保险缺口计算：我36岁女，年收入20万，没有保障。还需要买什么？"
BUDGET = "帮我做家庭保险缺口计算：本人45岁男，年收入40万，家庭年收入40万，没有负债，没有保障，有社保，年预算8000元。还需要买什么？"
CLASSIC = "丈夫35岁男，年收入25万；妻子33岁女，年收入15万；女儿8岁。家庭年收入40万。房贷150万。没有保障。"


def _member(profile: dict, role: str) -> dict:
    return next(item for item in profile["members"] if item["role"] == role)


def _products(result: dict) -> list[dict]:
    allocation = result["plan"]["allocation"]
    return list(allocation["kept"]) + list(allocation["deferred"])


def test_gap_phrasing_routes_to_family_plan_even_with_existing_medical():
    for query in (EXAMPLE_1, EXAMPLE_2, WEAK_CUE, PER_MEMBER, HOUSEHOLD_ONLY):
        decision = classify_rule(query)
        assert decision.needs_clarification is False, query
        assert decision.effective_intents == ["family_plan"], query
        assert decision.effective_routes == [("insurance", "family_plan")], query
    screen = classify_rule("30岁能买、含豁免、保额不低于30万的终身重疾")
    assert screen.effective_intents == ["product_research"]
    assert screen.branch == "screen"
    insight = classify_rule("青禾百万医疗险的年缴保费和等待期？")
    assert insight.effective_intents == ["product_research"]
    assert insight.branch == "detail"
    assert "family_plan" not in insight.effective_intents


def test_example_1_parses_first_person_and_defaults_gender():
    profile = merge_utterance(empty_profile(), EXAMPLE_1)
    assert missing_question(profile) is None
    speaker = _member(profile, "本人")
    child = _member(profile, "孩子")
    assert speaker["age"] == 38
    assert speaker["gender"] == "女"
    assert speaker["gender_assumed"] is True
    assert speaker["annual_income"] == 300_000
    assert speaker["existing_medical"] is True
    assert child["age"] == 10
    assert child["is_child"] is True
    assert child["existing_medical"] is False
    assert profile["household_income"] == 500_000
    assert profile["mortgage"] == 1_000_000
    assert any("差额20万" in note for note in profile["notes"])
    assert any("女性费率" in note for note in profile["notes"])


def test_example_1_answer_drops_covered_medical_and_keeps_other_gaps():
    result = plan_family({}, EXAMPLE_1)
    assert result["complete"] is True
    answer = result["answer"]
    assert "医疗已覆盖，不再推荐" in answer
    assert "孩子" in answer and "医疗缺口200万" in answer
    assert "草稿还带着水印，确认前不要发给客户" in answer
    assert "示例费率，非真实报价" in answer
    assert "不涉及保费收取或佣金" in answer
    speaker = next(item for item in result["plan"]["gap"]["members"] if item["role"] == "本人")
    child = next(item for item in result["plan"]["gap"]["members"] if item["role"] == "孩子")
    assert speaker["recommended"]["medical"] == 0
    assert speaker["methods"]["double_ten"]["term_life"] == 3_000_000
    assert child["recommended"]["medical"] == 2_000_000
    matched = _products(result)
    assert not any(item["role"] == "本人" and item["category"] == "医疗险" for item in matched)
    assert any(item["role"] == "孩子" and item["category"] == "医疗险" for item in matched)
    assert all(item["premium"] for item in matched)


def test_example_2_parses_mixed_family_and_does_not_screen_medical():
    profile = merge_utterance(empty_profile(), EXAMPLE_2)
    assert missing_question(profile) is None
    assert _member(profile, "本人")["gender"] == "女"
    assert _member(profile, "本人")["gender_assumed"] is False
    assert _member(profile, "本人")["annual_income"] == 300_000
    assert _member(profile, "本人")["existing_medical"] is True
    assert _member(profile, "丈夫")["age"] == 40
    assert _member(profile, "丈夫")["gender"] == "男"
    assert _member(profile, "丈夫")["annual_income"] == 200_000
    assert _member(profile, "丈夫")["existing_medical"] is False
    assert _member(profile, "儿子")["age"] == 10
    assert _member(profile, "儿子")["gender"] == "男"
    assert profile["household_income"] == 500_000
    assert any("相加" in note for note in profile["notes"])
    result = plan_family({}, EXAMPLE_2)
    assert result["complete"] is True
    answer = result["answer"]
    assert "本人（38岁，女）：医疗已覆盖，不再推荐" in answer
    assert "丈夫（40岁，男）：医疗缺口200万" in answer
    husband = next(item for item in result["plan"]["gap"]["members"] if item["role"] == "丈夫")
    assert husband["methods"]["double_ten"]["term_life"] == 2_000_000
    assert husband["recommended"]["medical"] == 2_000_000
    matched = _products(result)
    assert not any(item["role"] == "本人" and item["category"] == "医疗险" for item in matched)
    assert any(item["role"] == "丈夫" and item["category"] == "医疗险" for item in matched)


def test_existing_amounts_are_subtracted_per_member():
    profile = merge_utterance(empty_profile(), PER_MEMBER)
    assert _member(profile, "本人")["existing_ci"] == 200_000
    assert _member(profile, "丈夫")["existing_life"] == 800_000
    assert _member(profile, "儿子")["existing_accident"] == 100_000
    assert all(item["existing_medical"] is False for item in profile["members"])
    result = plan_family({}, PER_MEMBER)
    gap = {item["role"]: item for item in result["plan"]["gap"]["members"]}
    assert gap["丈夫"]["methods"]["double_ten"]["term_life"] == 2_500_000 - 800_000
    assert gap["本人"]["methods"]["double_ten"]["critical"] == 150_000 * 5 - 200_000
    assert gap["儿子"]["methods"]["double_ten"]["accident"] == 200_000 - 100_000
    assert gap["儿子"]["methods"]["double_ten"]["term_life"] == 0
    assert "医疗已覆盖" not in result["answer"]
    assert "已有20万，已从三种口径里扣除" in result["answer"]
    assert "已有80万，已从三种口径里扣除" in result["answer"]


def test_household_income_only_is_split_and_explained():
    profile = merge_utterance(empty_profile(), HOUSEHOLD_ONLY)
    assert missing_question(profile) is None
    assert profile["household_income"] == 600_000
    assert _member(profile, "本人")["annual_income"] == 300_000
    assert _member(profile, "妻子")["annual_income"] == 300_000
    assert _member(profile, "本人")["income_apportioned"] is True
    assert any("平均分" in note for note in profile["notes"])
    result = plan_family({}, HOUSEHOLD_ONLY)
    assert result["complete"] is True
    assert "平均分" in result["answer"]


def test_missing_debt_asks_only_for_that_hole():
    result = plan_family({}, MISSING_DEBT)
    assert result["complete"] is False
    assert "房贷或其他负债" in result["answer"]
    assert "请列出家庭成员" not in result["answer"]
    assert "丈夫35岁男" not in result["answer"]
    assert "家庭年收入是多少" not in result["answer"]
    profile = merge_utterance(result["profile"], "房贷80万")
    assert missing_question(profile) is None
    assert profile["mortgage"] == 800_000
    assert _member(profile, "本人")["age"] == 36


def test_budget_and_social_security_do_not_erase_the_medical_gap():
    result = plan_family({}, BUDGET)
    assert result["complete"] is True
    assert result["profile"]["social_security"] is True
    assert result["profile"]["annual_budget"] == 8000
    assert result["plan"]["gap"]["premium_budget"] == 8000
    speaker = result["plan"]["gap"]["members"][0]
    assert speaker["recommended"]["medical"] == 2_000_000
    assert "已记下有社保" in result["answer"]
    assert "8000元" in result["answer"]
    assert "不用家庭年收入的10%" in result["answer"]
    kept = result["plan"]["allocation"]["kept"]
    assert kept
    assert sum(item["premium"] for item in kept) <= 8000


def test_classic_template_still_completes_without_assumptions():
    profile = merge_utterance(empty_profile(), CLASSIC)
    assert missing_question(profile) is None
    assert profile["household_income"] == 400_000
    assert profile["mortgage"] == 1_500_000
    assert _member(profile, "丈夫")["annual_income"] == 250_000
    assert _member(profile, "妻子")["annual_income"] == 150_000
    daughter = _member(profile, "女儿")
    assert daughter["age"] == 8
    assert daughter["gender"] == "女"
    assert daughter["is_child"] is True
    assert daughter["gender_assumed"] is False
    assert profile["existing_known"] is True
    assert profile["notes"] == []


def test_follow_up_can_correct_an_assumed_gender():
    first = plan_family({}, EXAMPLE_1)
    decision = classify_rule("本人男，孩子男", history=[EXAMPLE_1])
    assert decision.effective_intents == ["family_plan"]
    second = plan_family(first["profile"], "本人男，孩子男")
    assert second["complete"] is True
    assert _member(second["profile"], "本人")["gender"] == "男"
    assert _member(second["profile"], "孩子")["gender"] == "男"
    assert _member(second["profile"], "本人")["gender_assumed"] is False
    assert "女性费率" not in second["answer"]
    assert _member(second["profile"], "本人")["existing_medical"] is True
    speaker = next(item for item in second["plan"]["gap"]["members"] if item["role"] == "本人")
    assert speaker["recommended"]["medical"] == 0
