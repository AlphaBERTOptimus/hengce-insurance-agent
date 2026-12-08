"""利益演示：只用 kb/benefit/*.json 里从官方说明书还原、并通过自检的现金价值表。

- 每个文件只对应说明书里的一组示例条件（年龄 / 性别 / 交费期），请求条件不一致就返回「尚未收录」，不外推。
- 内部收益率（IRR）：保费按每个保单年度初交，退保取第 n 年末现金价值，解 NPV=0（二分法）。
- 含金量：本工具口径 = 第 n 年末现金价值 ÷ 截至第 n 年累计已交保费（行业没有统一定义，页面写明口径）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from hengce_core import cash_table as cashmod

DIR = Path(__file__).resolve().parent.parent / "kb" / "benefit"
CASH = cashmod.load_all()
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


def _miss(status: str, message: str) -> dict:
    return {"ok": False, "status": status, "message": message}


def _manual_hit(doc: dict, age, gender, pay_years, sum_assured) -> bool:
    c = doc["condition"]
    if (age, gender, pay_years) != (c["age"], c["gender"], c["pay_years"]):
        return False
    return sum_assured in (None, "", c.get("sum_assured"))


def _scale(unit: int, amount) -> tuple[int, str] | None:
    """金额没填就按表头单位原格展示。填了就必须是单位的整数倍，否则不对格。"""
    if amount in (None, ""):
        return 1, ""
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return None
    if amount <= 0 or amount % unit != 0:
        return None
    return amount // unit, ""


def _table_demo(book: cashmod.CashBook, pid: str, age, gender, pay_years, sum_assured, premium) -> dict:
    series = book.series(pay_years, gender, age)
    if not series:
        span = book.conditions()
        return _miss("condition_mismatch",
                     f"数据补充中。现金价值表里没有这一格（{age} 周岁 · {gender} · "
                     f"{'趸交' if pay_years == 0 else str(pay_years) + ' 年交'}）。"
                     f"表内年龄 {span['ages'][0]}–{span['ages'][1]} 周岁，交费期 {span['pay_years']}。"
                     "不外推，也不插值。")
    if book.kind == "sum":
        scaled = _scale(book.unit, sum_assured)
        amount = book.unit if sum_assured in (None, "") else int(sum_assured)
        basis = f"每{book.unit}元基本保险金额"
    else:
        scaled = _scale(book.unit, premium)
        amount = book.unit if premium in (None, "") else int(premium)
        basis = f"每{book.unit}元年交保费"
    if not scaled:
        return _miss("condition_mismatch",
                     f"数据补充中。表头写的是{basis}。填写的金额不是这个单位的整数倍，不按比例另算。")
    factor, _ = scaled
    rows = []
    for i, cell in enumerate(series, 1):
        if not book.cell_in_source(cell):
            return _miss("not_collected", "数据补充中。这一格的数字在现金价值表原文里对不上，不展示。")
        shown = cell * factor
        row = {"year": i, "age": age + i, "cash_value": shown, "source_cell": cell,
               "premium": None, "cum_premium": None, "irr": None, "gold": None}
        if book.kind == "premium":
            paid = amount if pay_years == 0 else amount * min(i, pay_years)
            row["cum_premium"] = paid
            row["premium"] = amount if pay_years == 0 or i <= pay_years else 0
            rate = irr(amount, 1 if pay_years == 0 else pay_years, i, shown)
            row["irr"] = None if rate is None else round(rate * 100, 2)
            row["gold"] = round(shown / paid, 4) if paid else None
        rows.append(row)
    label = f"{age} 周岁 · {gender} · {'趸交' if pay_years == 0 else str(pay_years) + ' 年交'} · {basis}"
    if factor != 1:
        label += f" · 按表头换算为 {amount} 元"
    note = "保证部分，不含红利。" if book.guaranteed_only else "现金价值表原格。"
    return {"ok": True, "product_id": pid, "mode": "table", "condition_text": label,
            "rows": rows, "breakeven_year": first_breakeven([r for r in rows if r["cum_premium"]]),
            "source": {"doc": "现金价值表", "url": "", "pages": [], "timing": note + "每个数字都能在原表里找到。"},
            "scope": basis, "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER,
            "guaranteed_only": book.guaranteed_only}


def _formula_demo(book: cashmod.CashBook, pid: str, premium, elapsed_days, cover_days) -> dict:
    formula = book.formula
    for token in ("现金价值", "保险费", "32%", "已经过日数", "所保障的日数"):
        if token not in book.text:
            return _miss("not_collected", "数据补充中。公式里的参数在原文里对不上，不计算。")
    if premium in (None, "") or elapsed_days in (None, "") or cover_days in (None, ""):
        return _miss("condition_mismatch",
                     "数据补充中。这款只有合同公式，没有年度现金价值表。要计算需同时给出保险费、已经过日数和保障日数。"
                     f"公式原文：{formula}")
    try:
        premium_n = float(premium)
        elapsed_n = int(elapsed_days)
        cover_n = int(cover_days)
    except (TypeError, ValueError):
        return _miss("condition_mismatch", "数据补充中。保险费、已经过日数、保障日数都要是原文公式里的数，不能空。")
    if premium_n <= 0 or cover_n <= 0 or elapsed_n < 0 or elapsed_n > cover_n:
        return _miss("condition_mismatch", "数据补充中。已经过日数不能大于保障日数，保险费要大于 0。不另设假设。")
    value = premium_n * (1 - 0.32) * (1 - elapsed_n / cover_n)
    return {"ok": True, "product_id": pid, "mode": "formula", "formula": formula,
            "condition_text": f"保险费 {premium_n:g} 元 · 已经过 {elapsed_n} 日 · 保障 {cover_n} 日",
            "rows": [{"year": None, "age": None, "cash_value": round(value, 2), "source_cell": None,
                      "premium": premium_n, "cum_premium": None, "irr": None, "gold": None}],
            "breakeven_year": None,
            "source": {"doc": "现金价值表", "url": "", "pages": [], "timing": "按合同公式计算。"},
            "scope": "按合同公式计算", "calc_note": "按合同公式计算",
            "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER}


def demo(docs: dict, pid: str, age, gender, pay_years, sum_assured=None, premium=None,
         elapsed_days=None, cover_days=None) -> dict:
    """返回 {"ok": True, ...} 或 {"ok": False, "status": "not_collected"|"condition_mismatch", "message": ...}"""
    doc = docs.get(pid)
    if doc and _manual_hit(doc, age, gender, pay_years, sum_assured):
        c = doc["condition"]
        rows = table(doc)
        return {"ok": True, "product_id": pid, "product_name": doc["product_name"], "insurer": doc["insurer"],
                "mode": "manual", "condition": c, "condition_text": condition_text(c), "rows": rows,
                "breakeven_year": first_breakeven(rows), "source": doc["source"], "scope": doc["scope"],
                "irr_def": IRR_DEF, "gold_def": GOLD_DEF, "disclaimer": DISCLAIMER}
    book = CASH.get(pid)
    if book and book.kind == "formula":
        res = _formula_demo(book, pid, premium, elapsed_days, cover_days)
        if doc:
            res.setdefault("product_name", doc.get("product_name", ""))
        return res
    if book and book.rows:
        return _table_demo(book, pid, age, gender, pay_years, sum_assured, premium)
    if doc:
        c = doc["condition"]
        return _miss("condition_mismatch",
                     f"数据补充中。这款产品只收录了说明书示例条件（{condition_text(c)}）的现金价值。"
                     f"你填的条件（{age} 周岁 · {gender} · {pay_years} 年交）没有现金价值表，不做推算。"
                     "需要保险公司官方现金价值表或该条件的计划书。")
    text_path = cashmod.SOURCES / pid / "cash_value.txt"
    if text_path.exists() and "分红" in text_path.read_text(encoding="utf-8", errors="replace")[:1200]:
        return _miss("not_collected",
                     "数据补充中。这款是分红型，红利演示不展示。保证现金价值表里同一年龄和交费期对应多档保险期间，"
                     "对不上唯一一格，所以保证部分也不展示。")
    return _miss("not_collected",
                 "数据补充中。这款产品没有可展示的年度现金价值表：已入库的说明书利益演示列错位，"
                 "或其中的现金价值数字无法逐项对上正文，或表内同一条件有多列对不上唯一一格。不展示利益数字，也不做推算。")


def summary(docs: dict, pid: str) -> dict | None:
    """产品对比用：只取已经对上的一档条件，第 5 / 10 / 20 / 30 年（表里没有的年度不补）。"""
    doc = docs.get(pid)
    if doc:
        rows = {r["year"]: r for r in table(doc)}
        picks = [rows[y] for y in (5, 10, 20, 30) if y in rows]
        return {"condition": doc["condition"], "condition_text": condition_text(doc["condition"]), "points": picks,
                "breakeven_year": first_breakeven(list(rows.values())), "source": doc["source"]}
    book = CASH.get(pid)
    if not book or not book.rows:
        return None
    pay, gender, age = sorted(book.rows)[0]
    shown = _table_demo(book, pid, age, gender, pay, None, None)
    if not shown.get("ok"):
        return None
    by_year = {r["year"]: r for r in shown["rows"]}
    picks = [by_year[y] for y in (5, 10, 20, 30) if y in by_year]
    return {"condition": {"age": age, "gender": gender, "pay_years": pay},
            "condition_text": shown["condition_text"], "points": picks,
            "breakeven_year": shown["breakeven_year"], "source": shown["source"]}
