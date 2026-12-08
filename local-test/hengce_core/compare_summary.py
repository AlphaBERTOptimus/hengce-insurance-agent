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
        name = _heading_before(quote, first_at)
        if not name and stored in quote and len(stored) <= 24:
            name = stored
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


def _add(sentences: list[dict], blocks: list[dict], text: str, sources: list[tuple[str, str]]) -> None:
    sources = [(sid, body) for sid, body in sources if sid and body]
    if not text or not sources:
        return
    sentences.append({"text": text, "source_id": sources[0][0], "source_ids": [sid for sid, _ in sources]})
    for sid, body in sources:
        if not any(b["id"] == sid for b in blocks):
            blocks.append({"id": sid, "text": body})


_CATS = ("重疾", "医疗", "意外", "寿险", "年金")


def _point(tag: str, pid: str, col: dict) -> dict:
    """一款产品在摘要里用得上的给付要点和责任免除条数，出处都是原文。"""
    clause = col.get("clause") or {}
    if clause:
        figs = "、".join(clause.get("ratio_figs") or [])
        name = clause.get("ratio_name") or ""
        ratio = f"{tag}{name}给付{figs}" if name and figs and clause.get("ratio_quote") else ""
        return {
            "tag": tag, "pid": pid,
            "ratio": ratio,
            "ratio_src": (f"cmp-q-ratio-{pid}", clause.get("ratio_quote") or ""),
            "ex": clause.get("exclusion") or 0,
            "ex_src": (f"cmp-q-ex-{pid}", clause.get("exclusion_quote") or ""),
            "light": "轻症" in (clause.get("ratio_quote") or "") or "轻症" in name,
        }
    ratio_items = col.get("ratio") or []
    blob = "\n".join(it.get("text") or "" for it in ratio_items)
    fig = _legacy_fig(blob)
    ratio = f"{tag}给付比例写明{fig}" if fig else ""
    exclusion = col.get("exclusion") or []
    return {
        "tag": tag, "pid": pid,
        "ratio": ratio,
        "ratio_src": (f"cmp-ratio-{pid}", blob or (col.get("ratio_note") or "未入库")),
        "ex": len(exclusion),
        "ex_src": (f"cmp-ex-{pid}", "\n".join(it.get("text") or "" for it in exclusion) or (col.get("exclusion_note") or "未入库")),
        "light": "轻症" in blob,
        "ratio_missing": not ratio_items,
    }


def _ex_sentence(group: list[dict]) -> tuple[str, list] | None:
    known = [p for p in group if p["ex"] and p["ex_src"][1]]
    if len(known) >= 2:
        a, b = known[0], known[1]
        if a["ex"] == b["ex"]:
            text = f"{a['tag']}责任免除{a['ex']}条，与{b['tag']}同为{b['ex']}条。"
        elif a["ex"] < b["ex"]:
            text = f"{a['tag']}的责任免除有{a['ex']}条，比{b['tag']}的{b['ex']}条少。"
        else:
            text = f"{a['tag']}的责任免除有{a['ex']}条，比{b['tag']}的{b['ex']}条多。"
        return text, [a["ex_src"], b["ex_src"]]
    if len(known) == 1:
        p = known[0]
        return f"{p['tag']}责任免除{p['ex']}条。", [p["ex_src"]]
    return None


def _cat_sentences(cat: str, group: list[dict], sentences: list[dict], blocks: list[dict]) -> None:
    n = len(group)
    head = f"{n}款{cat}" if n > 1 else f"{cat}这一款"
    with_ratio = [p for p in group if p["ratio"]]
    without = [p for p in group if not p["ratio"]]
    if with_ratio:
        bits = [p["ratio"] for p in with_ratio]
        srcs = [p["ratio_src"] for p in with_ratio]
        if len(with_ratio) == 1 and without and n > 1:
            other = without[0]
            text = f"{head}里，{with_ratio[0]['ratio']}，{other['tag']}条款未写这项给付比例。"
            srcs = srcs + [other["ratio_src"]]
        elif n == 1:
            text = f"{head}，{with_ratio[0]['ratio']}。"
        else:
            text = f"{head}里，" + "，".join(bits) + "。"
        _add(sentences, blocks, text, srcs)
    elif n == 1:
        _add(sentences, blocks, f"{head}，条款未写入给付比例。", [group[0]["ratio_src"]])
    ex = _ex_sentence(group)
    if ex and (n == 1 or not with_ratio or ex[0] not in "".join(s["text"] for s in sentences[-1:])):
        # 单款时把免除并进上一句，避免变成清单。
        if n == 1 and sentences and sentences[-1]["text"].startswith(head):
            extra, srcs = ex
            sentences[-1]["text"] = sentences[-1]["text"][:-1] + "，" + extra
            sentences[-1]["source_ids"] = list(dict.fromkeys(sentences[-1]["source_ids"] + [s[0] for s in srcs]))
            sentences[-1]["source_id"] = sentences[-1]["source_ids"][0]
            for sid, body in srcs:
                if body and not any(b["id"] == sid for b in blocks):
                    blocks.append({"id": sid, "text": body})
        else:
            _add(sentences, blocks, ex[0], ex[1])


def summarize(columns: list[dict], max_chars: int = 300) -> dict:
    """按险种写成几句对比。超过上限时从末句删。"""
    sentences: list[dict] = []
    blocks: list[dict] = []
    grouped: dict[str, list] = {}
    for i, col in enumerate(columns, 1):
        pid = str(col.get("product", {}).get("id") or i)
        cat = col.get("product", {}).get("category") or "未分险种"
        grouped.setdefault(cat, []).append(_point(f"第{i}款", pid, col))
    order = [c for c in _CATS if c in grouped] + [c for c in grouped if c not in _CATS]
    for cat in order:
        _cat_sentences(cat, grouped[cat], sentences, blocks)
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
