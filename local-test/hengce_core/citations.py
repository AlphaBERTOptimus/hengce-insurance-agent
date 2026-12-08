"""核对模型回答里的 [n] 是否指向本次检索到的段落，数字是否出现在对应引文中。"""

from __future__ import annotations

import re

_CITE = re.compile(r"\[(\d+)\]")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def review_citations(answer: str, bodies: list[str]) -> dict:
    """bodies 按 [1]、[2] 的顺序排列。

    编号超出范围时降级为展示原文。编号有效但数字不在被引用段落里时，在答案后标注。
    """
    text = answer or ""
    refs = [int(n) for n in _CITE.findall(text)]
    bad = sorted({n for n in refs if n < 1 or n > len(bodies)})
    if bad:
        shown = "、".join(str(n) for n in bad)
        return {
            "ok": False,
            "action": "downgrade",
            "answer": f"引用编号 [{shown}] 对不上检索到的段落，以下改为展示原文。",
            "issues": [str(n) for n in bad],
        }
    missing: list[str] = []
    for part in re.split(r"(?<=[。！？\n])", text):
        local_refs = [int(n) for n in _CITE.findall(part)]
        numbers = _NUM.findall(_CITE.sub("", part))
        if not numbers:
            continue
        if not local_refs:
            missing.extend(numbers)
            continue
        blob = "\n".join(bodies[n - 1] for n in local_refs)
        for num in numbers:
            if num not in blob:
                missing.append(num)
    if not refs and _NUM.search(_CITE.sub("", text)):
        # 整段都没有编号时，上面按句已经收集过；这里只是兜住没有句号的情况。
        pass
    if missing:
        uniq = list(dict.fromkeys(missing))
        note = "以下数字未出现在所引用的段落中，不能当作条款原文：" + "、".join(uniq) + "。"
        return {"ok": False, "action": "annotate", "answer": text.rstrip() + "\n" + note, "issues": uniq}
    return {"ok": True, "action": "keep", "answer": text, "issues": []}
