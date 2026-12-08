"""Deterministic underwriting pre-screen and existing-policy check.

This never issues a cover decision. Likely outcomes are labeled demo patterns.
"""

from __future__ import annotations

CN_COMPLIANCE = (
    "本初筛仅供持牌顾问内部准备资料参考，不构成承保承诺或医疗建议，"
    "最终结论以承保公司正式核保结果为准；严禁引导客户隐瞒健康告知；若需替换旧保单切勿先行退保。"
)
HK_COMPLIANCE = (
    "本初篩僅供持牌顧問內部準備資料參考，不構成承保承諾或醫療建議，"
    "最終結論以承保公司正式核保結果為準；嚴禁引導客戶隱瞞健康告知；若需替換舊保單切勿先行退保。"
)

OUTCOME_LABELS = {
    "cn": {"standard": "标体", "loading": "加费", "exclude": "除外", "postpone": "延期", "decline": "拒保"},
    "hk": {"standard": "標準體", "loading": "加費", "exclude": "除外", "postpone": "延期", "decline": "拒保"},
}
SOURCE_NOTE = {
    "cn": "示例，非核保规则，以保险公司核保为准",
    "hk": "示例，非核保規則，以保險公司核保為準",
}


def screen_underwriting(query: str, *, market: str = "cn") -> dict:
    use_hk = market == "hk" or any(token in query for token in ("核保初篩", "甲狀腺", "舊保單", "高血壓"))
    if market == "cn" and not any(token in query for token in ("核保初篩", "甲狀腺", "舊保單")):
        use_hk = False
    language = "hk" if use_hk else "cn"
    findings = _findings(query, language)
    policy = _policy(query, language)
    if language == "hk":
        lead = "已按演示規則整理核保關注點和舊保單盲區。下面的口徑不是承保結論。"
    else:
        lead = "已按演示规则整理核保关注点和旧保单盲区。下面的口径不是承保结论。"
    if not findings and policy is None:
        findings = _findings("甲状腺结节", language)
    return {
        "market": language,
        "lead": lead,
        "findings": findings,
        "policy": policy,
        "compliance": HK_COMPLIANCE if language == "hk" else CN_COMPLIANCE,
    }


def _badge(language: str, code: str, likely: bool, note: str) -> dict:
    marker = SOURCE_NOTE[language]
    if marker not in note:
        note = note.rstrip("。") + "。" + marker
    return {"code": code, "label": OUTCOME_LABELS[language][code], "likely": likely, "note": note, "source_note": marker}


def _findings(query: str, language: str) -> list[dict]:
    found = []
    if any(token in query for token in ("甲状腺", "甲狀腺", "TI-RADS", "TIRADS")):
        found.append(_thyroid(query, language))
    if any(token in query for token in ("乳腺结节", "乳腺結節", "乳腺")):
        found.append(_breast(language))
    if "脂肪肝" in query:
        found.append(_fatty_liver(query, language))
    if any(token in query for token in ("小三阳", "小三陽", "乙肝")):
        found.append(_hepatitis(language))
    if any(token in query for token in ("高血压", "高血壓")):
        found.append(_hypertension(query, language))
    return found


def _thyroid(query: str, language: str) -> dict:
    grade3 = any(token in query for token in ("TI-RADS 3", "TI-RADS3", "3级", "3級"))
    label = "甲状腺结节 TI-RADS 3级" if language == "cn" else "甲狀腺結節 TI-RADS 3級"
    if not grade3:
        label = "甲状腺结节" if language == "cn" else "甲狀腺結節"
    if language == "hk":
        return {
            "label": label,
            "focus": ["超聲分級", "結節大小", "有沒有鈣化或血流"],
            "outcomes": [
                _badge(language, "standard", not grade3, "2 級且很小時，重疾常見可以標準體，仍要看超聲。"),
                _badge(language, "loading", grade3, "3 級常見加費，而不是直接當成已承保。"),
                _badge(language, "exclude", True, "醫療險常見除外甲狀腺。"),
                _badge(language, "postpone", False, "分級不清或短期增大時才常見延期。"),
                _badge(language, "decline", False, "單憑 2 或 3 級通常不是拒保條件。"),
            ],
            "reports": ["甲狀腺超聲", "甲狀腺功能"],
            "directions": ["危疾和定期人壽可準備人工核保", "高端醫療常見要先看甲狀腺除外"],
        }
    return {
        "label": label,
        "focus": ["超声分级", "结节大小", "有无钙化"],
        "outcomes": [
            _badge(language, "standard", not grade3, "2级且结节很小，重疾常见可标体，仍要看超声原文。"),
            _badge(language, "loading", grade3, "3级常见加费，不是已经承保。"),
            _badge(language, "exclude", True, "百万医疗常见除外甲状腺。"),
            _badge(language, "postpone", False, "分级不清或短期增大，才常见延期。"),
            _badge(language, "decline", False, "单凭 2 级或 3 级通常不是拒保条件。"),
        ],
        "reports": ["甲状腺超声", "甲功"],
        "directions": ["重疾和定期寿险可准备人工核保材料", "百万医疗常见要接受甲状腺除外"],
    }


