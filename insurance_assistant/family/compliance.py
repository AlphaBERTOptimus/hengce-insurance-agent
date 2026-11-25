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


def check_plan(plan: dict, *, draft: bool) -> dict:
    text = "\n".join(plan.get("statements") or [])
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
    leaked = [word for word in forbidden if word in text]
    add("no_real_entity", not leaked, "不出现真实公司、真实客户或佣金。" if not leaked else "发现禁用表述：" + "、".join(leaked))
    return {"ok": all(item["pass"] for item in items), "items": items}


def standard_statements(*, draft: bool) -> list[str]:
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
