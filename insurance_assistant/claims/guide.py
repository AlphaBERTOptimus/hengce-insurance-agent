"""Structured claims guidance for licensed advisors.

Lists are fixed demo copy. They are not a claim decision and not a legal opinion.
"""

from __future__ import annotations

CN_COMPLIANCE = (
    "理赔指引仅供持牌顾问内部辅助参考，最终理赔结论以承保公司正式核赔通知书及保单条款为准，"
    "不构成理赔承诺或法律意见。"
)
HK_COMPLIANCE = (
    "理賠指引僅供持牌顧問內部輔助參考，最終理賠結論以承保公司正式核賠通知書及保單條款為準，"
    "不構成理賠承諾或法律意見。"
)

CN_STEPS = [
    {"title": "报案", "detail": "出险后尽快通知承保公司，记下报案号和受理人。"},
    {"title": "备齐材料", "detail": "按险种和场景准备病历、发票和身份证明，缺件会拉长审核。"},
    {"title": "递交审核", "detail": "材料交给核赔。需要调查或补件时，以承保公司通知为准。"},
    {"title": "结案给付", "detail": "给付或拒赔都以正式核赔通知书为准，不同意可按通知书载明的途径异议。"},
]
HK_STEPS = [
    {"title": "索償通知", "detail": "出險後盡快通知持牌顧問或承保公司，保留報案編號。"},
    {"title": "備齊單據", "detail": "按險種準備醫療報告、收據和身份證明。住院直付通常要先看預批。"},
    {"title": "遞交審核", "detail": "單據交給承保公司。補件期限以對方通知為準，不要自行假設已獲賠。"},
    {"title": "結案給付", "detail": "賠償或拒賠以正式核賠通知書為準，時限和上訴途徑看通知書。"},
]

CN_DOCS = {
    "medical": {
        "scene": "医疗住院",
        "items": ["被保险人和申请人身份证明", "病历、出院小结和诊断证明", "费用清单和发票原件", "医保结算单（如已走医保）", "理赔申请书和银行账户"],
    },
    "critical": {
        "scene": "重疾确诊",
        "items": ["病理或专科检查报告", "诊断证明和完整病历", "身份证明及银行卡", "理赔申请书", "与条款病种定义对应的检查指标"],
    },
    "accident": {
        "scene": "意外门急诊",
        "items": ["门急诊病历和诊断", "意外经过说明", "发票和费用清单", "有关部门证明（交通事故、公安记录等，如适用）", "身份证明"],
    },
    "death": {
        "scene": "身故理赔",
        "items": ["死亡证明或户籍注销证明", "受益人身份证明和关系证明", "理赔申请书和银行账户", "保单资料", "意外身故时的事故证明"],
    },
}
HK_DOCS = {
    "medical": {
        "scene": "住院索償",
        "items": ["受保人及申請人身份證明", "出院摘要或醫療報告", "收據正本及分項收費單", "預批編號（如已申請直付）", "索償表格及收款戶口"],
    },
    "critical": {
        "scene": "危疾確診",
        "items": ["病理或專科檢查報告", "主診醫生診斷證明", "完整病歷", "身份證明及索償表格", "與保單病症定義對應的檢查結果"],
    },
    "accident": {
        "scene": "意外門診",
        "items": ["門診記錄和診斷", "意外經過說明", "收據及收費明細", "警方或有關方面報告（如適用）", "身份證明"],
    },
    "death": {
        "scene": "身故索償",
        "items": ["死亡證明", "受益人身份及關係證明", "索償表格和收款戶口", "保單資料", "意外身故時的事故報告"],
    },
}