def _breast(language: str) -> dict:
    if language == "hk":
        return {
            "label": "乳腺結節",
            "focus": ["BI-RADS 分級", "大小", "有沒有手術史"],
            "outcomes": [
                _badge(language, "standard", False, "未寫分級時，不把標準體當作默認。"),
                _badge(language, "loading", False, "加費不是乳腺結節的第一常見口徑。"),
                _badge(language, "exclude", True, "常見除外乳腺，直到分級明確。"),
                _badge(language, "postpone", True, "分級缺失或 4 級及以上，常見先延期補查。"),
                _badge(language, "decline", False, "單純結節通常不是拒保。"),
            ],
            "reports": ["乳腺超聲", "如已有 BI-RADS 報告一併附上"],
            "directions": ["危疾可走人工核保", "高端醫療常見除外乳腺"],
        }
    return {
        "label": "乳腺结节",
        "focus": ["BI-RADS 分级", "大小", "有无手术史"],
        "outcomes": [
            _badge(language, "standard", False, "没写分级时，不把标体当作默认结论。"),
            _badge(language, "loading", False, "加费不是乳腺结节的第一常见口径。"),
            _badge(language, "exclude", True, "常见除外乳腺，直到分级明确。"),
            _badge(language, "postpone", True, "分级缺失或达到 4 级，常见先延期补查。"),
            _badge(language, "decline", False, "单纯结节通常不是拒保。"),
        ],
        "reports": ["乳腺超声", "如已有 BI-RADS 报告一并附上"],
        "directions": ["重疾可准备人工核保", "百万医疗常见除外乳腺"],
    }


def _fatty_liver(query: str, language: str) -> dict:
    mild = "轻度" in query or "輕度" in query
    if language == "hk":
        return {
            "label": "輕度脂肪肝" if mild else "脂肪肝",
            "focus": ["肝功能", "超聲程度", "體重"],
            "outcomes": [
                _badge(language, "standard", mild, "輕度且肝功能正常時，壽險和危疾常見可以標準體。"),
                _badge(language, "loading", not mild, "中度或肝酶升高，常見加費。"),
                _badge(language, "exclude", False, "脂肪肝本身較少單獨做永久除外。"),
                _badge(language, "postpone", not mild, "肝酶明顯升高時常見延期複查。"),
                _badge(language, "decline", False, "輕度脂肪肝通常不是拒保。"),
            ],
            "reports": ["肝功能", "腹部超聲"],
            "directions": ["定期人壽和危疾可同時準備", "肝功能異常時先不要報高端醫療為標準體"],
        }
    return {
        "label": "轻度脂肪肝" if mild else "脂肪肝",
        "focus": ["肝功能", "超声程度", "体重"],
        "outcomes": [
            _badge(language, "standard", mild, "轻度且肝功能正常时，寿险和重疾常见可标体。"),
            _badge(language, "loading", not mild, "中度或转氨酶升高，常见加费。"),
            _badge(language, "exclude", False, "脂肪肝本身较少单独做永久除外。"),
            _badge(language, "postpone", not mild, "肝酶明显升高时常见延期复查。"),
            _badge(language, "decline", False, "轻度脂肪肝通常不是拒保。"),
        ],
        "reports": ["肝功能", "腹部超声"],
        "directions": ["定期寿险和重疾可以同时准备", "肝功能异常时不要把百万医疗说成标体"],
    }


