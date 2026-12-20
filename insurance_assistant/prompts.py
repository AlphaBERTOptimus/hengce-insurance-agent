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
只有一个领域：保险。基金、理财路由已删除，相关问句判全局拒答。
九个意图：产品研究、条款对比、家庭保障规划、业务流程、理赔问答、核保初筛、销售支持、保险金信托、全局拒答。
产品研究分两个分支：按条件找产品是 screen，点名看单款详情是 detail，填 branch。
冲突优先级：全局拒答 > 销售支持（转述+怎么说）> 保险金信托（门槛压产品名，找能对接信托的产品归产品研究）> 理赔问答（已出险）> 核保初筛（能不能投）> 家庭保障规划（画像+规划/税优算钱）> 条款对比（两款以上对比，只给一款说对比归产品研究并追问第二款）> 业务流程 > 产品研究。
一句话明确有第二件请求时可以同时标两个意图。
信息不足需要澄清时 needs_clarification 为 true 并给出一句中文追问；全局拒答是正式意图，needs_clarification 为 false。
不澄清时 clarifying_question 为空字符串。置信度取 0 到 1。rationale 用一句中文。
意图目录里的正例应判入该意图；负例不要判入该意图，改判到注明的目标。
"""


def load_intent_spec() -> dict:
    return yaml.safe_load(intents_path().read_text(encoding="utf-8"))


_INTENT_FLAGS = (
    "product_research",
    "clause_compare",
    "family_plan",
    "business_process",
    "claims_qa",
    "underwriting_screen",
    "sales_support",
    "insurance_trust",
    "global_refusal",
)


def route_flag_template(domains: list[str] | None = None, intents: list[str] | None = None) -> dict[str, bool]:
    """Boolean flags the LLM router must fill: one per intent, single domain."""

    intents = intents or []
    return {f"insurance_{intent}": intent in intents for intent in _INTENT_FLAGS}


def router_user_prompt(query: str, history: list[dict] | None = None) -> str:
    from .intent_catalog import router_catalog_prompt

    spec = load_intent_spec()
    lines = [router_catalog_prompt()]
    lines.append("")
    lines.append("九意图补充说明：")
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


_SKILL_FOLDERS = {
    "product_research": ("product_screen", "product_insight"),
    "clause_compare": ("clause",),
    "business_process": ("sales_process",),
    "claims_qa": ("claims",),
    "underwriting_screen": ("underwriting",),
}
_SKILL_FALLBACK = {
    "family_plan": "按家庭画像算缺口与预算，数字以规则引擎为准，不推荐具体产品。",
    "sales_support": "给可直接说的话术，不承诺收益与理赔结果，先过消费者保护审核。",
    "insurance_trust": "只做信托知识与场景模拟，不推荐具体信托公司、不代办设立。",
    "global_refusal": "礼貌拒答并给一句可直接改述后继续问的话。",
}


def skill_excerpt(domain_id: str, intent_id: str) -> str:
    folders = _SKILL_FOLDERS.get(intent_id)
    if not folders:
        return _SKILL_FALLBACK.get(intent_id, "")
    chunks = []
    for folder_name in folders:
        text = (skills_dir() / folder_name / "SKILL.md").read_text(encoding="utf-8")
        if text.startswith("---"):
            text = text.split("---", 2)[-1]
        chunks.append(text.strip())
    return "\n\n".join(chunks)


def answer_preamble(routes: list[tuple[str, str]]) -> str:
    labels = "、".join(
        f"{DOMAIN_LABELS[domain]}·{INTENT_LABELS[intent]}" for domain, intent in routes
    )
    chunks = [
        f"【路由结果】本轮：{labels}。只调用这些领域和意图对应的工具。",
        "数字以工具返回为准。回答使用简体中文。只做保险业务，基金理财问题按全局拒答处理。",
    ]
    for domain, intent in routes:
        chunks.append(f"\n## 技能：{DOMAIN_LABELS[domain]} / {INTENT_LABELS[intent]}\n")
        chunks.append(skill_excerpt(domain, intent))
    chunks.append("\n下面是用户原话：")
    return "\n".join(chunks)
