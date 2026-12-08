"""产品对比的结论摘要。只按已入库字段计数，用固定模板拼接。不调用模型，不评价好坏。"""
from __future__ import annotations

COVER_ID = "cmp-cover"
COVER_TEXT = "保障责任未入库。本次对比正文没有保障责任条目。"
PREFIX_LEN = 8
# 默认关闭。数据补齐后改为 True，对比接口才会返回 summary，工作台才会显示结论摘要。
ENABLED = False


def plain(text: str) -> str:
    """去掉空白后的字符数所用的同一串。"""
    return "".join((text or "").split())


def _chars(sentences: list[dict]) -> int:
    return len(plain("".join(s["text"] for s in sentences)))


def _prefix(text: str) -> str:
    return plain(text)[:PREFIX_LEN]


def _pair(columns: list[dict], with_prefix: bool) -> tuple[list[dict], list[dict]]:
    blocks = [{"id": COVER_ID, "text": COVER_TEXT}]
    sentences = [{"text": "保障责任未入库。", "source_id": COVER_ID}]
    for i, col in enumerate(columns, 1):
        pid = str(col["product"]["id"])
        tag = f"第{i}款"
        exclusion = col.get("exclusion") or []
        if exclusion:
            blob = "\n".join(it.get("text") or "" for it in exclusion)
            sid = f"cmp-ex-{pid}"
            blocks.append({"id": sid, "text": blob})
            head = _prefix(exclusion[0].get("text") or "")
            if with_prefix and head:
                sentences.append({
                    "text": f"{tag}责任免除要点{len(exclusion)}条，首条起笔为「{head}」。",
                    "source_id": sid,
                })
            else:
                sentences.append({"text": f"{tag}责任免除要点{len(exclusion)}条。", "source_id": sid})
        else:
            note = col.get("exclusion_note") or "未入库"
            sid = f"cmp-ex-{pid}"
            blocks.append({"id": sid, "text": note})
            sentences.append({"text": f"{tag}责任免除未入库。", "source_id": sid})

        ratio = col.get("ratio") or []
        if ratio:
            blob = "\n".join(it.get("text") or "" for it in ratio)
            sid = f"cmp-ratio-{pid}"
            blocks.append({"id": sid, "text": blob})
            head = _prefix(ratio[0].get("text") or "")
            if with_prefix and head:
                sentences.append({
                    "text": f"{tag}给付比例要点{len(ratio)}条，首条起笔为「{head}」。",
                    "source_id": sid,
                })
            else:
                sentences.append({"text": f"{tag}给付比例要点{len(ratio)}条。", "source_id": sid})
        else:
            note = col.get("ratio_note") or "未入库"
            sid = f"cmp-ratio-{pid}"
            blocks.append({"id": sid, "text": note})
            sentences.append({"text": f"{tag}给付比例未入库。", "source_id": sid})

        benefit = col.get("benefit")
        sid = f"cmp-cv-{pid}"
        if benefit:
            text = benefit.get("condition_text") or "说明书示例"
            blocks.append({"id": sid, "text": text})
            sentences.append({"text": f"{tag}现金价值有说明书示例。", "source_id": sid})
        else:
            note = col.get("benefit_note") or "未入库"
            blocks.append({"id": sid, "text": note})
            sentences.append({"text": f"{tag}现金价值未入库。", "source_id": sid})
    return sentences, blocks


def summarize(columns: list[dict], max_chars: int = 300) -> dict:
    """返回句子、出处块、拼接正文和去空白字数。超过上限时先去掉「起笔」再从末句删，直到放得下。"""
    blocks: list[dict] = []
    chosen: list[dict] = []
    for with_prefix in (True, False):
        sentences, blocks = _pair(columns, with_prefix)
        while len(sentences) > 1 and _chars(sentences) > max_chars:
            sentences.pop()
        if _chars(sentences) <= max_chars:
            chosen = sentences
            break
    if not chosen:
        _, blocks = _pair(columns, False)
        chosen = [{"text": "保障责任未入库。", "source_id": COVER_ID}]
    text = "".join(s["text"] for s in chosen)
    return {"sentences": chosen, "blocks": blocks, "text": text, "chars": len(plain(text))}