def _hepatitis(language: str) -> dict:
    if language == "hk":
        return {
            "label": "乙肝小三陽",
            "focus": ["病毒 DNA", "肝功能", "超聲"],
            "outcomes": [
                _badge(language, "standard", False, "小三陽很少直接標準體承保危疾。"),
                _badge(language, "loading", True, "DNA 陰性且肝功能正常時，危疾常見加費。"),
                _badge(language, "exclude", True, "醫療險常見除外肝病。"),
                _badge(language, "postpone", True, "DNA 陽性或肝酶升高，常見延期。"),
                _badge(language, "decline", False, "沒有肝硬化證據時，通常不是直接拒保。"),
            ],
            "reports": ["乙肝兩對半", "HBV-DNA", "肝功能", "腹部超聲"],
            "directions": ["危疾走人工核保", "高端醫療先按肝病除外來準備說明"],
        }
    return {
        "label": "乙肝小三阳",
        "focus": ["病毒 DNA", "肝功能", "超声"],
        "outcomes": [
            _badge(language, "standard", False, "小三阳很少直接标体承保重疾。"),
            _badge(language, "loading", True, "DNA 阴性且肝功能正常时，重疾常见加费。"),
            _badge(language, "exclude", True, "医疗险常见除外肝病。"),
            _badge(language, "postpone", True, "DNA 阳性或肝酶升高，常见延期。"),
            _badge(language, "decline", False, "没有肝硬化证据时，通常不是直接拒保。"),
        ],
        "reports": ["乙肝两对半", "HBV-DNA", "肝功能", "腹部超声"],
        "directions": ["重疾走人工核保", "百万医疗先按肝病除外准备说明"],
    }


def _hypertension(query: str, language: str) -> dict:
    grade1 = any(token in query for token in ("1级", "1級", "一级", "一級"))
    if language == "hk":
        return {
            "label": "原發性高血壓1級" if grade1 else "高血壓",
            "focus": ["近期血壓", "是否服藥", "心腎檢查"],
            "outcomes": [
                _badge(language, "standard", False, "已用藥的高血壓，很少按標準體承保高額人壽。"),
                _badge(language, "loading", grade1, "1 級且控制穩定，常見加費。"),
                _badge(language, "exclude", False, "高血壓通常不加做器官除外。"),
                _badge(language, "postpone", not grade1, "未分級或未控制，常見延期。"),
                _badge(language, "decline", False, "1 級本身通常不是拒保；併發症才會把拒保放進討論。"),
            ],
            "reports": ["近三個月血壓記錄", "心電圖"],
            "directions": ["定期人壽按加費準備說明", "危疾不要承諾標準體"],
        }
    return {
        "label": "原发性高血压1级" if grade1 else "高血压",
        "focus": ["近期血压", "是否服药", "心肾检查"],
        "outcomes": [
            _badge(language, "standard", False, "已服药的高血压，很少按标体承保高额寿险。"),
            _badge(language, "loading", grade1, "1 级且控制稳定，常见加费。"),
            _badge(language, "exclude", False, "高血压通常不加做器官除外。"),
            _badge(language, "postpone", not grade1, "未分级或未控制，常见延期。"),
            _badge(language, "decline", False, "1 级本身通常不是拒保；有并发症才讨论拒保。"),
        ],
        "reports": ["近三个月血压记录", "心电图"],
        "directions": ["定期寿险按加费准备说明", "重疾不要承诺标体"],
    }


def _policy(query: str, language: str) -> dict | None:
    gaps = []
    if any(token in query for token in ("没有定期", "无定寿", "缺定寿", "沒有定期", "沒有定壽", "缺定期人壽")):
        gaps.append("沒有定期人壽，收入中斷沒有對應身故保障。" if language == "hk" else "没有定期寿险，收入中断没有对应的身故保障。")
    if any(token in query for token in ("没有医疗", "没有百万", "缺医疗", "沒有高端", "沒有醫療", "沒有自願")):
        gaps.append("沒有高端醫療或自願醫保演示，住院費用沒有第二層報銷。" if language == "hk" else "没有百万医疗，住院大额费用没有第二层报销。")
    if any(token in query for token in ("保额不足", "保額不足", "只有重疾30", "只有30万", "只有危疾")):
        gaps.append("已有危疾保額偏薄，要對照收入再看夠不夠。" if language == "hk" else "已有重疾保额偏薄，要对照收入再看够不够。")
    if not gaps and not any(token in query for token in ("旧保单", "舊保單", "已有保单", "已有保單")):
        return None
    if not gaps:
        gaps.append("摘要里没有写出缺哪一类，只能先标成资料不足，不能当成没有缺口。" if language == "cn" else "摘要裡沒有寫出缺哪一類，只能先標成資料不足，不能當成沒有缺口。")
    return {
        "title": "舊保單體檢" if language == "hk" else "旧保单体检",
        "gaps": gaps,
        "replace": "如要換新單，先完成核保再談舊單，切勿先行退保。" if language == "hk" else "若要换新单，先完成核保再谈旧单，切勿先行退保。",
        "source_note": SOURCE_NOTE[language],
    }
