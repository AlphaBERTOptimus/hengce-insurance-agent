"""9 意图规则路由：薄封装，规则本体在 local-test/hengce_core/intent9.py。

线上 Docker 只拷 local-test，所以规则只写一份在那边；这里按文件路径加载
同一份模块，不复制词表。本层只补三件 intent9 不管的事：
多意图伴随卡（筛选+流程、理赔+筛选）、对话历史指代消解、家庭规划续聊。
基金/理财路由已删，相关问句由 intent9 判全局拒答。
"""

from __future__ import annotations

import importlib.util
import re
from functools import lru_cache
from pathlib import Path

from .catalog import mentioned_products
from .schema import INTENT_ORDER, Decision


@lru_cache(maxsize=1)
def _intent9():
    path = Path(__file__).resolve().parents[1] / "local-test" / "hengce_core" / "intent9.py"
    spec = importlib.util.spec_from_file_location("hengce_intent9", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def classify_intent9(query: str) -> dict:
    return _intent9().classify(query)


def is_family_plan(query: str) -> bool:
    return classify_intent9(query)["intent"] == "family_plan"


def is_claims_qa(query: str) -> bool:
    return classify_intent9(query)["intent"] == "claims_qa"


def is_clause_compare(query: str) -> bool:
    return classify_intent9(query)["intent"] == "clause_compare"


def is_underwriting_screen(query: str) -> bool:
    return classify_intent9(query)["intent"] == "underwriting_screen"


_PROCESS_COMPANION = re.compile(
    r"怎么买|购买步骤|投保流程|双录|可回溯|健康告知|能不能承诺|能承诺|犹豫期|"
    r"适当性|误导|理赔.{0,6}材料|信息披露|录音录像|能不能讲"
)
_SCREEN_COMPANION = re.compile(
    r"(顺便|另外|再|也).{0,6}(找|筛).{0,16}(险|预算|以内|低于|不超过)"
    r"|(找|筛).{0,10}\d+\s*(元|块)?\s*(以内|以下).{0,8}险"
    r"|等待期短.{0,8}(医疗|重疾|险)|保费低于\d+.{0,8}险"
)
_DETAIL_COMPANION = re.compile(r"免责是什么|保什么|怎么领|等待期|年缴保费|保额多少")


def _companions(query: str, primary: str) -> list[str]:
    """一句话里明确的第二件请求出伴随卡；拒答/话术/信托不叠加。"""
    if primary in {"global_refusal", "sales_support", "insurance_trust"}:
        return []
    found: list[str] = []
    if primary != "business_process" and _PROCESS_COMPANION.search(query):
        # 「怎么买」本身就是主意图时不重复；筛选/详情+流程才叠加
        if primary == "product_research" or re.search(r"顺便|另外|再讲|再说", query):
            found.append("business_process")
    if primary != "product_research" and (
        _SCREEN_COMPANION.search(query)
        or (
            primary == "business_process"
            and _DETAIL_COMPANION.search(query)
            and (mentioned_products(query) or re.search(r"样本库|医疗险|重疾险|年金险|寿险", query))
        )
    ):
        found.append("product_research")
    return found


def _continues_family_plan(query: str, history: list[str]) -> bool:
    if not any(is_family_plan(item) for item in history):
        return False
    if classify_intent9(query)["intent"] not in {"product_research", "family_plan"}:
        return False
    if mentioned_products(query):
        return False
    return bool(
        re.search(
            r"\d+\s*岁|[男女]|年收入|房贷|负债|没有负债|没有保障|百万医疗|重疾|定寿|寿险|意外|社保|预算|本人|丈夫|妻子|儿子|女儿|孩子",
            query,
        )
    )


def classify_rule(
    query: str,
    history: list[str] | None = None,
    domain_lock: str | None = None,
) -> Decision:
    history = history or []
    text = (query or "").strip()

    if domain_lock and domain_lock not in ("", "auto", "insurance"):
        return Decision(
            intents=["global_refusal"],
            domains=["insurance"],
            routes=[("insurance", "global_refusal")],
            rationale="基金、理财路由已删除，只做保险业务。",
            router="rule",
            refusal_redirect="按预算和保障需求找几款保险产品，或先算一下家庭保障缺口",
        )

    result = classify_intent9(text)
    primary = result["intent"]
    branch = result["branch"]
    needs_clarification = result["needs_clarification"]
    clarifying_question = result["clarifying_question"]
    rationale = result["rationale"]

    # 历史里点过名产品时，「这个怎么样」沿用该产品，不算含糊
    if needs_clarification and re.search(r"这个|这款|那个|它", text):
        prior_names = mentioned_products("\n".join(history))
        if prior_names:
            primary = "product_research"
            branch = "detail"
            needs_clarification = False
            clarifying_question = ""
            rationale = "沿用对话里点名的产品「" + "、".join(
                item["name"] for item in prior_names
            ) + "」，看单款详情。"

    # 家庭规划续聊：短画像回复留在规划流程
    if primary == "product_research" and _continues_family_plan(text, history):
        primary = "family_plan"
        branch = None
        needs_clarification = False
        clarifying_question = ""
        rationale = "延续上一轮家庭保障规划，补充家庭画像。"

    intents = [primary]
    if not needs_clarification:
        for companion in _companions(text, primary):
            if companion not in intents:
                intents.append(companion)
        if "product_research" in intents and branch is None:
            branch = "screen"
    ordered = [item for item in INTENT_ORDER if item in set(intents)]
    return Decision(
        intents=ordered,
        domains=[] if needs_clarification else ["insurance"],
        routes=[("insurance", item) for item in ordered],
        needs_clarification=needs_clarification,
        clarifying_question=clarifying_question,
        confidence=None,
        rationale=rationale,
        router="rule",
        branch=branch if "product_research" in ordered else None,
        refusal_redirect=result["refusal_redirect"],
    )
