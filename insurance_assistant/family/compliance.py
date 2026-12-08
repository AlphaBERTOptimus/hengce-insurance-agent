"""Compliance gate for family-plan reports. It checks the plan, it does not rewrite numbers."""

from __future__ import annotations

REQUIRED_LINES = (
    "持牌中介顾问",
    "示例费率，非真实报价",
    "不涉及保费收取或佣金",
    "若需替换已有保单，请勿先退保",
    "三种口径",
    "虚构",
)

_SALES_BANS = ("保本", "稳赚", "最好", "推荐购买", "穩賺", "推薦購買")


def _published_text(plan: dict) -> str:
    """声明，以及会写进 PDF 的产品理由、亮点。"""
    parts: list[str] = [str(item) for item in (plan.get("statements") or [])]

    def take(item) -> None:
        if not isinstance(item, dict):
            return
        if item.get("reason"):
            parts.append(str(item["reason"]))
        highlights = item.get("highlights") or []
        if isinstance(highlights, str):
            parts.append(highlights)
        else:
            parts.extend(str(piece) for piece in highlights)

    allocation = plan.get("allocation") or {}
    for item in list(allocation.get("kept") or []) + list(allocation.get("deferred") or []):
        take(item)
    comparisons = plan.get("comparisons") or {}
    if isinstance(comparisons, dict):
        for group in comparisons.values():
            if isinstance(group, list):
                for item in group:
                    take(item)
    for item in plan.get("savings") or []:
        take(item)
    return "\n".join(parts)


def check_plan(plan: dict, *, draft: bool) -> dict:
    if plan.get("market") == "hk":
        return _check_hk(plan, draft=draft)
    text = "\n".join(plan.get("statements") or [])
    published = _published_text(plan)
    items = []

    def add(item_id: str, ok: bool, message: str) -> None:
        items.append({"id": item_id, "pass": ok, "text": message})

    add("fictional", "虚构" in text and plan.get("sample") is True, "产品、家庭和费率均为虚构演示。")
    add("sample_rate", "示例费率，非真实报价" in text, "已标明示例费率，非真实报价。")
    add("no_money_movement", "不涉及保费收取或佣金" in text, "不收取保费，不计算佣金。")
    add("advisor_only", "持牌中介顾问" in text, "定位为持牌中介顾问的辅助工具。")
    add("no_surrender_first", "若需替换已有保单，请勿先退保" in text, "已提示不要先退保再投保。")
    add("three_methods", "三种口径" in text and set(plan.get("methods") or []) == {"double_ten", "human_life", "survivor"}, "三种测算口径都在报告里。")
    add(
        "draft_watermark",
        (draft and "草稿，不得发给客户" in text) or (not draft and plan.get("advisor_name")),
        "顾问确认前带草稿水印；确认后才可去掉。",
    )
    forbidden = ("佣金比例", "真实客户", "中国人寿", "中国平安", "太平洋保险")
    leaked = [word for word in forbidden if word in published]
    add("no_real_entity", not leaked, "不出现真实公司、真实客户或佣金。" if not leaked else "发现禁用表述：" + "、".join(leaked))
    sales = [word for word in _SALES_BANS if word in published]
    add("no_sales_claim", not sales, "产品理由和亮点没有绝对化承诺或推销用语。" if not sales else "发现禁用销售用语：" + "、".join(sales))
    return {"ok": all(item["pass"] for item in items), "items": items}


def standard_statements(*, draft: bool, market: str = "cn") -> list[str]:
    if market == "hk":
        return _hk_statements(draft=draft)
    lines = [
        "本报告是给持牌中介顾问使用的辅助底稿，不是向客户出具的建议书。",
        "家庭、产品和费率全部虚构，示例费率，非真实报价。",
        "工具不涉及保费收取或佣金。",
        "若需替换已有保单，请勿先退保。先比较保障责任、等待期和现金价值，再由客户本人决定。",
        "缺口同时给出双十原则、生命价值法和遗属需求法三种口径，假设写在测算页。",
        "数字来自规则引擎，对话不能改这些数字。",
    ]
    if draft:
        lines.append("顾问确认前，每页水印为：草稿，不得发给客户。")
    else:
        lines.append("顾问已确认本底稿，水印已去除。仍须由顾问向客户作出口头说明。")
    return lines


def _hk_statements(*, draft: bool) -> list[str]:
    lines = [
        "本報告為持牌顧問內部輔助草稿，示例費率與假設演示並非官方保單利益說明書（Benefit Illustration），亦不構成要約或投資建議。".replace("（Benefit", "\n（Benefit"),
        "家庭、產品和費率全部虛構，示例費率，非真實報價。",
        "工具不涉及保費收取或佣金。",
        "如需替換現有保單，請先完成新保單核保並審慎評估替換風險，切勿先行退保。",
        "缺口同時給出雙十原則、生命價值法和遺屬需求法三種口徑，假設寫在測算頁。",
        "示例參考匯率 1 USD = 7.8 HKD，只用於演示換算。",
        "多元貨幣儲蓄的現金價值按固定公式生成，並非保證回報。",
        "數字來自規則引擎，對話不能改這些數字。",
    ]
    if draft:
        lines.append("顧問確認前，每頁水印為：草稿，不得發給客戶。")
    else:
        lines.append("持牌顧問已確認本底稿，水印已去除。仍須由顧問向客戶作出口頭說明。")
    return lines


def _check_hk(plan: dict, *, draft: bool) -> dict:
    text = "\n".join(plan.get("statements") or [])
    published = _published_text(plan)
    items = []

    def add(item_id: str, ok: bool, message: str) -> None:
        items.append({"id": item_id, "pass": ok, "text": message})

    add("fictional", "虛構" in text and plan.get("sample") is True, "產品、家庭和費率均為虛構演示。")
    add("sample_rate", "示例費率，非真實報價" in text, "已標明示例費率，非真實報價。")
    add("no_money_movement", "不涉及保費收取或佣金" in text, "不收取保費，不計算佣金。")
    add("advisor_only", "持牌顧問" in text, "定位為持牌顧問的內部輔助草稿。")
    add("no_surrender_first", "切勿先行退保" in text, "已提示先完成新單核保，切勿先行退保。")
    add("three_methods", "三種口徑" in text and set(plan.get("methods") or []) == {"double_ten", "human_life", "survivor"}, "三種測算口徑都在報告裡。")
    add("not_illustration", "Benefit Illustration" in text, "已說明並非官方保單利益說明書。")
    add(
        "draft_watermark",
        (draft and "草稿，不得發給客戶" in text) or (not draft and plan.get("advisor_name")),
        "顧問確認前帶草稿水印；確認後才可去掉。",
    )
    forbidden = ("佣金比例", "真實客戶", "友邦", "保誠", "宏利", "中國人壽", "中國平安", "太平洋保險", "匯豐保險")
    leaked = [word for word in forbidden if word in published]
    add("no_real_entity", not leaked, "不出現真實公司、真實客戶或佣金。" if not leaked else "發現禁用表述：" + "、".join(leaked))
    sales = [word for word in _SALES_BANS if word in published]
    add("no_sales_claim", not sales, "產品理由和亮點沒有絕對化承諾或推銷用語。" if not sales else "發現禁用銷售用語：" + "、".join(sales))
    return {"ok": all(item["pass"] for item in items), "items": items}