CN_PITFALLS = {
    "waiting": {
        "title": "等待期与既往症",
        "text": "等待期内确诊，多数医疗和重疾合同不赔该次疾病。投保前已有的疾病，按条款看是否除外、是否经过健康告知。不要把「买了就能赔」说成结论。",
    },
    "deductible": {
        "title": "免赔额和医保顺序",
        "text": "演示口径：先按当地医保规则结算，剩余合理且必要的费用再进入商业医疗险；免赔额通常只计算进入商业医疗险的部分。是否能报、报多少，以该张保单的免赔额、比例和医院范围为准。",
    },
    "timeline": {
        "title": "理赔时效和异议",
        "text": "《中华人民共和国保险法》第二十三条：保险人收到赔偿或者给付保险金的请求后，应当及时作出核定；情形复杂的，应当在三十日内作出核定，但合同另有约定的除外。材料是否齐全、是否需要调查，以承保公司通知为准。异议要在核赔通知书写明的期限内书面提出。",
    },
    "general": {
        "title": "常见踩坑",
        "text": "发票不是病历，诊断证明不能代替条款里的病种定义。受益人未指定、账户名不一致、医院不在合同范围内，都会卡住给付。",
    },
    "preauth": {
        "title": "预授权",
        "text": "内地演示库不把直付写成默认服务。若某张保单写了直付或垫付，仍以该合同和医院网络为准。",
    },
}
HK_PITFALLS = {
    "waiting": {
        "title": "等候期與已有病症",
        "text": "等候期內確診，醫療和危疾合同多數不賠該次病症。Pre-existing condition 是否除外、有沒有披露，要看投保時的健康聲明和保單特別條款，不能靠口頭保證。",
    },
    "deductible": {
        "title": "自付額與賠償順序",
        "text": "演示口徑：自願醫保和高端醫療的自付額、共付比例、醫院網絡各不相同。先看保單是否接受該醫院，再看費用是否屬於保障表。這不是官方利益說明書。",
    },
    "timeline": {
        "title": "索償時限",
        "text": "單據齊備後的核定時間以保單約定和核賠通知為準。異議要在核賠通知書寫明的期限內提出。",
    },
    "general": {
        "title": "常見踩坑",
        "text": "收據不是醫療報告。診斷名稱對不上保單病症定義、受益人資料不符、醫院不在網絡內，都會令索償停下來。",
    },
    "preauth": {
        "title": "住院預批與直付",
        "text": "Pre-authorization 通過，只表示按當時資料可以安排直付或擔保，不是已經賠付。未預批而先入院，多數要先墊付，再交齊單據索償。預批被拒也不等於日後一定拒賠。",
    },
}


def answer_claims(query: str, *, market: str = "cn") -> dict:
    """Return card data. `market` selects language; the query only selects topics."""
    use_hk = market == "hk" or _looks_traditional(query)
    topics = _topics(query)
    docs = HK_DOCS if use_hk else CN_DOCS
    pitfalls = HK_PITFALLS if use_hk else CN_PITFALLS
    scenes = [key for key in ("medical", "critical", "accident", "death") if key in topics]
    notes = [key for key in ("waiting", "deductible", "timeline", "preauth") if key in topics]
    if not notes:
        notes = ["general"]
    if "preauth" in topics and "general" not in notes and use_hk:
        pass
    return {
        "market": "hk" if use_hk else "cn",
        "topics": topics,
        "lead": _lead(topics, use_hk),
        "steps": HK_STEPS if use_hk else CN_STEPS,
        "documents": [docs[key] for key in scenes],
        "pitfalls": [pitfalls[key] for key in notes],
        "compliance": HK_COMPLIANCE if use_hk else CN_COMPLIANCE,
    }


def _lead(topics: list[str], use_hk: bool) -> str:
    if use_hk:
        if "preauth" in topics:
            return "已按演示規則整理香港住院索償和預批要點。下面是步驟、單據和界線，不能當成已獲賠。"
        if "waiting" in topics or "timeline" in topics:
            return "已按演示規則整理等候期、已有病症和索償時限。結論仍以核賠通知書及保單條款為準。"
        return "已按演示規則整理這次索償的步驟和單據。最終是否賠償，以承保公司正式核賠通知書為準。"
    if "waiting" in topics or "deductible" in topics or "timeline" in topics:
        return "已按演示规则整理等待期、免赔顺序和异议路径。这些不是核赔结论。"
    return "已按演示规则整理这次理赔的步骤和材料。最终是否给付，以承保公司正式核赔通知书为准。"


def _topics(query: str) -> list[str]:
    found: list[str] = []

    def add(topic: str) -> None:
        if topic not in found:
            found.append(topic)

    if any(token in query for token in ("等待期", "等候期", "既往症", "已有病症", "Pre-existing", "pre-existing")):
        add("waiting")
    if any(token in query for token in ("免赔", "自付額", "医保", "報銷順序", "报销顺序")):
        add("deductible")
    if any(token in query for token in ("时效", "時限", "申诉", "申訴", "異議", "异议")):
        add("timeline")
    if any(token in query for token in ("预批", "預批", "直付", "Pre-authorization", "pre-authorization")):
        add("preauth")
    if any(token in query for token in ("身故", "定寿", "定期人壽", "定期寿")):
        add("death")
    if any(token in query for token in ("意外", "门急诊", "門診", "門急")):
        add("accident")
    if any(token in query for token in ("重疾", "危疾")):
        add("critical")
    if any(token in query for token in ("住院", "医疗", "醫療", "自願醫保", "百万医疗", "高端")):
        add("medical")
    if not any(topic in found for topic in ("medical", "critical", "accident", "death")):
        if not found:
            add("medical")
            add("critical")
    return found


def _looks_traditional(query: str) -> bool:
    return any(token in query for token in ("理賠", "索償", "預批", "等候期", "單據", "自願醫保", "已有病症"))
