"""利益演示：只用 kb/benefit/*.json 里从官方说明书还原、并通过自检的现金价值表。

- 每个文件只对应说明书里的一组示例条件（年龄 / 性别 / 交费期），请求条件不一致就返回「尚未收录」，不外推。
- 内部收益率（IRR）：保费按每个保单年度初交，退保取第 n 年末现金价值，解 NPV=0（二分法）。
- 含金量：本工具口径 = 第 n 年末现金价值 ÷ 截至第 n 年累计已交保费（行业没有统一定义，页面写明口径）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "kb" / "benefit"
DISCLAIMER = ("利益演示数字摘自保险公司公开的产品说明书示例，内部收益率与含金量为本工具按说明书现金价值计算，"
              "仅供查询参考，不构成投保建议，以保险合同及保险公司出具的计划书为准。")
IRR_DEF = "内部收益率：保费按每个保单年度初交，在该年末按现金价值退保，使现金流净现值为 0 的年化利率。"
GOLD_DEF = "含金量（本工具口径）：该年末现金价值 ÷ 截至该年累计已交保费。"


def _valid(doc: dict) -> bool:
    c = doc.get("condition") or {}
    rows = doc.get("rows") or []
    if not rows or not c.get("premium") or not c.get("pay_years"):
        return False
    for r in rows:
        if r.get("cash_value") is None or r["cum_premium"] != c["premium"] * min(r["year"], c["pay_years"]):
            return False
        if r["age"] != c["age"] + r["year"]:
            return False
    return True


def load(directory: Path = DIR) -> dict:
    out = {}
    for p in sorted(Path(directory).glob("*.json")):
        try:
            doc = json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if _valid(doc):
            out[doc["product_id"]] = doc
    return out


def irr(premium: float, pay_years: int, year: int, cash_value: float) -> float | None:
    """年初交 min(year, pay_years) 期保费，第 year 年末取回 cash_value。"""
    k = min(year, pay_years)
    if cash_value <= 0 or k <= 0:
        return None

    def npv(r):
        return sum(-premium / (1 + r) ** t for t in range(k)) + cash_value / (1 + r) ** year

    lo, hi = -0.99, 1.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def table(doc: dict) -> list:
    c = doc["condition"]
    rows = []
    for r in doc["rows"]:
        rate = irr(c["premium"], c["pay_years"], r["year"], r["cash_value"])
        rows.append({**r, "irr": None if rate is None else round(rate * 100, 2),
                     "gold": round(r["cash_value"] / r["cum_premium"], 4) if r["cum_premium"] else None})
    return rows


def first_breakeven(rows: list):
    for r in rows:
        if r["cash_value"] >= r["cum_premium"]:
            return r["year"]
    return None


def condition_text(c: dict) -> str:
    return f"{c['age']} 周岁 · {c['gender']} · {c['pay_mode']} {c['pay_years']} 年 · 年交保费 {c['premium']:,} 元"


def _plain_digits(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text or "")


def publishable(doc: dict, manual_text: str) -> bool:
    """对外展示的前提：每一格现金价值都能在已入库说明书正文里对上，保费也能对上，且现金价值不随年度下降。

    对不上的不展示，也不补数字。
    """
    if not _valid(doc) or not manual_text:
        return False
    norm = _plain_digits(manual_text)
    cvs = []
    for r in doc["rows"]:
        cv = int(r["cash_value"])
        cvs.append(cv)
        if not re.search(rf"(?<!\d){cv}(?!\d)", norm):
            return False
    prem = int(doc["condition"]["premium"])
    if not re.search(rf"(?<!\d){prem}(?!\d)", norm):
        return False
    return all(b >= a for a, b in zip(cvs, cvs[1:]))


def demo(docs: dict, pid: str, age, gender, pay_years) -> dict:
    """返回 {"ok": True, ...} 或 {"ok": False, "status": "not_collected"|"condition_mismatch", "message": ...}"""
    doc = docs.get(pid)
    if not doc:
        return {"ok": False, "status": "not_collected",
                "message": "数据补充中。这款产品没有可展示的年度现金价值表：已入库的说明书利益演示列错位，"
                           "或其中的现金价值数字无法逐项对上正文。不展示利益数字，也不做推算。"
                           "需要保险公司官方现金价值表或计划书（按年龄、性别、交费期逐年列出现金价值）后再补充。"}
    c = doc["condition"]
    if (age, gender, pay_years) != (c["age"], c["gender"], c["pay_years"]):
        return {"ok": False, "status": "condition_mismatch", "available": condition_text(c),
                "message": f"数据补充中。这款产品只收录了说明书示例条件（{condition_text(c)}）的现金价值。"
                           f"你填的条件（{age} 周岁 · {gender} · {pay_years} 年交）没有现金价值表，不做推算。"
                           "需要保险公司官方现金价值表或该条件的计划书。"}
    rows = table(doc)
    return {"ok": True, "product_id": pid, "product_name": doc["product_name"], "insurer": doc["insurer"],
            "condition": c, "condition_text": condition_text(c), "rows": rows, "breakeven_year": first_breakeven(rows),
            "source": doc["source"], "scope": doc["scope"], "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER}


def summary(docs: dict, pid: str) -> dict | None:
    """产品对比用：示例条件下第 10 / 20 / 30 年的现金价值、IRR、含金量（只取表里真有的年度）。"""
    doc = docs.get(pid)
    if not doc:
        return None
    rows = {r["year"]: r for r in table(doc)}
    picks = [rows[y] for y in (5, 10, 20, 30) if y in rows]
    return {"condition": doc["condition"], "condition_text": condition_text(doc["condition"]), "points": picks,
            "breakeven_year": first_breakeven(list(rows.values())), "source": doc["source"]}
