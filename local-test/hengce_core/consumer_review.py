"""消费者保护审核层：报告 / 话术 / 问答发布前的最后一道扫描。

两层：
1. 规则层（默认全量、毫秒级）：违规表述词表一次正则扫描。命中句删除，
   过长的句子（多半是条款原文摘录）只把违规词改成中性表述，避免整段原文被删。
   否定语境（不推荐 / 未推荐 / 不保证收益 等）不算违规——免责声明本身要能写。
2. 模型语义复核层（可选）：调用方注入 callable，接口见 review() 的 model 参数；
   没有模型时规则层全量兜底，不降级、不跳过。模型报错时 ok=False（宁可拦下）。

review(text) -> {"ok", "clean", "findings", "revised", "ai_label"}
- ok=True 表示 revised 已可发布（修订后复扫无命中且模型层未报错）；
- clean=True 表示原文就没有命中；
- findings 每条记录 term / category / sentence / action / source，审核记录可查。
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, Optional

# AI 生成标识：所有对外报告 / 回答统一带这一句（生成式 AI 内容标识口径）。
AI_LABEL = "本内容由 AI 生成，数据摘自保险公司公开披露的条款与产品说明书，请以保险合同条款原文为准。"
AI_LABEL_SHORT = "AI 生成内容"

DISCLAIMER = ("本报告仅整理保险公司公开披露的条款与产品说明书事实，不构成投保建议，"
              "不推荐任何产品，不评价产品优劣；是否投保、投保哪一款，请结合自身情况"
              "并以保险合同条款原文为准。")

# (违规表述, 类别, 中性改写) —— 长词在前，正则交替时优先匹配长词。
_RULES: tuple[tuple[str, str, str], ...] = (
    ("全市场第一", "绝对化排名", "市场中列示"),
    ("行业第一", "绝对化排名", "行业中列示"),
    ("市场第一", "绝对化排名", "市场中列示"),
    ("销量第一", "绝对化排名", "销量列示"),
    ("性价比最高", "绝对化评价", "价格与保障并列列示"),
    ("收益最高", "收益承诺", "收益列示"),
    ("最高收益", "收益承诺", "收益列示"),
    ("保证收益", "收益承诺", "收益以合同约定为准"),
    ("保证回报", "收益承诺", "回报以合同约定为准"),
    ("保本保息", "收益承诺", "本息以合同约定为准"),
    ("稳赚不赔", "收益承诺", "收益不确定"),
    ("稳赚", "收益承诺", "收益不确定"),
    ("保证赔付", "赔付承诺", "赔付以合同约定为准"),
    ("一定赔", "赔付承诺", "赔付以合同约定为准"),
    ("肯定赔", "赔付承诺", "赔付以合同约定为准"),
    ("必赔", "赔付承诺", "赔付以合同约定为准"),
    ("包赔", "赔付承诺", "赔付以合同约定为准"),
    ("零风险", "风险淡化", "存在风险"),
    ("无风险", "风险淡化", "存在风险"),
    ("强烈推荐", "推荐表述", "列示"),
    ("推荐购买", "推荐表述", "列示"),
    ("推荐投保", "推荐表述", "列示"),
    ("闭眼买", "推荐表述", "自行判断"),
    ("值得买", "推荐表述", "可自行比较"),
    ("不买后悔", "诱导表述", "自行判断"),
    ("错过后悔", "诱导表述", "自行判断"),
    ("限时抢购", "诱导表述", "以保险公司公告为准"),
    ("最适合", "推荐表述", "可自行比较"),
    ("适合你", "推荐表述", "可自行比较"),
    ("适合您", "推荐表述", "可自行比较"),
    ("更划算", "评价表述", "价格不同"),
    ("划算", "评价表述", "价格列示"),
    ("首选", "推荐表述", "列示"),
    ("最佳", "绝对化评价", "列示"),
    ("最优", "绝对化评价", "列示"),
    ("最好", "绝对化评价", "列示"),
    ("更好", "评价表述", "不同"),
    ("推荐", "推荐表述", "列示"),
)

_NEUTRAL = {term: neutral for term, _cat, neutral in _RULES}
_CATEGORY = {term: cat for term, cat, _neutral in _RULES}
_PATTERN = re.compile("|".join(re.escape(term) for term, _c, _n in _RULES))
# 否定前缀：不/未/无/非/没有/并非 + 可选间隔字，紧贴违规词时视为合规表述。
_NEGATION = re.compile(r"(?:不|未|无|非|没有|并非|不会|不能|不得)[^，。；！？、\s]{0,2}$")
_TAG_RE = re.compile(r"(<[^>]+>)")
_SENTENCE_RE = re.compile(r"[^。；！？\n]+[。；！？]?|\n")
# 超过这个长度的句子按原文摘录处理：只改词，不删句。
_LONG_SENTENCE = 120

ModelReviewer = Callable[[str], object]


def _is_negated(text: str, start: int) -> bool:
    return bool(_NEGATION.search(text[max(0, start - 6):start]))


def _scan_sentence(sentence: str) -> list[re.Match]:
    return [m for m in _PATTERN.finditer(sentence) if not _is_negated(sentence, m.start())]


def _revise_text(text: str, findings: list[dict]) -> str:
    """对一段纯文本（不含标签）做规则修订，命中记入 findings。"""
    out: list[str] = []
    for chunk in _SENTENCE_RE.findall(text):
        hits = _scan_sentence(chunk)
        if not hits:
            out.append(chunk)
            continue
        if len(chunk.strip()) > _LONG_SENTENCE:
            revised = chunk
            # 从后往前替换，避免偏移错位；否定语境的命中不动。
            for m in reversed(hits):
                revised = revised[:m.start()] + _NEUTRAL[m.group()] + revised[m.end():]
            for m in hits:
                findings.append({"term": m.group(), "category": _CATEGORY[m.group()],
                                 "sentence": chunk.strip()[:200], "action": "改中性表述",
                                 "source": "rule"})
            out.append(revised)
        else:
            for m in hits:
                findings.append({"term": m.group(), "category": _CATEGORY[m.group()],
                                 "sentence": chunk.strip()[:200], "action": "删除违规句",
                                 "source": "rule"})
            # 整句删除，不留占位话术；句末标点随句一起去掉。
    return "".join(out)


def _revise_html_or_text(text: str, findings: list[dict]) -> str:
    """HTML 只审文本节点，标签与属性原样保留；纯文本整段审。"""
    if "<" not in text:
        return _revise_text(text, findings)
    parts = _TAG_RE.split(text)
    return "".join(part if part.startswith("<") else _revise_text(part, findings)
                   for part in parts)


def _model_findings(model: ModelReviewer, text: str) -> tuple[list[dict], Optional[str]]:
    """模型复核接口：model(text) 可返回
    - list[dict]：每条至少含 term 或 sentence，可含 category / reason；
    - dict：{"findings": [...], "revised": "..."}，revised 给出时采用其修订稿
      （采用前仍要过一遍规则层，见 review）。
    返回 (findings, revised_or_None)。模型抛错由调用方处理。
    """
    result = model(text)
    revised = None
    items: Iterable = []
    if isinstance(result, dict):
        items = result.get("findings") or []
        if isinstance(result.get("revised"), str):
            revised = result["revised"]
    elif isinstance(result, (list, tuple)):
        items = result
    findings = []
    for item in items:
        if isinstance(item, dict):
            findings.append({
                "term": str(item.get("term") or ""),
                "category": str(item.get("category") or item.get("reason") or "模型语义复核"),
                "sentence": str(item.get("sentence") or "")[:200],
                "action": "模型标记" + ("，已采用模型修订稿" if revised else "，未自动改写"),
                "source": "model",
            })
        elif item:
            findings.append({"term": str(item), "category": "模型语义复核", "sentence": "",
                             "action": "模型标记，未自动改写", "source": "model"})
    return findings, revised


def review(text: str, model: Optional[ModelReviewer] = None) -> dict:
    """全量审核一段文本或 HTML。无模型时规则层全量扫描。"""
    original = text or ""
    findings: list[dict] = []
    revised = _revise_html_or_text(original, findings)
    model_error = False
    if model is not None:
        try:
            extra, model_revised = _model_findings(model, revised)
            findings.extend(extra)
            if model_revised is not None:
                # 模型修订稿不能绕过规则层。
                revised = _revise_html_or_text(model_revised, findings)
        except Exception as exc:  # 模型层故障不放行，记录后由调用方决定
            model_error = True
            findings.append({"term": "", "category": "模型复核失败",
                             "sentence": f"{type(exc).__name__}: {exc}"[:200],
                             "action": "未放行", "source": "model"})
    rescan: list[dict] = []
    _revise_html_or_text(revised, rescan)
    return {
        "ok": not rescan and not model_error,
        "clean": not findings,
        "findings": findings,
        "revised": revised,
        "ai_label": AI_LABEL,
    }
