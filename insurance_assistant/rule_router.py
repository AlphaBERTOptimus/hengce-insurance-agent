"""Deterministic intent router for offline demos and the eval baseline.

This is not the model classifier. The report labels its score as a baseline.
"""

from __future__ import annotations

import re

from .catalog import INSURER_ALIASES, mentioned_insurers, mentioned_products
from .schema import INTENT_LABELS, Decision
from .slots import detect_categories, has_screen_constraint

_PROCESS = (
    "怎么买",
    "怎样买",
    "如何买",
    "怎么投保",
    "购买步骤",
    "投保步骤",
    "投保流程",
    "健康告知",
    "如实告知",
    "犹豫期",
    "理赔",
    "报案",
    "索赔",
    "双录",
    "可回溯",
    "适当性",
    "合规",
    "误导",
    "夸大",
    "退保",
    "信息披露",
    "核保",
    "承保",
    "承诺收益",
    "不能承诺",
    "收益最高",
    "不能说",
    "不能讲",
    "哪些话",
    "销售",
    "要哪些材料",
    "要啥材料",
    "准备什么",
    "现金价值",
)

_INSIGHT = (
    "对比",
    "比较",
    "区别",
    "差别",
    "市场",
    "一般",
    "通常",
    "什么水平",
    "什么档次",
    "多少款",
    "保什么",
    "免责",
    "亮点",
    "哪家",
    "定位",
    "全库",
    "样本库",
    "详情",
    "条款",
    "怎么领",
    "从多少岁",
    "适合什么",
)

_GREETING = ("你好", "您好", "在吗", "嗨", "早上好", "下午好")


def _compact(text: str) -> str:
    return re.sub(r"[\s？?。！!，,、]", "", text).lower()


def classify_rule(query: str, history: list[str] | None = None) -> Decision:
    history = history or []
    raw = query.strip()
    compact = _compact(raw)
    names = mentioned_products(raw)
    if not names and re.search(r"这个|这款|刚才|上面|前面", raw):
        prior = "\n".join(history)
        names = mentioned_products(prior)
        if names:
            raw = raw + "\n" + "、".join(item["name"] for item in names)

    categories = detect_categories(raw)
    process = any(token in raw for token in _PROCESS)
    insight_word = any(token in raw for token in _INSIGHT)
    screen = has_screen_constraint(raw)
    insurers = mentioned_insurers(raw)

    intents: list[str] = []
    if names or insight_word:
        intents.append("product_insight")
    if screen and (categories or names or "保险" in raw or "产品" in raw):
        intents.append("product_screen")
    if process:
        intents.append("sales_process")

    # A named product plus a pure attribute question is insight, not a catalog filter.
    if names and "product_screen" in intents and not _explicit_catalog_filter(raw):
        intents = [item for item in intents if item != "product_screen"]

    # "重疾险怎么样" has a category but no dimension.
    if (
        not names
        and categories
        and not screen
        and not process
        and not insight_word
        and re.search(r"怎么样|如何|好不好|值得吗", raw)
    ):
        return _clarify(
            "您是想看这类产品的保费和保额分布，还是按预算筛选，或是问怎么买？",
            "只有险种和「怎么样」，缺少对比维度或筛选条件。",
        )

    if not intents:
        if insurers and not categories:
            short = next(
                (alias for alias, official in INSURER_ALIASES.items() if official == insurers[0]),
                insurers[0],
            )
            return _clarify(
                f"「{short}」名下有多款演示产品。您想看哪一款，或指定一个险种？",
                "只出现公司名，没有唯一产品。",
            )
        return _clarify(_open_question(compact), _open_reason(compact))

    parts = [INTENT_LABELS[item] for item in intents]
    why = []
    if names:
        why.append("点名了演示库产品「" + "、".join(item["name"] for item in names) + "」")
    elif insight_word:
        why.append("在问样本库的对比或整体水平")
    if "product_screen" in intents:
        why.append("带有可计算的筛选条件")
    if process:
        why.append("同时问到投保、理赔或销售合规")
    return Decision(
        intents=intents,
        needs_clarification=False,
        confidence=None,
        rationale="；".join(why) or "规则匹配到意图。",
        router="rule",
    )


def _explicit_catalog_filter(text: str) -> bool:
    return bool(
        re.search(
            r"低于|不超过|以内|高于|不少于|不低于|筛选|排序|最便宜|哪些|还有别的|除了",
            text,
        )
    )


def _open_question(compact: str) -> str:
    if compact in {item.lower() for item in _GREETING} or compact in {"你好", "您好", "在吗"}:
        return "您好，我是衡策。您可以直接点名一款演示产品、按保费和年龄筛选，或问投保、告知、理赔和销售合规。先从哪一件开始？"
    if any(token in compact for token in ("便宜", "推荐", "性价比")):
        return "想看哪一类：重疾险、医疗险、寿险、意外险，还是年金险？预算大概多少？"
    if any(token in compact for token in ("这个", "这款", "哪个好", "怎么样", "帮我看看", "就这个")):
        return "您指的是哪一款？可以说产品名，例如「澄安守护终身重疾险」。"
    return "您想了解具体产品、按条件筛选，还是问投保和合规流程？"


def _open_reason(compact: str) -> str:
    if any(token in compact for token in ("这个", "这款", "哪个")):
        return "指代不明，缺少产品名。"
    if any(token in compact for token in ("便宜", "推荐")):
        return "想筛选但没有险种。"
    return "没有产品、筛选条件或流程主题。"


def _clarify(question: str, rationale: str) -> Decision:
    return Decision(
        intents=[],
        needs_clarification=True,
        clarifying_question=question,
        confidence=None,
        rationale=rationale,
        router="rule",
    )
