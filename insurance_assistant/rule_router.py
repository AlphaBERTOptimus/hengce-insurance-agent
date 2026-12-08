"""Deterministic intent router for offline demos and the eval baseline.

This is not the model classifier. The report labels its score as a baseline.
"""

from __future__ import annotations

import re

from .catalog import INSURER_ALIASES, mentioned_insurers, mentioned_products
from .schema import DOMAIN_LABELS, INTENT_LABELS, INTENT_ORDER, Decision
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


def _classify_insurance(query: str, history: list[str] | None = None) -> Decision:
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
    insight_source = raw.replace("业绩比较基准", "")
    insight_word = any(token in insight_source for token in _INSIGHT)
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


_FAMILY_PLAN_CUES = (
    "家庭保障",
    "保障规划",
    "保障缺口",
    "家庭保险缺口",
    "保险缺口",
    "缺口计算",
    "还缺什么保险",
    "家庭画像",
    "双十原则",
    "生命价值",
    "遗属需求",
    "示例家庭",
    "三口之家",
    "家庭年收入",
    "规划家庭",
    "家庭的保障",
)

# These only count when the sentence also carries personal facts, so a bare
# product question is not pulled into the family gap flow.
_GAP_WITH_FACTS = (
    "还需要买什么",
    "还要买什么",
    "还缺什么",
    "还需要哪些保险",
    "还要买哪些",
)


def _personal_fact_score(query: str) -> int:
    score = 0
    if re.search(r"\d+\s*岁", query):
        score += 1
    if re.search(r"年收入|收入\s*\d", query):
        score += 1
    if re.search(r"房贷|负债", query):
        score += 1
    if re.search(r"丈夫|妻子|老公|老婆|儿子|女儿|孩子|本人", query):
        score += 1
    return score


def is_family_plan(query: str) -> bool:
    """Family planning is a separate intent. Loose words like 保障期限 must not match."""
    if any(cue in query for cue in _FAMILY_PLAN_CUES):
        return True
    return any(cue in query for cue in _GAP_WITH_FACTS) and _personal_fact_score(query) >= 2


def _continues_family_plan(query: str, history: list[str] | None) -> bool:
    """A short profile reply stays on the gap flow. A new product question does not."""
    history = history or []
    if not any(is_family_plan(item) for item in history):
        return False
    if is_family_plan(query):
        return True
    if is_claims_qa(query) or is_clause_compare(query) or is_underwriting_screen(query):
        return False
    if mentioned_products(query):
        return False
    if re.search(r"年缴|低于|不超过|以内|等待期|豁免|最便宜|怎么买|怎么样|对比|比较|基金|理财", query):
        return False
    return bool(
        re.search(
            r"\d+\s*岁|[男女]|年收入|房贷|负债|没有负债|没有保障|百万医疗|重疾|定寿|寿险|意外|社保|预算|本人|丈夫|妻子|儿子|女儿|孩子",
            query,
        )
    )


_CLAIMS_CUES = (
    "理赔流程",
    "理赔问答",
    "示例理赔",
    "住院理赔",
    "既往症",
    "免赔额",
    "医保报销",
    "理赔时效",
    "异议申诉",
    "身故理赔",
    "重疾理赔",
    "定寿理赔",
    "意外理赔",
    "百万医疗理赔",
    "门急诊理赔",
    "核赔通知",
    "理賠",
    "索償",
    "預批",
    "Pre-authorization",
    "Pre-existing",
    "直付",
    "已有病症",
    "等候期",
    "自願醫保",
    "理賠單據",
)


def is_claims_qa(query: str) -> bool:
    """Claims Q&A uses specific phrases so older「理赔要准备什么」queries stay on sales_process."""
    return any(cue in query for cue in _CLAIMS_CUES)


_CLAUSE_CUES = (
    "条款对比",
    "条款快查",
    "条款摘要",
    "示例条款",
    "條款對比",
    "條款快查",
    "條款摘要",
    "示例條款",
    "橫向對比",
)


def is_clause_compare(query: str) -> bool:
    """Do not treat a plain「比较两款保费」as clause comparison. That stays product insight."""
    return any(cue in query for cue in _CLAUSE_CUES)


_UNDERWRITING_CUES = (
    "核保初筛",
    "核保初篩",
    "示例核保",
    "体检异常",
    "體檢異常",
    "甲状腺结节",
    "甲狀腺結節",
    "TI-RADS",
    "乳腺结节",
    "乳腺結節",
    "脂肪肝",
    "乙肝小三阳",
    "小三陽",
    "原发性高血压",
    "原發性高血壓",
    "旧保单体检",
    "舊保單體檢",
    "覆盖盲区",
    "覆蓋盲區",
)


def is_underwriting_screen(query: str) -> bool:
    """Bare「核保不通过」stays a process question."""
    return any(cue in query for cue in _UNDERWRITING_CUES)


def classify_rule(
    query: str,
    history: list[str] | None = None,
    domain_lock: str | None = None,
) -> Decision:
    """Route a query, then let the intent catalog correct misses from its train split."""

    decision = _classify_core(query, history, domain_lock)
    if _catalog_locked(query, history):
        return decision
    from .intent_catalog import overlay_decision

    return overlay_decision(query, decision, domain_lock=domain_lock)


def _catalog_locked(query: str, history: list[str] | None) -> bool:
    """Cue hits that the older tests treat as final. The catalog must not reopen them."""

    return bool(
        is_family_plan(query)
        or _continues_family_plan(query, history)
        or is_claims_qa(query)
        or is_clause_compare(query)
        or is_underwriting_screen(query)
    )


