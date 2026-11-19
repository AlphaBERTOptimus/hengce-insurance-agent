"""Lexical RAG over the demo markdown knowledge base.

The retriever is intentionally local: Chinese compliance text at this size
does not need an embedding service, and citations stay reproducible offline.
`KnowledgeIndex.search` is the seam where an AgentScope KnowledgeBase plus
an embedding model can be swapped in later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .paths import kb_dir

_HEADING = re.compile(r"^##\s+", re.MULTILINE)

# Query phrases that should pull a specific demo document forward.
_DOC_BOOSTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("投保流程", "怎么买", "怎样买", "如何买", "怎么投保", "购买步骤", "投保步骤", "核保", "承保", "保单送达"), "01-"),
    (("健康告知", "如实告知", "未告知", "不如实", "体检不能替代", "健康问卷"), "02-"),
    (("犹豫期", "退保", "解除合同", "现金价值", "反悔"), "03-"),
    (("理赔", "报案", "索赔", "拒赔", "准备材料", "出险", "赔的时候", "要哪些材料", "要啥材料"), "04-"),
    (("双录", "可回溯", "录音录像", "销售行为"), "05-"),
    (("适当性", "老年人", "风险承受", "缴费能力", "了解客户", "匹配"), "06-"),
    (("夸大", "误导", "收益", "承诺", "信息披露", "利益演示", "保本", "存款"), "07-"),
)


@dataclass(frozen=True)
class Passage:
    doc: str
    title: str
    body: str

    def excerpt(self, limit: int = 420) -> str:
        text = re.sub(r"\s+", " ", self.body).strip()
        if len(text) <= limit:
            return text
        return text[: limit - 1] + "…"


class KnowledgeIndex:
    def __init__(self) -> None:
        self.passages = self._load()

    def _load(self) -> list[Passage]:
        passages: list[Passage] = []
        for path in sorted(kb_dir().glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            parts = _HEADING.split(raw)
            intro = parts[0].strip()
            if intro:
                title = "概述"
                for line in intro.splitlines():
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
                passages.append(Passage(path.name, title, intro))
            for part in parts[1:]:
                lines = part.strip().splitlines()
                if not lines:
                    continue
                title = lines[0].strip()
                body = "\n".join(lines[1:]).strip()
                passages.append(Passage(path.name, title, body or title))
        return passages

    def search(self, query: str, top_k: int = 4) -> dict:
        scored = [(self._score(query, passage), passage) for passage in self.passages]
        scored = [item for item in scored if item[0] > 0]
        scored.sort(key=lambda item: item[0], reverse=True)
        chosen = scored[: max(1, top_k)]
        return {
            "ok": bool(chosen),
            "type": "kb",
            "query": query,
            "passages": [
                {
                    "doc": passage.doc,
                    "title": passage.title,
                    "excerpt": passage.excerpt(),
                    "score": round(score, 2),
                }
                for score, passage in chosen
            ],
            "sample": True,
            "note": "段落来自演示知识库，不是法律意见。",
        }

    def _score(self, query: str, passage: Passage) -> float:
        text = f"{passage.title}\n{passage.body}"
        score = 0.0
        for phrases, prefix in _DOC_BOOSTS:
            if passage.doc.startswith(prefix) and any(phrase in query for phrase in phrases):
                score += 8
        for phrase in _phrases_in(query):
            if phrase in passage.title:
                score += 4
            elif phrase in text:
                score += 1.6
        q_grams = _bigrams(query)
        p_grams = _bigrams(text)
        if q_grams and p_grams:
            overlap = len(q_grams & p_grams) / len(q_grams)
            score += overlap * 3
        return score


def _phrases_in(query: str) -> list[str]:
    lexicon = [
        "健康告知",
        "如实告知",
        "犹豫期",
        "可回溯",
        "双录",
        "适当性",
        "理赔",
        "投保",
        "退保",
        "信息披露",
        "承诺收益",
        "利益演示",
        "夸大",
        "误导",
        "核保",
        "承保",
        "现金价值",
        "等待期",
        "免责",
        "老年人",
        "销售行为",
        "报案",
        "材料",
        "双录",
        "怎么买",
    ]
    return [item for item in lexicon if item in query]


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text)
    return {compact[index : index + 2] for index in range(len(compact) - 1)}


_INDEX: KnowledgeIndex | None = None


def search_kb(query: str, top_k: int = 4) -> dict:
    global _INDEX
    if _INDEX is None:
        _INDEX = KnowledgeIndex()
    return _INDEX.search(query, top_k=top_k)


def reset_index() -> None:
    global _INDEX
    _INDEX = None


def search_directory(query: str, directory, boosts, top_k: int = 4) -> dict:
    """Search one domain's markdown folder. `boosts` maps phrases to a filename prefix."""
    from pathlib import Path

    passages: list[Passage] = []
    folder = Path(directory)
    for path in sorted(folder.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        parts = _HEADING.split(raw)
        intro = parts[0].strip()
        if intro:
            title = "概述"
            for line in intro.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            passages.append(Passage(path.name, title, intro))
        for part in parts[1:]:
            lines = part.strip().splitlines()
            if not lines:
                continue
            title = lines[0].strip()
            body = "\n".join(lines[1:]).strip()
            passages.append(Passage(path.name, title, body or title))

    def score(passage: Passage) -> float:
        text = f"{passage.title}\n{passage.body}"
        value = 0.0
        for phrases, prefix in boosts:
            if passage.doc.startswith(prefix) and any(phrase in query for phrase in phrases):
                value += 8
        q_grams = _bigrams(query)
        p_grams = _bigrams(text)
        if q_grams and p_grams:
            value += len(q_grams & p_grams) / len(q_grams) * 3
        return value

    ranked = [(score(item), item) for item in passages]
    ranked = [item for item in ranked if item[0] > 0]
    ranked.sort(key=lambda item: item[0], reverse=True)
    chosen = ranked[: max(1, top_k)]
    return {
        "ok": bool(chosen),
        "type": "kb",
        "query": query,
        "passages": [
            {
                "doc": passage.doc,
                "title": passage.title,
                "excerpt": passage.excerpt(),
                "score": round(value, 2),
            }
            for value, passage in chosen
        ],
        "sample": True,
        "note": "段落来自演示知识库，不是法律意见。",
    }
