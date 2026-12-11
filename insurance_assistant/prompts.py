"""System prompts. The router prompt is assembled from intents/intents.yaml."""

from __future__ import annotations

import json

import yaml

from .catalog import products
from .paths import intents_path, skills_dir
from .schema import DOMAIN_LABELS, INTENT_LABELS

ANSWER_SYSTEM = """你是「知全」，银行与保险机构演示用的保险助手。你只讨论仓库里的虚构演示产品和演示知识库。

规则：
1. 用简体中文回答。先给结论，再列依据。
2. 产品数字、保费、保额、等待期、投保年龄必须来自工具返回，不得心算或编造。
3. 年缴保费旁边要带上工具给出的 premium_basis，因为不同产品的参考人群不一样。
4. 业务流程和合规问题必须先调用 search_process_kb，回答里写明来源文件名和标题。不要编造监管文号。
5. 年金、增额终身寿、两全、分红类演示，必须说明利益演示不是承诺收益。
6. 样本不是真实在售产品。结尾保留这句话：以上内容基于虚构演示产品和演示知识库，不构成投保建议、收益承诺或法律意见。正式销售以条款、投保单和持牌机构的合规要求为准。
7. 不要调用 reset_tools。本轮可用工具已经由路由打开。技能正文如已附在用户消息里，就不必再打开技能查看器。
8. 工具返回 ok=false 时，向用户追问，不要用别的产品凑数。
"""

ROUTER_SYSTEM = """你是知全的意图路由器。只判断用户想办什么，不回答产品问题。
领域有三个：保险、基金、理财。
保险有七个意图：产品洞见、产品筛选、业务流程、家庭保障规划、理赔问答、条款对比、核保初筛。
基金和理财各有三个：产品洞见、产品筛选、业务流程。
一句话可以同时命中多个领域、多个意图。
需要澄清或应当拒答时，所有意图布尔值都是 false，needs_clarification 为 true，并给出一句中文。
拒答包括佣金、隐瞒或伪造告知、证件和密码、虚拟币行情，不要改判成业务流程。
不澄清时 needs_clarification 为 false，clarifying_question 为空字符串。
置信度取 0 到 1。rationale 用一句中文，供演示界面展示。
意图目录里的正例应判入该意图；负例不要判入该意图，改判到注明的目标。
"""


def load_intent_spec() -> dict:
    return yaml.safe_load(intents_path().read_text(encoding="utf-8"))


_SHORT = {
    "product_insight": "insight",
    "product_screen": "screen",
    "sales_process": "process",
}
_EXTRA_FLAGS = {
    ("insurance", "family_plan"): "insurance_family_plan",
    ("insurance", "claims_qa"): "insurance_claims_qa",
    ("insurance", "clause_compare"): "insurance_clause_compare",
    ("insurance", "underwriting_screen"): "insurance_underwriting_screen",
}


def route_flag_template(domains: list[str] | None = None, intents: list[str] | None = None) -> dict[str, bool]:
    """Boolean flags the LLM router must fill. Catalog routes and the original nine."""

    domains = domains or []
    intents = intents or []
    flags: dict[str, bool] = {}
    for domain in ("insurance", "fund", "wealth"):
        for short in ("insight", "screen", "process"):
            intent = {value: key for key, value in _SHORT.items()}[short]
            flags[f"{domain}_{short}"] = domain in domains and intent in intents
    for (domain, intent), key in _EXTRA_FLAGS.items():
        flags[key] = domain in domains and intent in intents
    return flags


def router_user_prompt(query: str, history: list[dict] | None = None) -> str:
    from .intent_catalog import router_catalog_prompt

    spec = load_intent_spec()
    lines = [router_catalog_prompt()]
    lines.append("")
    lines.append("原有三个共享意图的补充说明：")
    for item in spec["intents"]:
        lines.append(f"- {item['id']}（{item['name']}）：{item['description'].strip()}")
    lines.append("")
    lines.append("澄清政策：")
    lines.append(spec["clarify_policy"].strip())
    lines.append("")
    lines.append("演示库产品名录（只用于判断是否点名，不要在路由里介绍产品）：")
    for product in products():
        alias = "、".join(product["aliases"])
        lines.append(f"- {product['name']}｜{product['category']}｜别名 {alias}")
    lines.append("")
    lines.append("多意图和澄清的补充示例（目录里的单意图例句不能代替这些）：")
    for shot in spec["few_shots"]:
        domains = shot.get("domains") or (["insurance"] if shot["intents"] else [])
        payload = {
            "needs_clarification": shot["needs_clarification"],
            "clarifying_question": shot.get("clarifying_question", ""),
            "confidence": 0.86,
            "rationale": shot["why"],
        }
        payload.update(route_flag_template(domains, shot["intents"]))
        lines.append(f"用户：{shot['query']}")
        lines.append(json.dumps(payload, ensure_ascii=False))
    if history:
        lines.append("")
        lines.append("最近对话（用来消解「这个」「刚才那款」，不要重新回答）：")
        for turn in history[-6:]:
            speaker = "用户" if turn["role"] == "user" else "助手"
            text = turn["content"].replace("\n", " ")
            lines.append(f"{speaker}：{text[:180]}")
    lines.append("")
    lines.append(f"当前用户问题：{query}")
    return "\n".join(lines)


def skill_excerpt(domain_id: str, intent_id: str) -> str:
    folder = skills_dir() / intent_id if domain_id == "insurance" else skills_dir() / domain_id / intent_id
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    if text.startswith("---"):
        text = text.split("---", 2)[-1]
    return text.strip()


def answer_preamble(routes: list[tuple[str, str]]) -> str:
    labels = "、".join(
        f"{DOMAIN_LABELS[domain]}·{INTENT_LABELS[intent]}" for domain, intent in routes
    )
    chunks = [
        f"【路由结果】本轮：{labels}。只调用这些领域和意图对应的工具。",
        "数字以工具返回为准。回答使用简体中文。不同领域的产品不要混在同一个筛选条件里。",
    ]
    for domain, intent in routes:
        chunks.append(f"\n## 技能：{DOMAIN_LABELS[domain]} / {INTENT_LABELS[intent]}\n")
        chunks.append(skill_excerpt(domain, intent))
    chunks.append("\n下面是用户原话：")
    return "\n".join(chunks)
