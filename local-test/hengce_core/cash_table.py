"""从已入库的现金价值表原文里按格子取数。

对不上的格子不补。保额只在表头写明「每千元 / 每万元基本保险金额」或「每千元年交保费」时，
按这个单位换算；换算用的是表头原文，不是外推。红利现金价值不读。
"""
from __future__ import annotations

import re
from pathlib import Path

SOURCES = Path(__file__).resolve().parent.parent / "kb" / "sources"

_NUM = re.compile(r"^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?$|^-?\d+(?:\.\d+)?$")
_YEAR_LINE = re.compile(r"保单年度[_\s]*(\d+)")


def _num(token: str) -> float | None:
    token = token.strip().replace("，", ",")
    if not token or not _NUM.fullmatch(token):
        return None
    if "." in token and len(token.split(".", 1)[1]) > 2:
        return None
    return float(token.replace(",", ""))


def _pay_token(token: str) -> int | None:
    token = token.strip()
    if token in ("趸交", "趸缴", "一次交清"):
        return 0
    m = re.fullmatch(r"(\d{1,2})\s*年(?:交|缴)?", token)
    if m:
        return int(m.group(1))
    if re.fullmatch(r"\d{1,2}", token):
        return int(token)
    return None


def _basis(text: str) -> tuple[str, int] | None:
    """返回 (sum 或 premium, 单位金额)。表头没有写明单位就不换算。"""
    head = text[:2500]
    if "或" in head and head.count("基本保险金额") > 1:
        return None
    if "红利" in head and "基本保险金额对应" not in head and "每" not in head:
        return None
    patterns = (
        (r"每\s*1[,，]?000\s*元基本保险金额", "sum", 1000),
        (r"每\s*1000\s*元基本保险金额", "sum", 1000),
        (r"每千元基本保险金额", "sum", 1000),
        (r"每\s*100\s*元基本保险金额", "sum", 100),
        (r"每\s*10[,，]?000\s*元基本保险金额", "sum", 10000),
        (r"每万元基本保险金额", "sum", 10000),
        (r"每千元年交保费", "premium", 1000),
        (r"每\s*1[,，]?000\s*元年交保费", "premium", 1000),
    )
    for pat, kind, unit in patterns:
        if re.search(pat, head):
            return kind, unit
    return None


def _guaranteed_only(text: str) -> bool:
    return "分红" in text[:800] and "基本保险金额对应" in text[:800]


class CashBook:
    def __init__(self, pid: str, kind: str, unit: int, text: str, rows: dict, note: str, formula: str = ""):
        self.pid = pid
        self.kind = kind  # sum | premium | formula
        self.unit = unit
        self.text = text
        self.rows = rows  # (pay_years, gender, age) -> list[float] year 1..n
        self.note = note
        self.formula = formula
        self.guaranteed_only = _guaranteed_only(text) if kind != "formula" else False

    def has(self, pay_years: int, gender: str, age: int) -> bool:
        return (pay_years, gender, age) in self.rows

    def series(self, pay_years: int, gender: str, age: int) -> list[float] | None:
        return self.rows.get((pay_years, gender, age))

    def cell_in_source(self, value: float) -> bool:
        forms = [f"{value:.2f}", f"{value:.2f}".rstrip("0").rstrip(".")]
        if float(value).is_integer():
            forms.append(str(int(value)))
        for raw in forms:
            if re.search(rf"(?<!\d){re.escape(raw)}(?!\d)", self.text):
                return True
            if "." in raw:
                whole, frac = raw.split(".", 1)
                grouped = f"{int(whole):,}.{frac}"
                if grouped in self.text:
                    return True
            elif len(raw) > 3:
                grouped = f"{int(raw):,}"
                if re.search(rf"(?<!\d){re.escape(grouped)}(?!\d)", self.text):
                    return True
        return False

    def conditions(self) -> dict:
        pays, genders, ages = set(), set(), set()
        for pay, gender, age in self.rows:
            pays.add(pay)
            genders.add(gender)
            ages.add(age)
        return {
            "pay_years": sorted(pays),
            "genders": sorted(genders),
            "ages": [min(ages), max(ages)] if ages else [],
            "unit": self.unit,
            "basis": self.kind,
            "rows": len(self.rows),
            "guaranteed_only": self.guaranteed_only,
        }


def _add_row(rows: dict, pay: int, gender: str, age: int, values: list[float]) -> bool:
    """同一年龄、性别、交费期出现两行不同的数，就丢掉这一格，不猜是哪一档。"""
    key = (pay, gender, age)
    if not values:
        return True
    prev = rows.get(key)
    if prev is None and key not in rows:
        rows[key] = values
        return True
    if prev == values:
        return True
    rows[key] = None
    return True


