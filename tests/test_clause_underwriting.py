from insurance_assistant.clause_compare import compare_clauses
from insurance_assistant.evalkit import load_queries
from insurance_assistant.rule_router import classify_rule, is_clause_compare, is_underwriting_screen
from insurance_assistant.underwriting import CN_COMPLIANCE, HK_COMPLIANCE, screen_underwriting

CN_CLAUSE = "示例条款对比：请把澄安守护终身重疾险、锦川多次赔终身重疾险和望舒优选定期重疾险做条款横向对比。"
HK_CLAUSE = "示例條款對比：請把青洲危疾保（演示）、石澳危疾計劃（演示）和維港多重危疾（演示）做條款橫向對比。"
CN_UW = "示例核保初筛：甲状腺结节 TI-RADS 3级、乳腺结节、轻度脂肪肝。旧保单体检：已有重疾30万，没有定期寿险，也没有百万医疗。"
HK_UW = "示例核保初篩：甲狀腺結節 TI-RADS 3級、輕度脂肪肝、原發性高血壓1級。舊保單體檢：已有危疾，沒有定期人壽，也沒有高端醫療。"
OLD_COMPARE = "比较一下澄安守护终身重疾险和锦川多次赔终身重疾险的保费"
OLD_UNDERWRITE = "核保不通过之后，接下来流程上会怎样？"


def test_new_intents_do_not_steal_the_old_baseline():
    assert classify_rule(CN_CLAUSE).effective_intents == ["clause_compare"]
    assert classify_rule(HK_CLAUSE).effective_routes == [("insurance", "clause_compare")]
    assert classify_rule(CN_UW).effective_intents == ["underwriting_screen"]
    assert classify_rule(HK_UW).effective_routes == [("insurance", "underwriting_screen")]
    old_compare = classify_rule(OLD_COMPARE)
    assert "clause_compare" not in old_compare.effective_intents
    assert not is_clause_compare(OLD_COMPARE)
    old_uw = classify_rule(OLD_UNDERWRITE)
    assert old_uw.effective_intents == ["sales_process"]
    assert not is_underwriting_screen(OLD_UNDERWRITE)
    stolen = [
        row["id"]
        for row in load_queries()
        if (is_clause_compare(row["query"]) and "clause_compare" not in row["intents"])
            or (is_underwriting_screen(row["query"]) and "underwriting_screen" not in row["intents"])
    ]
    assert stolen == []


def test_clause_table_highlights_only_real_differences():
    table = compare_clauses(CN_CLAUSE, market="cn")
    assert len(table["columns"]) == 3
    by_label = {row["label"]: row for row in table["rows"]}
    assert by_label["示例年缴"]["diff"] is True
    assert by_label["等待期"]["diff"] is False
    assert by_label["保障期限"]["diff"] is True
    assert "不是报价" in table["lead"]
    blob = str(table)
    for name in ("友邦", "中国平安", "中国人寿"):
        assert name not in blob

    hk = compare_clauses(HK_CLAUSE, market="hk", currency="HKD")
    assert hk["market"] == "hk"
    assert hk["columns"][0]["company"]
    assert any(row["diff"] for row in hk["rows"])
    usd = compare_clauses(HK_CLAUSE, market="hk", currency="USD")
    premium = next(row for row in usd["rows"] if row["key"] == "premium")
    assert all(cell.startswith("US$") for cell in premium["cells"])


def test_underwriting_cards_state_limits_and_policy_gaps():
    cn = screen_underwriting(CN_UW, market="cn")
    labels = [item["label"] for item in cn["findings"]]
    assert "甲状腺结节 TI-RADS 3级" in labels
    assert "乳腺结节" in labels
    assert "轻度脂肪肝" in labels
    thyroid = cn["findings"][0]
    likely = {item["label"] for item in thyroid["outcomes"] if item["likely"]}
    assert "加费" in likely
    assert "除外" in likely
    assert "拒保" not in likely
    assert "甲状腺超声" in thyroid["reports"]
    assert cn["policy"]["title"] == "旧保单体检"
    assert any("定期寿险" in gap for gap in cn["policy"]["gaps"])
    assert any("百万医疗" in gap for gap in cn["policy"]["gaps"])
    assert cn["compliance"] == CN_COMPLIANCE
    assert "严禁引导客户隐瞒健康告知" in cn["compliance"]
    assert "切勿先行退保" in cn["compliance"]

    hk = screen_underwriting(HK_UW, market="hk")
    assert hk["compliance"] == HK_COMPLIANCE
    assert any(item["label"].startswith("甲狀腺") for item in hk["findings"])
    assert any(item["label"].startswith("原發性高血壓") for item in hk["findings"])
    assert any("定期人壽" in gap for gap in hk["policy"]["gaps"])
    assert "切勿先行退保" in hk["compliance"]
    mild = screen_underwriting("体检异常：轻度脂肪肝", market="cn")
    liver = mild["findings"][0]
    assert next(item for item in liver["outcomes"] if item["code"] == "standard")["likely"] is True
    note = "示例，非核保规则，以保险公司核保为准"
    assert all(note in outcome["note"] for finding in cn["findings"] for outcome in finding["outcomes"])
    assert cn["policy"]["source_note"] == note
