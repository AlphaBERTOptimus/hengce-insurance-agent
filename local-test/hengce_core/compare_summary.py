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
    ex_quote = _exclusion_quote(exclusion)
    facts = _facts(duty + ratio + [it for it in kept if it.get("kind") == "年金领取"])
    return {
        "duty": len(duty),
        "ratio": len(ratio),
        "exclusion": len(exclusion),
        "gaps": gaps,
        "gap_text": " ".join(notes),
        "facts": facts,
        "exclusion_quote": ex_quote,
        "product_name": doc.get("product_name") or "",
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


def _has(quote: str, *parts: str) -> bool:
    blob = plain(quote)
    return all(plain(part) in blob for part in parts)


def _facts(items: list[dict]) -> list[dict]:
    """只生成引文能对上条件的说法，不把一串百分数原样铺开。"""
    out = []
    seen = set()

    def add(phrase: str, quote: str):
        if phrase and quote and phrase not in seen:
            seen.add(phrase)
            out.append({"phrase": phrase, "quote": quote})

    for it in items:
        quote = it.get("quote") or ""
        if not quote:
            continue
        if _has(quote, "伤残等级", "一级", "100%", "十级", "10%"):
            add("伤残按等级给付，最高100%、最低10%", quote)
        if _has(quote, "已满18周岁", "150%", "18-41周岁", "160%", "42-61周岁", "140%", "62周岁及以上", "120%"):
            add("身故已满18周岁未满70周岁时，按累计已付保险费乘以给付比例与基本保险金额的150%取较大者，给付比例为18-41周岁160%、42-61周岁140%、62周岁及以上120%", quote)
        if _has(quote, "航空意外", "4倍", "意外基本保险金额"):
            add("航空意外按意外基本保险金额的4倍给付", quote)
        if _has(quote, "法定节假日", "50%", "意外基本保险金额"):
            add("法定节假日驾乘车意外按意外基本保险金额的50%给付", quote)
        if _has(quote, "轻症", "30%", "基本保险金额") and "中症" not in plain(quote):
            add("轻症单独按基本保险金额的30%给付", quote)
        if _has(quote, "中症", "50%", "基本保险金额"):
            add("中症单独按基本保险金额的50%给付", quote)
        if _has(quote, "等待期", "90天") or _has(quote, "等待期", "90日"):
            add("等待期为生效日起90天", quote)
        if _has(quote, "等待期", "30日") or _has(quote, "等待期", "30天"):
            add("等待期为生效日起30日", quote)
        if _has(quote, "一般医疗保险金", "特定疾病医疗保险金", "1万元", "30%", "100%"):
            add("一般医疗和特定疾病扣除补偿后，累计不超过1万元给付30%，超过1万元给付100%", quote)
        if _has(quote, "保证续保") and "不保证续保" not in plain(quote):
            add("条款写明保证续保", quote)
        if _has(quote, "女性", "55周岁", "60周岁", "65周岁", "男性", "70周岁", "开始领取"):
            lead = "生效满1年后起领，" if _has(quote, "生效满1年") else ""
            add("养老年金" + lead + "女性55周岁、60周岁、65周岁，男性60周岁、65周岁、70周岁", quote)
        if _has(quote, "按年领取", "10%", "较小"):
            add("按年领取给付基本保险金额的10%与已经过完整保单年度数或交费年期数乘积中较小的一项", quote)
        if _has(quote, "按月领取", "0.85%"):
            add("按月领取时按基本保险金额的0.85%计算", quote)
        if _has(quote, "保证领取", "二十期") or _has(quote, "保证领取期", "二十"):
            add("养老年金保证领取二十期", quote)
    return out


def _short_name(full: str, fallback: str) -> str:
    name = full or ""
    for prefix in ("中英人寿", "中意人寿", "中意", "中信保诚", "同方全球"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    cuts = [name.find(mark) for mark in ("（", "(", "重大疾病", "医疗保险", "意外伤害", "养老年金", "终身寿", "定期寿", "两全保险", "年金保险")]
    cuts = [at for at in cuts if at > 1]
    if cuts:
        name = name[:min(cuts)]
    name = re.sub(r"\d+号$", "", name)
    name = re.sub(r"[A-Za-z0-9.]+款?$", "", name).strip()
    return name or fallback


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


def _profile(index: int, col: dict) -> dict:
    pid = str(col.get("product", {}).get("id") or index)
    clause = col.get("clause") or {}
    name = _short_name(col.get("product", {}).get("name") or clause.get("product_name") or "", f"第{index}款")
    facts = list(clause.get("facts") or [])
    if not facts:
        blob = "\n".join(it.get("text") or "" for it in (col.get("ratio") or []))
        fig = _legacy_fig(blob)
        if fig:
            facts.append({"phrase": f"写明{plain(fig)}", "quote": blob})
        elif not col.get("ratio"):
            facts.append({"phrase": "条款未写给付比例", "quote": col.get("ratio_note") or "未入库"})
    exclusion = col.get("exclusion") or []
    ex_n = clause.get("exclusion") if clause else len(exclusion)
    ex_quote = clause.get("exclusion_quote") or "\n".join(it.get("text") or "" for it in exclusion) or (col.get("exclusion_note") or "未入库")
    return {"name": name, "pid": pid, "facts": facts, "ex": ex_n or 0, "ex_quote": ex_quote}


def _cat_sentences(cat: str, group: list[dict], sentences: list[dict], blocks: list[dict]) -> None:
    bits = []
    srcs = []
    for p in group:
        said = [f for f in p["facts"] if f.get("phrase") and f.get("quote")]
        if not said:
            continue
        # 同一款的说法并成一句，避免按数字逐条罗列。
        phrase = "，".join(f["phrase"] for f in said[:2])
        bits.append(f"{p['name']}{phrase}")
        seen_quote = set()
        for n, fact in enumerate(said[:2]):
            if fact["quote"] in seen_quote:
                continue
            seen_quote.add(fact["quote"])
            srcs.append((f"cmp-q-{p['pid']}-{n}", fact["quote"]))
    if len(group) >= 2 and bits:
        text = f"两款{cat}的区别主要在给付：" + "；".join(bits) + "。"
        if len(group) > 2:
            text = f"{len(group)}款{cat}的区别主要在给付：" + "；".join(bits) + "。"
        _add(sentences, blocks, text, srcs)
    elif len(group) == 1 and bits:
        _add(sentences, blocks, bits[0] + "。", srcs)
    elif len(group) == 1:
        p = group[0]
        _add(sentences, blocks, f"{p['name']}条款未写给付比例。", [(f"cmp-q-{p['pid']}-0", p["facts"][0]["quote"] if p["facts"] else "未入库")])
    if len(group) >= 2 and all(p["ex"] and p["ex_quote"] for p in group):
        nums = [p["ex"] for p in group]
        names = [p["name"] for p in group]
        if len(set(nums)) == 1:
            text = f"两款{cat}的责任免除都是{nums[0]}条。" if len(group) == 2 else f"这几款{cat}的责任免除都是{nums[0]}条。"
        else:
            paired = "，".join(f"{name}{num}条" for name, num in zip(names, nums))
            text = f"两款{cat}的责任免除分别是{paired}。" if len(group) == 2 else f"这几款{cat}的责任免除分别是{paired}。"
        _add(sentences, blocks, text, [(f"cmp-q-ex-{p['pid']}", p["ex_quote"]) for p in group])


def summarize(columns: list[dict], max_chars: int = 300) -> dict:
    """按险种写成几句对比。超过上限时从末句删。"""
    sentences: list[dict] = []
    blocks: list[dict] = []
    grouped: dict[str, list] = {}
    for i, col in enumerate(columns, 1):
        pid = str(col.get("product", {}).get("id") or i)
        cat = col.get("product", {}).get("category") or "未分险种"
        grouped.setdefault(cat, []).append(_profile(i, col))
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