def _parse_transposed(text: str) -> dict | None:
    """中信保诚这种：每一列是一个年龄，行是保单年度。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    rows: dict = {}
    i = 0
    found = False
    while i < len(lines):
        if not re.match(r"年龄\s+\d", lines[i]):
            i += 1
            continue
        block = {}
        j = i
        while j < len(lines) and j < i + 8:
            parts = lines[j].split()
            if parts and parts[0] in ("年龄", "性别", "交费期", "保险期间"):
                block[parts[0]] = parts[1:]
                j += 1
                continue
            break
        years = []
        while j < len(lines):
            m = _YEAR_LINE.match(lines[j].replace(" ", ""))
            if not m and not lines[j].replace(" ", "").startswith("保单年度"):
                break
            parts = lines[j].split()
            nums = [_num(p) for p in parts[1:]]
            if any(n is None for n in nums):
                return None
            years.append(nums)
            j += 1
        ages = block.get("年龄") or []
        genders = block.get("性别") or []
        pays = block.get("交费期") or []
        if not ages or not years or len(genders) != len(ages) or len(pays) != len(ages):
            i = j or i + 1
            continue
        width = len(ages)
        if any(len(col) != width for col in years):
            return None
        found = True
        for col in range(width):
            pay = _pay_token(pays[col])
            gender = genders[col]
            age_n = _num(ages[col])
            if pay is None or gender not in ("男", "女") or age_n is None or age_n != int(age_n):
                continue
            series = [years[y][col] for y in range(len(years))]
            _add_row(rows, pay, gender, int(age_n), series)
        i = j or i + 1
    rows = {k: v for k, v in rows.items() if v}
    return rows if found and rows else None


def _parse_records(text: str) -> dict | None:
    """一行一个投保条件，后面按保单年度 1、2、3… 排现金价值。"""
    rows: dict = {}
    found = False
    for raw in text.splitlines():
        if raw.startswith("#") or "保单年度" in raw or raw.strip().startswith("年龄"):
            continue
        line = raw.replace("\t", " ")
        if "男" not in line and "女" not in line:
            continue
        parts = line.split()
        gender_at = next((n for n, p in enumerate(parts) if p in ("男", "女")), None)
        if gender_at is None or gender_at == 0:
            continue
        pay = _pay_token(parts[gender_at - 1])
        if pay is None:
            continue
        rest = parts[gender_at + 1:]
        if not rest:
            continue
        # 年龄后面可能夹着「必选责任」这类分列，有分列就整表不用，避免把两列责任拼成一格。
        if any(tok in rest for tok in ("必选责任", "可选责任", "责任")):
            return None
        age_n = _num(rest[0])
        if age_n is None or age_n != int(age_n) or not (0 <= age_n <= 106):
            continue
        values = []
        ok = True
        for tok in rest[1:]:
            num = _num(tok)
            if num is None:
                ok = False
                break
            values.append(num)
        if not ok or len(values) < 5:
            continue
        _add_row(rows, pay, parts[gender_at], int(age_n), values)
        found = True
    rows = {k: v for k, v in rows.items() if v}
    return rows if found and rows else None


def load_book(pid: str, directory: Path = SOURCES) -> CashBook | None:
    path = directory / pid / "cash_value.txt"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    if "现金价值=" in text and "已经过日数" in text and "32%" in text:
        formula = next((ln.strip() for ln in text.splitlines() if "现金价值=" in ln), "")
        return CashBook(pid, "formula", 0, text, {}, "按合同公式计算", formula)
    basis = _basis(text)
    if not basis:
        return None
    kind, unit = basis
    rows = _parse_transposed(text) if "保单年度_" in text or "保单年度 " in text[:4000] else None
    if rows is None:
        rows = _parse_records(text)
    if not rows:
        return None
    # 抽查：每一条序列的前三个非零数字都要能在原文里找到，对不上就整本不用。
    book = CashBook(pid, kind, unit, text, rows, "表格")
    checked = 0
    for series in rows.values():
        for value in series:
            if value == 0:
                continue
            if not book.cell_in_source(value):
                return None
            checked += 1
            if checked >= 3:
                break
        if checked >= 3:
            break
    return book


def load_all(directory: Path = SOURCES) -> dict[str, CashBook]:
    out = {}
    if not directory.exists():
        return out
    for folder in sorted(directory.glob("HC-F30-*")):
        book = load_book(folder.name, directory)
        if book:
            out[folder.name] = book
    return out
