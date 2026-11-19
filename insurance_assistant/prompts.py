"""System prompts. The router prompt is assembled from intents/intents.yaml."""

from __future__ import annotations

import json

import yaml

from .catalog import products
from .paths import intents_path, skills_dir
from .schema import INTENT_LABELS

ANSWER_SYSTEM = """你是「衡策」，银行与保险机构演示用的保险助手。你只讨论仓库里的虚构演示产品和演示知识库。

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

ROUTER_SYSTEM = """你是衡策的意图路由器。只判断用户想办什么，不回答保险问题。
输出必须符合给定结构。澄清时 product_insight、product_screen、sales_process 全部为 false，并给出一句中文追问。
不澄清时，needs_clarification 为 false，clarifying_question 为空字符串。
一句话可以同时命中多个意图。置信度取 0 到 1。rationale 用一句中文，供演示界面展示。
"""


def load_intent_spec() -> dict:
    return yaml.safe_load(intents_path().read_text(encoding="utf-8"))


def router_user_prompt(query: str, history: list[dict] | None = None) -> str:
    spec = load_intent_spec()
    lines = ["意图定义："]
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
    lines.append("示例：")
    for shot in spec["few_shots"]:
        payload = {
            "product_insight": "product_insight" in shot["intents"],
            "product_screen": "product_screen" in shot["intents"],
            "sales_process": "sales_process" in shot["intents"],
            "needs_clarification": shot["needs_clarification"],
            "clarifying_question": shot.get("clarifying_question", ""),
            "confidence": 0.86,
            "rationale": shot["why"],
        }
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


def skill_excerpt(intent_id: str) -> str:
    folder = {
        "product_insight": "product_insight",
        "product_screen": "product_screen",
        "sales_process": "sales_process",
    }[intent_id]
    path = skills_dir() / folder / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        text = text.split("---", 2)[-1]
    return text.strip()


def answer_preamble(intent_ids: list[str]) -> str:
    labels = "、".join(INTENT_LABELS[item] for item in intent_ids)
    chunks = [
        f"【路由结果】本轮意图：{labels}。只调用这些意图对应的工具。",
        "数字以工具返回为准。回答使用简体中文。",
    ]
    for intent_id in intent_ids:
        chunks.append(f"\n## 技能：{INTENT_LABELS[intent_id]}\n")
        chunks.append(skill_excerpt(intent_id))
    chunks.append("\n下面是用户原话：")
    return "\n".join(chunks)
