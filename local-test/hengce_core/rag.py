"""产品感知的本地检索（移植自 hengce/insurance_assistant/rag.py，PRODUCT_AWARE 默认开启）。

专业版：段落从自建知识库 catalog.db 读取（说明书、条款切段 + 责任免除 / 给付比例要点）；
按档位限制可检索的产品集合由调用方传入 allowed。
「责任免除」「给付比例」两类问题对标题含对应字样的段落加权；给付比例单独一组，不并入保险责任。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_HEADING = re.compile(r"^##\s+", re.MULTILINE)

_SECTION_HINTS = (
    (("等待期", "观察期"), ("等待期", "观察期")),
    (("犹豫期",), ("犹豫期",)),
    (("投保年龄", "多少岁", "几岁", "投保范围", "能不能买", "年龄"), ("投保范围", "投保年龄", "投保条件", "承保年龄")),
    (("保险期间", "保多久", "保障期", "保到"), ("保险期间", "保障期间")),
    (("交费", "缴费", "怎么交", "交多久"), ("交费", "缴费", "保险费的支付")),
    (("保障计划", "保险责任", "保什么", "赔什么"), ("保险责任", "保障计划", "保险金", "利益")),
    (("退保", "现金价值", "解除合同", "拿回"), ("犹豫期后", "解除合同", "退保", "现金价值")),
)

# 专项加权：标题含「责任免除」「给付比例」的段落。给付比例与保险责任分开，单独加权。
EXCLUSION_ASKS = ("不赔", "免责", "责任免除", "除外", "不承担", "哪些情况不")
RATIO_ASKS = ("给付比例", "赔付比例", "比例", "百分之", "%", "％", "赔多少", "按多少", "几成", "多少倍")
_FIELD_BONUS = {"责任免除": 8.0, "给付比例": 10.0}
_FIELD_FILE_BONUS = 3.0  # 来自整理好的要点文件，再加一点


def asked_fields(query: str) -> list[str]:
    out = []
    if any(a in query for a in EXCLUSION_ASKS):
        out.append("责任免除")
    if any(a in query for a in RATIO_ASKS):
        out.append("给付比例")
    return out


# 问题类型（只用于运营统计，不保存问题原文）
QUESTION_TYPES = (
    (("等待期", "观察期"), "等待期"),
    (("犹豫期",), "犹豫期"),
    (("投保年龄", "多少岁", "几岁", "投保范围", "能不能买", "年龄"), "投保范围 / 年龄"),
    (("保险期间", "保多久", "保障期", "保到"), "保险期间"),
    (("交费", "缴费", "怎么交", "交多久"), "交费方式"),
    (("给付比例", "赔付比例", "百分之", "赔多少", "几成"), "给付比例"),
    (("不赔", "免责", "责任免除", "除外"), "责任免除"),
    (("保障计划", "保险责任", "保什么", "赔什么", "保险金"), "保障计划 / 保险责任"),
    (("退保", "现金价值", "解除合同", "拿回"), "退保 / 现金价值"),
    (("理赔", "报案", "材料", "申请"), "理赔"),
)

_LEXICON = ("健康告知", "如实告知", "犹豫期", "可回溯", "双录", "适当性", "理赔", "投保", "退保",
            "信息披露", "承诺收益", "利益演示", "夸大", "误导", "核保", "承保", "现金价值", "等待期",
            "免责", "老年人", "销售行为", "报案", "材料", "双录", "怎么买")


@dataclass(frozen=True)
class Passage:
    doc: str
    title: str
    body: str
    product: str = ""
    doctype: str = ""
    section: str = ""
    product_id: str = ""
    field: str = ""      # 责任免除 / 给付比例 / ''
    is_field: bool = False  # 来自要点文件

    def excerpt(self, limit: int = 700) -> str:
        text = re.sub(r"[ \t]+", " ", self.body).strip()
        text = re.sub(r"\n{2,}", "\n", text)
        return text if len(text) <= limit else text[: limit - 1] + "…"


def _bigrams(text: str) -> set[str]:
    compact = re.sub(r"\s+", "", text)
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def _core_name(name: str) -> str:
    core = re.sub(r"（[^）]*）|「|」|\(|\)", "", name)
    for prefix in ("中英人寿", "中意", "中信保诚", "同方全球", "人寿保险有限公司"):
        core = core.replace(prefix, "")
    return core


def question_type(query: str) -> str:
    for asks, label in QUESTION_TYPES:
        if any(a in query for a in asks):
            return label
    return "其他"


class KnowledgeIndex:
    """内存检索索引。from_catalog() 从自建知识库加载；保留 folder 加载方式兼容旧测试站的 kb/md。"""

    def __init__(self, folder: Path | None = None, passages: list[Passage] | None = None) -> None:
        self.folder = Path(folder) if folder else None
        self.passages = passages if passages is not None else self._load()
        self.products = sorted({p.product for p in self.passages if p.product})

    @classmethod
    def from_catalog(cls, conn) -> "KnowledgeIndex":
        rows = conn.execute(
            "SELECT p.product_id, r.product_name, p.doctype, p.section, p.body, p.field, p.is_field "
            "FROM passages p JOIN products r USING(product_id) WHERE r.kb_status='已入库' ORDER BY p.id").fetchall()
        ps = [Passage(doc=r[0], title=f"{r[1]}｜{r[2]}｜{r[3]}", body=r[4], product=r[1], doctype=r[2], section=r[3],
                      product_id=r[0], field=r[5], is_field=bool(r[6])) for r in rows]
        return cls(passages=ps)

    def _load(self) -> list[Passage]:
        out: list[Passage] = []
        for path in sorted(self.folder.glob("*.md")):
            parts = _HEADING.split(path.read_text(encoding="utf-8"))
            for part in parts[1:]:
                lines = part.strip().splitlines()
                if not lines:
                    continue
                title = lines[0].strip()
                body = "\n".join(lines[1:]).strip()
                bits = title.split("｜")
                if len(bits) >= 3:
                    out.append(Passage(path.name, title, body or title, bits[0], bits[1], "｜".join(bits[2:])))
        return out

    def match_product(self, query: str, allowed: set[str] | None = None) -> tuple[str, str]:
        """返回 (产品名, exact|fuzzy|'')。重合度够但不是原文里的全名时，不要当成已经点名。"""
        names = [n for n in self.products if allowed is None or n in allowed]
        for name in sorted(names, key=len, reverse=True):
            if name and name in query:
                return name, "exact"
        best, best_score = "", 0.0
        q = _bigrams(query)
        for name in names:
            grams = _bigrams(_core_name(name))
            if grams:
                hit = len(grams & q) / len(grams)
                if hit > best_score:
                    best, best_score = name, hit
        if best_score >= 0.6:
            return best, "fuzzy"
        return "", ""

    def _score(self, query: str, p: Passage) -> float:
        text = f"{p.title}\n{p.body}"
        score = 0.0
        for phrase in _LEXICON:
            if phrase in query:
                score += 4 if phrase in p.title else (1.6 if phrase in text else 0)
        qg, pg = _bigrams(query), _bigrams(text)
        if qg and pg:
            score += len(qg & pg) / len(qg) * 3
        return score

    @staticmethod
    def _section_bonus(query: str, p: Passage) -> float:
        bonus = 0.0
        for asks, heads in _SECTION_HINTS:
            if any(a in query for a in asks) and any(h in p.section for h in heads):
                bonus += 6
        for f in asked_fields(query):
            if f in p.section:
                bonus += _FIELD_BONUS[f] + (_FIELD_FILE_BONUS if p.is_field else 0)
        if p.doctype == "产品说明书":
            bonus += 0.5
        return bonus

    def search(self, query: str, top_k: int = 4, allowed: set[str] | None = None) -> dict:
        pool_all = [p for p in self.passages if allowed is None or p.product in allowed]
        product, kind = self.match_product(query, allowed)
        if kind == "fuzzy":
            return {"product": "", "hits": [], "clarify": f"你问的是《{product}》吗"}
        if product:
            pool = [p for p in pool_all if p.product == product]
            q = query.replace(product, "") or query
            scored = [(self._score(q, p) + self._section_bonus(query, p), p) for p in pool]
            scored = sorted([s for s in scored if s[0] > 0], key=lambda s: s[0], reverse=True)
            if scored:
                return {"product": product, "hits": scored[:top_k]}
        scored = [(self._score(query, p), p) for p in pool_all]
        scored = sorted([s for s in scored if s[0] > 0], key=lambda s: s[0], reverse=True)
        return {"product": "", "hits": scored[:top_k]}
