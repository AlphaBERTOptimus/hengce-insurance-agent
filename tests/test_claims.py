from insurance_assistant.claims.guide import CN_COMPLIANCE, HK_COMPLIANCE, answer_claims
from insurance_assistant.evalkit import load_queries
from insurance_assistant.rule_router import classify_rule, is_claims_qa

CN_FLOW = "重疾、百万医疗、意外和定寿的理赔流程怎么走？住院理赔、重疾确诊、意外门急诊和身故理赔分别要准备哪些材料？"
CN_PITFALL = "等待期内确诊或既往症怎么处理？免赔额和医保报销顺序怎么算？理赔时效和异议申诉流程是什么？"
HK_FLOW = "香港高端醫療、自願醫保和危疾的理賠流程如何走？住院預批（Pre-authorization）與直付要注意什麼？理賠單據清單有哪些？"
HK_PITFALL = "等候期及已有病症（Pre-existing condition）的常見界線是什麼？索償時限怎麼算？"

KEPT_ON_OLD_INTENTS = (
    "出险后理赔要准备什么？",
    "比较一下样本库里的医疗险等待期，以及理赔一般要哪些材料",
    "等待期短于60天的医疗险",
    "澄安守护终身重疾险的等待期、免责和亮点是什么？",
)


def test_claims_routes_for_both_markets_and_leaves_old_claim_wording():
    for query in (CN_FLOW, CN_PITFALL, HK_FLOW, HK_PITFALL):
        decision = classify_rule(query)
        assert decision.effective_intents == ["claims_qa"], query
        assert decision.effective_routes == [("insurance", "claims_qa")]
        assert is_claims_qa(query)
    for query in KEPT_ON_OLD_INTENTS:
        decision = classify_rule(query)
        assert "claims_qa" not in decision.effective_intents, query
        assert not is_claims_qa(query)
    stolen = [
        row["id"]
        for row in load_queries()
        if is_claims_qa(row["query"]) and "claims_qa" not in row["intents"]
    ]
    assert stolen == []


def test_claims_cards_are_structured_and_do_not_promise_payment():
    cn = answer_claims(CN_FLOW, market="cn")
    assert [step["title"] for step in cn["steps"]] == ["报案", "备齐材料", "递交审核", "结案给付"]
    assert [group["scene"] for group in cn["documents"]] == ["医疗住院", "重疾确诊", "意外门急诊", "身故理赔"]
    assert cn["compliance"] == CN_COMPLIANCE
    assert "不构成理赔承诺" in cn["compliance"]
    assert len(cn["lead"]) < 80

    pitfall = answer_claims(CN_PITFALL, market="cn")
    titles = [item["title"] for item in pitfall["pitfalls"]]
    assert "等待期与既往症" in titles
    assert "免赔额和医保顺序" in titles
    assert "理赔时效和异议" in titles
    timeline = next(item["text"] for item in pitfall["pitfalls"] if item["title"] == "理赔时效和异议")
    assert "第二十三条" in timeline
    assert "三十日内" in timeline
    assert "另有约定" in timeline
    assert "法定期限" not in timeline
    assert "先按当地医保规则结算" in pitfall["pitfalls"][1]["text"]

    hk = answer_claims(HK_FLOW, market="hk")
    assert hk["market"] == "hk"
    assert [step["title"] for step in hk["steps"]] == ["索償通知", "備齊單據", "遞交審核", "結案給付"]
    assert any(group["scene"] == "危疾確診" for group in hk["documents"])
    assert any(item["title"] == "住院預批與直付" for item in hk["pitfalls"])
    assert hk["compliance"] == HK_COMPLIANCE
    assert "不構成理賠承諾" in hk["compliance"]

    deadline = answer_claims(HK_PITFALL, market="hk")
    assert any("Pre-existing" in item["text"] or "已有病症" in item["title"] for item in deadline["pitfalls"])
    assert any(item["title"] == "索償時限" for item in deadline["pitfalls"])
    blob = str(cn) + str(hk)
    for name in ("友邦", "中国平安", "中國人壽", "保誠"):
        assert name not in blob
