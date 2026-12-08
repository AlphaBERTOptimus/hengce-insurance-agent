"""产品对比的结论摘要。按已入库的结构化条款计数，并摘一条原文里的给付数字。

不调用模型，不评价好坏，不写推荐。每一句的出处都是正文里的一段原文。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

COVER_ID = "cmp-cover"
COVER_TEXT = "保障责任未入库。本次对比正文没有保障责任条目。"
# 30 款结构化条目齐了之后才打开。打开后对比接口才返回 summary。
ENABLED = True

_HEAD_RE = re.compile(
    r"(?m)^[ \t\f]*[（(]?\d{0,2}[）).、．]?[ \t]*([\u4e00-\u9fff（）]{2,18}保险金)[ \t]*$"
)
_FIG_RE = re.compile(r"\d+(?:\.\d+)?[ \t]*(?:%|倍)")


def plain(text: str) -> str:
    """去掉空白后的字符数所用的同一串。"""
    return "".join((text or "").split())


def _chars(sentences: list[dict]) -> int:
    return len(plain("".join(s["text"] for s in sentences)))


def load_clause(root: Path, pid: str) -> dict | None:
    """从 kb/structured 读一款已经校验过的条目。文件不在就返回 None。"""
    path = root / "kb" / "structured" / f"{pid}.json"
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    kept = [it for it in doc.get("items") or [] if it.get("status") == "已入库"]
    duty = [it for it in kept if it.get("kind") == "保障责任"]
    ratio = [it for it in kept if it.get("kind") == "给付比例"]
    exclusion = [it for it in kept if it.get("kind") == "责任免除"]
    gaps = []
    notes = []
    for f in doc.get("files") or []:
        if f.get("status") != "已入库" and f.get("kind"):
            gaps.append(f["kind"])
            if f.get("reason"):
                notes.append(f["reason"])
    for g in doc.get("gaps") or []:
        if g.get("kind") and g["kind"] not in gaps:
            gaps.append(g["kind"])
            if g.get("reason"):
                notes.append(g["reason"])
    point = _ratio_point(ratio)
    ex_quote = _exclusion_quote(exclusion)
    duty_quote = (duty[0].get("quote") or "") if duty else ""
    return {
        "duty": len(duty),
        "ratio": len(ratio),
        "exclusion": len(exclusion),
        "gaps": gaps,
        "gap_text": " ".join(notes),
        "ratio_name": point[0] if point else "",
        "ratio_figs": point[1] if point else [],
        "ratio_quote": point[2] if point else "",
        "exclusion_quote": ex_quote,
        "duty_quote": duty_quote,
    }


def _heading_before(quote: str, index: int) -> str:
    found = _HEAD_RE.findall(quote[:index])
    return found[-1] if found else ""


def _ratio_point(items: list[dict]) -> tuple[str, list[str], str] | None:
    """取第一条能在引文里对上名称和数字的给付比例。同一标题下的多个数字写在一起。"""
    for it in items:
        quote = it.get("quote") or ""
        figs = [f for f in it.get("figures") or [] if f.get("unit") in ("%", "倍") and f.get("raw") in quote]
        if not figs:
            continue
        first_at = int(figs[0].get("quote_index") or 0)
        stored = it.get("name") or ""
        if stored.endswith("保险金") and stored in quote[:first_at] and len(stored) <= 24:
            name = stored
        else:
            name = _heading_before(quote, first_at)
        if not name or name not in quote:
            continue
        raws = []
        for fig in figs:
            current = _heading_before(quote, int(fig.get("quote_index") or 0))
            if raws and current and current != name:
                break
            raws.append(fig["raw"])
        if raws:
            return name, raws, quote
    return None


def _exclusion_quote(items: list[dict]) -> str:
    for it in items:
        quote = it.get("quote") or ""
        if "因下列" in quote or "不承担" in quote:
            return quote
    return (items[0].get("quote") or "") if items else ""


def _legacy_fig(text: str) -> str:
    m = _FIG_RE.search(text or "")
    return m.group(0) if m else ""


def _add(sentences: list[dict], blocks: list[dict], text: str, sid: str, body: str) -> None:
    if not text or not body:
        return
    sentences.append({"text": text, "source_id": sid})
    if not any(b["id"] == sid for b in blocks):
        blocks.append({"id": sid, "text": body})


def _from_clause(tag: str, pid: str, clause: dict, sentences: list[dict], blocks: list[dict]) -> None:
    if clause.get("ratio_name") and clause.get("ratio_figs") and clause.get("ratio_quote"):
        figs = "、".join(clause["ratio_figs"])
        _add(sentences, blocks,
             f"{tag}{clause['ratio_name']}给付{figs}。",
             f"cmp-q-ratio-{pid}", clause["ratio_quote"])
    if clause.get("exclusion"):
        _add(sentences, blocks,
             f"{tag}责任免除{clause['exclusion']}条。",
             f"cmp-q-ex-{pid}", clause.get("exclusion_quote") or f"{tag}责任免除")
    if clause.get("duty"):
        _add(sentences, blocks,
             f"{tag}保障责任{clause['duty']}条。",
             f"cmp-q-duty-{pid}", clause.get("duty_quote") or f"{tag}保障责任")
    if clause.get("gaps"):
        _add(sentences, blocks,
             f"{tag}没有{'、'.join(clause['gaps'])}。",
             f"cmp-q-gap-{pid}", clause.get("gap_text") or "、".join(clause["gaps"]))


def _from_columns(tag: str, pid: str, col: dict, sentences: list[dict], blocks: list[dict]) -> None:
    exclusion = col.get("exclusion") or []
    ratio = col.get("ratio") or []
    if exclusion:
        blob = "\n".join(it.get("text") or "" for it in exclusion)
        _add(sentences, blocks, f"{tag}责任免除{len(exclusion)}条。", f"cmp-ex-{pid}", blob)
    else:
        note = col.get("exclusion_note") or "未入库"
        _add(sentences, blocks, f"{tag}责任免除未入库。", f"cmp-ex-{pid}", note)
    if ratio:
        blob = "\n".join(it.get("text") or "" for it in ratio)
        fig = _legacy_fig(blob)
        text = f"{tag}给付比例写明{fig}。" if fig else f"{tag}给付比例{len(ratio)}条。"
        _add(sentences, blocks, text, f"cmp-ratio-{pid}", blob)
    else:
        note = col.get("ratio_note") or "未入库"
        _add(sentences, blocks, f"{tag}给付比例未入库。", f"cmp-ratio-{pid}", note)
    benefit = col.get("benefit")
    if benefit:
        text = benefit.get("condition_text") or "说明书示例"
        _add(sentences, blocks, f"{tag}现金价值有说明书示例。", f"cmp-cv-{pid}", text)
    else:
        note = col.get("benefit_note") or "未入库"
        _add(sentences, blocks, f"{tag}现金价值未入库。", f"cmp-cv-{pid}", note)


def summarize(columns: list[dict], max_chars: int = 300) -> dict:
    """返回句子、出处块、拼接正文和去空白字数。超过上限时从末句删，直到放得下。"""
    sentences: list[dict] = []
    blocks: list[dict] = []
    for i, col in enumerate(columns, 1):
        pid = str(col.get("product", {}).get("id") or i)
        tag = f"第{i}款"
        clause = col.get("clause")
        if clause:
            _from_clause(tag, pid, clause, sentences, blocks)
        else:
            _from_columns(tag, pid, col, sentences, blocks)
    while len(sentences) > 1 and _chars(sentences) > max_chars:
        sentences.pop()
    if sentences and _chars(sentences) > max_chars:
        # 只留最短的那句仍然对得上出处的话。再放不下就用封面句。
        short = min(sentences, key=lambda s: len(plain(s["text"])))
        if len(plain(short["text"])) <= max_chars:
            sentences = [short]
        else:
            blocks.append({"id": COVER_ID, "text": COVER_TEXT})
            sentences = [{"text": "保障责任未入库。", "source_id": COVER_ID}]
    text = "".join(s["text"] for s in sentences)
    return {"sentences": sentences, "blocks": blocks, "text": text, "chars": len(plain(text))}
