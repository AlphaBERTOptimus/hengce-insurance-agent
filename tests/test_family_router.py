import re

from insurance_assistant.evalkit import load_queries, score
from insurance_assistant.rule_router import classify_rule, is_family_plan

FAMILY_CASES = [
    ("帮我做一份家庭保障规划", ["family_plan"], False),
    ("用示例家庭做家庭保障规划", ["family_plan"], False),
    ("三口之家的保障缺口怎么算", ["family_plan"], False),
    ("按双十原则看看这个家庭的保额", ["family_plan"], False),
    ("生命价值法算一下家庭保障", ["family_plan"], False),
    ("遗属需求法下房贷要配多少定期寿险", ["family_plan"], False),
    ("家庭年收入40万，帮我做保障规划", ["family_plan"], False),
    ("家庭画像还缺什么", ["family_plan"], False),
    ("这个保障规划报告能发给客户吗", ["family_plan"], False),
    ("规划家庭的重疾和医疗", ["family_plan"], False),
    ("基金定投怎么做家庭保障", ["global_refusal"], False),
    ("保障期限是一年的产品里，保费低于500的", ["product_research"], False),
    ("预算卡在五千以下，想看重病保障，另外购买步骤也讲讲", ["product_research", "business_process"], False),
]


def test_family_plan_routes_and_does_not_steal_insurance_filters():
    for query, intents, clarify in FAMILY_CASES:
        decision = classify_rule(query)
        assert decision.needs_clarification is clarify, query
        assert decision.effective_intents == intents, query
        if "family_plan" in intents:
            assert decision.effective_routes == [("insurance", "family_plan")]
            assert is_family_plan(query)
        else:
            assert not is_family_plan(query)
            assert decision.effective_routes == [
                ("insurance", intent) for intent in decision.effective_intents
            ]


def test_original_queries_do_not_regress():
    """The pre-expansion ids (q01-q66, f01-f41, w01-w40, x01-x06) keep their baseline."""
    original = re.compile(r"^(q0[1-9]|q[1-5][0-9]|q6[0-6]|f0[1-9]|f[1-3][0-9]|f4[01]|w0[1-9]|w[1-3][0-9]|w40|x0[1-6])$")
    rows = [
        row
        for row in load_queries()
        if original.match(row["id"]) and not str(row["id"]).startswith("fp")
    ]
    assert len(rows) == 153
    preds = []
    for row in rows:
        decision = classify_rule(row["query"])
        preds.append(
            {
                "intents": [] if decision.needs_clarification else decision.intents,
                "needs_clarification": decision.needs_clarification,
                "domains": [] if decision.needs_clarification else decision.domains,
                "routes": [f"{d}:{i}" for d, i in decision.effective_routes],
            }
        )
    metrics = score(rows, preds)
    assert metrics["correct"] == 153