def _wants_product_screen(query: str) -> bool:
    """年龄本身不算筛选。要有保费、预算或以内/低于这类条件，才和别的意图并列出筛选卡。"""
    if not detect_categories(query) and "险" not in query:
        return False
    return bool(re.search(r"以内|以下|低于|不超过|不高于|预算|保费|最便宜|最低|最高|排序", query))


def _residual_process(query: str, specials: list[str]) -> bool:
    text = query
    if "claims_qa" in specials:
        for cue in _CLAIMS_CUES:
            text = text.replace(cue, "")
        for cue in ("理赔", "理賠", "索赔", "报案"):
            text = text.replace(cue, "")
    if "underwriting_screen" in specials:
        text = text.replace("核保", "").replace("承保", "")
    if "family_plan" in specials:
        for cue in _FAMILY_PLAN_CUES:
            text = text.replace(cue, "")
    if "clause_compare" in specials:
        for cue in _CLAUSE_CUES:
            text = text.replace(cue, "")
    return any(token in text for token in _PROCESS)


def _companion_intents(query: str, specials: list[str]) -> list[str]:
    found: list[str] = []
    if _wants_product_screen(query):
        found.append("product_screen")
    if mentioned_products(query) and "clause_compare" not in specials:
        found.append("product_insight")
    if _residual_process(query, specials):
        found.append("sales_process")
    return [item for item in found if item not in specials]


def _classify_core(
    query: str,
    history: list[str] | None = None,
    domain_lock: str | None = None,
) -> Decision:
    """Route a query onto one or more domains, then onto the shared intents."""
    from .domains.routing import detect_domains, non_insurance_routes

    history = history or []
    specials: list[str] = []
    if is_family_plan(query) or _continues_family_plan(query, history):
        specials.append("family_plan")
    if is_claims_qa(query):
        specials.append("claims_qa")
    if is_clause_compare(query):
        specials.append("clause_compare")
    if is_underwriting_screen(query):
        specials.append("underwriting_screen")
    extras = _companion_intents(query, specials) if specials else []
    if specials and (len(specials) > 1 or extras):
        ordered = [item for item in INTENT_ORDER if item in set(specials + extras)]
        return Decision(
            intents=ordered,
            domains=["insurance"],
            routes=[("insurance", item) for item in ordered],
            needs_clarification=False,
            rationale="一句话里有多项请求，对应的卡片都会返回。",
            router="rule",
        )
    if is_family_plan(query) or _continues_family_plan(query, history):
        return Decision(
            intents=["family_plan"],
            domains=["insurance"],
            routes=[("insurance", "family_plan")],
            needs_clarification=False,
            rationale="这是家庭保障规划：只做保险缺口测算和产品匹配，不进入基金或理财。",
            router="rule",
        )
    if is_claims_qa(query):
        return Decision(
            intents=["claims_qa"],
            domains=["insurance"],
            routes=[("insurance", "claims_qa")],
            needs_clarification=False,
            rationale="这是理赔问答：只引用固定清单，不判断能否获赔。",
            router="rule",
        )
    if is_clause_compare(query):
        return Decision(
            intents=["clause_compare"],
            domains=["insurance"],
            routes=[("insurance", "clause_compare")],
            needs_clarification=False,
            rationale="这是条款快查或横向对比：只引用虚构产品库里的字段。",
            router="rule",
        )
    if is_underwriting_screen(query):
        return Decision(
            intents=["underwriting_screen"],
            domains=["insurance"],
            routes=[("insurance", "underwriting_screen")],
            needs_clarification=False,
            rationale="这是核保初筛或旧保单体检：只给常见口径，不承诺承保。",
            router="rule",
        )
    detected = detect_domains(query, history)
    lock = domain_lock if domain_lock not in (None, "", "auto") else None
    if lock and not detected:
        detected = {lock}

    if not detected or (detected == {"insurance"} and lock in (None, "insurance")):
        decision = _classify_insurance(query, history)
        _tag_insurance(decision)
        return decision

    routes: list[tuple[str, str]] = []
    notes: list[str] = []
    if "insurance" in detected:
        insurance = _classify_insurance(query, history)
        if not insurance.needs_clarification:
            routes.extend(("insurance", intent) for intent in insurance.ordered_intents())
            if insurance.rationale:
                notes.append(insurance.rationale)
    routes.extend(non_insurance_routes(query, detected))
    if not routes:
        names = "、".join(DOMAIN_LABELS[item] for item in sorted(detected))
        return _clarify(
            f"您想看{names}里的具体产品、按指标筛选，还是问购买和合规？",
            "领域有了，但没有具体意图。",
        )
    intents: list[str] = []
    domains: list[str] = []
    for domain, intent in routes:
        if domain not in domains:
            domains.append(domain)
        if intent not in intents:
            intents.append(intent)
    return Decision(
        intents=intents,
        domains=domains,
        routes=routes,
        needs_clarification=False,
        rationale="；".join(note for note in notes if note) or "按领域路由到共享意图。",
        router="rule",
    )


def _tag_insurance(decision: Decision) -> None:
    if decision.needs_clarification:
        decision.domains = []
        decision.routes = []
        return
    decision.domains = ["insurance"]
    decision.routes = [("insurance", intent) for intent in decision.ordered_intents()]


def _clarify(question: str, rationale: str) -> Decision:
    return Decision(
        intents=[],
        needs_clarification=True,
        clarifying_question=question,
        confidence=None,
        rationale=rationale,
        router="rule",
    )
