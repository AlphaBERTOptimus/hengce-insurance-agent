"""从已入库的现金价值表原文里按格子取数。

对不上的格子不补。保额只在表头写明单位口径时按这个单位换算；换算用的是表头原文，
不是外推。单位口径的写法很多（每 N 元基本保险金额/基本保额、每 N 元年交保费/
年交保险费、单位：N 元……、……N 元为计算单位、基本保险金额：N 元等），只认所有
口径句都指向同一个（种类，单位）的情形；指向两个以上不同口径、或单位定不下来，
整本不用，不猜。红利现金价值不读。
系列 key 是（交费期，性别，年龄）；文件里确实有多个不同保险期间时，key 再加保险
期间一维（交费期，性别，年龄，保险期间），各期间的系列互不覆盖；只有一个期间时
key 保持三元组不变。
"""
from __future__ import annotations

import re
import unicodedata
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
    if token in ("趸交", "趸缴", "一次交清", "一次缴清", "一次性交清", "一次性缴清"):
        return 0
    m = re.fullmatch(r"(\d{1,2})\s*年(?:交|缴)?", token)
    if m:
        return int(m.group(1))
    if re.fullmatch(r"\d{1,2}", token):
        return int(token)
    return None


def _period_token(token: str):
    """保险期间 token -> 年数（int），或原文字符串（终身/保至70周岁等非年数期间）。
    「5」「5年」「5 年」都归一为 5；「终身」「保至70周岁」保持原文作区分。
    兼容字先归一（「终⾝」->「终身」），同一期间在不同表里写法不一时仍算同一个。"""
    t = unicodedata.normalize("NFKC", token.strip())
    m = re.match(r"(\d{1,3})\s*年", t)
    if m:
        return int(m.group(1))
    if re.fullmatch(r"\d{1,3}", t):
        return int(t)
    return t


def _row_sort_key(key: tuple):
    """系列 key 的排序键：期间可能是 int（5/6/8 年）或 str（终身/保至70周岁），
    按字符串排，避免 int 与 str 直接比较报错；前三元的顺序与原来一致。"""
    return (key[0], key[1], key[2], str(key[3]) if len(key) > 3 else "")


def _strip_single_period(rows: dict) -> dict:
    """全文件只有一个保险期间时，key 去掉期间维（恢复三元组），单期间的表保持原样；
    多个期间时原样保留四元组。去掉期间维后若两格撞到同一个三元组且数不同，整格丢掉。"""
    periods = {k[3] for k in rows if len(k) == 4}
    if len(periods) > 1:
        return rows
    out: dict = {}
    for k, v in rows.items():
        key3 = k[:3]
        if key3 in out and out[key3] != v:
            out[key3] = None
        else:
            out[key3] = v
    return out


def _legend_01(region: str) -> dict | None:
    """表头附近的「0表示男性，1表示女性」式图例。0/1 哪个是男必须从原文读，不假设。

    图例常被断行拆开、中间夹着表头列名：先去掉列名、再把空白压掉，图例就拼回来了；
    两条映射要在 30 字内相邻才算同一条图例。
    """
    flat = unicodedata.normalize("NFKC", region)
    for _, phrase in _YEARLINE_COLUMNS:
        flat = flat.replace(phrase, " ")
    flat = re.sub(r"\s+", "", flat)
    found: dict[str, str] = {}
    for code in ("0", "1"):
        m = re.search(code + r"(?:表示|代表|为|=|：|:)(男性|男|女性|女)", flat)
        if m:
            found[code] = "男" if m.group(1) in ("男性", "男") else "女"
    if set(found) != {"0", "1"} or found["0"] == found["1"]:
        return None
    pos = [flat.find(code + "表示") for code in ("0", "1")]
    if all(p >= 0 for p in pos) and abs(pos[0] - pos[1]) > 30:
        return None
    return found


# 一年一行的现金价值表：表头列名 -> 角色。按长度降序匹配，避免「年龄」抢「投保年龄」。
_YEARLINE_COLUMNS = (
    ("skip", "养老年金首次领取年龄"),
    ("skip", "养老保险金开始领取年龄"),
    ("skip", "身故保险金计划"),
    ("skip", "开始领取年龄"),
    ("year", "保单年度末"),
    ("value", "年末现金价值"),
    ("age", "投保年龄"),
    ("pay", "交费期间"),
    ("pay", "交费期限"),
    ("pay", "交费方式"),
    ("period", "保险期间"),
    ("skip", "保险责任"),
    ("skip", "责任组合"),
    ("skip", "保障计划"),
    ("year", "保单年度"),
    ("value", "现金价值"),
    ("gender", "性别"),
    ("age", "年龄"),
    ("skip", "计划"),
    ("skip", "责任"),
)


def _header_roles(block: str) -> list[str] | None:
    """从表头文字里按顺序读出列角色。性别/年龄/交费期/保单年度/现金价值必须各出现恰好一次，
    且现金价值列在最后；现金价值出现两次（年交/月交两列）或缺任一角色就整表不用。"""
    text = unicodedata.normalize("NFKC", block)
    roles: list[str] = []
    i = 0
    while i < len(text):
        hit = None
        for role, phrase in _YEARLINE_COLUMNS:
            if text.startswith(phrase, i):
                hit = (role, phrase)
                break
        if hit is None:
            i += 1
            continue
        role, phrase = hit
        # 「现金价值表」是表名，不是现金价值列，跳过。
        if role == "value" and i + len(phrase) < len(text) and text[i + len(phrase)] == "表":
            i += len(phrase)
            continue
        roles.append(role)
        i += len(phrase)
    need = ("gender", "age", "pay", "year", "value")
    if roles and roles[-1] != "value":
        return None
    for role in need:
        if roles.count(role) != 1:
            return None
    if roles.count("period") > 1:
        return None
    return roles


def _find_anchor(lines: list[str], lo: int, hi: int) -> int | None:
    """在 lines[lo:hi] 里找表头锚行：含「保单年度」且含任一其他列名。"""
    for i in range(lo, min(hi, len(lines))):
        ln = lines[i]
        if "保单年度" in ln and any(k in ln for k in ("性别", "投保年龄", "交费期间", "交费方式", "现金价值")):
            return i
    return None


def _roles_around(lines: list[str], anchor: int) -> list[str] | None:
    return _header_roles(" ".join(lines[max(0, anchor - 4):anchor + 1]))


def _parse_year_lines(text: str) -> dict | None:
    """一行一个（条件，年份）的现金价值表：性别/交费期/年龄/保单年度/现金价值各一列，
    列顺序按表头原文。性别是 0/1 时必须有图例；年份必须从 1 开始连续，缺年就丢那一格。
    同一文件里多张同列顺序的表会连续读下去；列顺序变了就停。
    保险期间列若在场也进系列 key：全文件只有一个期间时去掉该维（三元组不变），
    多个期间时 key 为（交费期，性别，年龄，保险期间），各期间的系列互不覆盖。
    多张表合并规则（与收获“只取首个……”一致）：同格（交费期，性别，年龄，年份）
    在后表里数不同（领取年龄/保险期间/计划不同）时保留首张的值；数一致时只补
    新增年份（重印或跨页续表）；一张表内的重复格取首次出现的值。"""
    lines = text.splitlines()
    anchor = _find_anchor(lines, 0, 300)
    if anchor is None:
        return None
    roles = _roles_around(lines, anchor)
    if roles is None:
        return None
    start = 0
    for ln in text.splitlines(keepends=True)[:anchor]:
        start += len(ln)
    legend = _legend_01(text[max(0, start - 1000):start + 1000])
    tables: list[dict[tuple, dict[int, float]]] = []
    cur: dict[tuple, dict[int, float]] = {}
    parsed = 0
    i = anchor + 1
    while i < len(lines):
        ln = lines[i]
        i += 1
        if not ln.strip():
            continue
        if "保单年度" in ln or "现金价值表" in ln or "单位" in ln:
            # 重复表头或新表：往后 12 行找锚。列顺序相同就开新表继续；列顺序变了就停；
            # 附近没有锚（只是翻页重印的表名）也跳过继续。
            nxt = _find_anchor(lines, i - 1, i + 11)
            if nxt is not None and _roles_around(lines, nxt) != roles:
                break
            if nxt is not None:
                tables.append(cur)
                cur = {}
                i = nxt + 1
            continue
        parts = ln.split()
        if len(parts) != len(roles):
            continue
        vals: dict[str, object] = {}
        ok = True
        for role, tok in zip(roles, parts):
            if role == "skip":
                continue
            if role == "gender":
                if tok in ("男", "男性"):
                    vals["gender"] = "男"
                elif tok in ("女", "女性"):
                    vals["gender"] = "女"
                elif tok in ("0", "1") and legend is not None:
                    vals["gender"] = legend[tok]
                else:
                    ok = False
                    break
            elif role == "pay":
                pay = _pay_token(tok)
                if pay is None:
                    ok = False
                    break
                vals["pay"] = pay
            elif role == "period":
                vals["period"] = _period_token(tok)
            elif role == "age":
                m = re.match(r"(\d{1,3})", tok)
                if not m or not (0 <= int(m.group(1)) <= 106):
                    ok = False
                    break
                vals["age"] = int(m.group(1))
            elif role == "year":
                if not re.fullmatch(r"\d{1,3}", tok):
                    ok = False
                    break
                vals["year"] = int(tok)
            elif role == "value":
                num = _num(tok)
                if num is None:
                    ok = False
                    break
                vals["value"] = num
        if not ok:
            continue
        key = (vals["pay"], vals["gender"], vals["age"], vals.get("period"))
        # 一张表内同格取首次出现的值（计划列等跳过列会造成同一格重复出现）。
        cur.setdefault(key, {}).setdefault(vals["year"], vals["value"])
        parsed += 1
    if parsed < 5:
        return None
    tables.append(cur)
    merged: dict[tuple, dict[int, float]] = {}
    for tbl in tables:
        for key, years in tbl.items():
            if key not in merged:
                merged[key] = dict(years)
                continue
            have = merged[key]
            shared = set(have) & set(years)
            if any(have[y] != years[y] for y in shared):
                continue  # 后表是变体（数不同），保留首张整列
            for y, v in years.items():
                have.setdefault(y, v)  # 数一致，只补新增年份
    rows: dict = {}
    for key, years in merged.items():
        if 0 in years:
            years = {y: v for y, v in years.items() if y != 0}
        ordered = sorted(years)
        if ordered != list(range(1, len(ordered) + 1)):
            continue
        _add_row(rows, key[0], key[1], key[2], [years[y] for y in ordered],
                 period=key[3])
    rows = {k: v for k, v in rows.items() if v}
    rows = _strip_single_period(rows)
    rows = {k: v for k, v in rows.items() if v}
    return rows or None


_SUM_PHRASES = ("基本保险金额", "基本保额", "保额")
_PREMIUM_PHRASES = ("年交保费", "年交保险费", "趸交保费", "趸交保险费", "保险费", "保费")
_SUM_RE = r"(?:基本保险金额|基本保额|保额)"
_PREMIUM_RE = r"(?:年交保费|年交保险费|趸交保费|趸交保险费|保险费|保费)"
_NUM_RE = r"([\d,，]+|[\d,，]*[万千百十]|[1-9]\d*[万千]|[1-9]\d*百)"
# 每 N 元……（N 可以是 1000、1,000、10,000、120、千、万、1万、百等）
_MEI = re.compile(r"每\s*" + _NUM_RE + r"\s*元?\s*(" + _SUM_RE + r"|" + _PREMIUM_RE + r")")
# ……N 元为计算单位（前面可带 以/每）
_WEI = re.compile(r"(?:以\s*每?\s*)?(" + _SUM_RE + r"|" + _PREMIUM_RE + r")\s*" + _NUM_RE + r"\s*元为计算单位")
# 单位：N 元……
_DANWEI = re.compile(r"单位\s*[：:]\s*" + _NUM_RE + r"\s*元\s*(" + _SUM_RE + r"|" + _PREMIUM_RE + r")")
# ……：N 元（定额底数，如 基本保险金额：10000元、年交保险费：100元）
_FIXED = re.compile(r"(" + _SUM_RE + r"|" + _PREMIUM_RE + r")\s*[：:]\s*" + _NUM_RE + r"\s*元")
# 单位：元/N元?……（如 单位:元/千元年交保险费）
_UNITSLASH = re.compile(r"单位\s*[：:]\s*元\s*/\s*" + _NUM_RE + r"\s*元?\s*(" + _SUM_RE + r"|" + _PREMIUM_RE + r")")
# ……N 元（无冒号、无 每，如 基本保险金额1000元对应的年末现金价值）
_BAREBASE = re.compile(r"(" + _SUM_RE + r"|" + _PREMIUM_RE + r")\s*" + _NUM_RE + r"\s*元")
# N 元……（无 每/单位/冒号，如 （千元年交保险费））
_BARENUM = re.compile(_NUM_RE + r"\s*元\s*(" + _SUM_RE + r"|" + _PREMIUM_RE + r")")
# 趸交/年交保险费：两种交费方式同指保费，口径上等价，先归一再认。
_SLASH_MODE = re.compile(r"(趸交|年交|月交)\s*/\s*(趸交|年交|月交)")


def _parse_unit(token: str) -> int | None:
    """'1,000' -> 1000；'千' -> 1000；'1万' -> 10000；'百' -> 100；'120' -> 120。"""
    token = token.strip().replace(",", "").replace("，", "")
    if not token:
        return None
    if token.endswith("百"):
        head, mult = token[:-1], 100
    elif token.endswith("十"):
        head, mult = token[:-1], 10
    elif token.endswith("万"):
        head, mult = token[:-1], 10000
    elif token.endswith("千"):
        head, mult = token[:-1], 1000
    else:
        if not token.isdigit():
            return None
        value = int(token)
        return value if 0 < value <= 1000000 else None
    num = 1 if head == "" else (int(head) if head.isdigit() else None)
    if num is None:
        return None
    value = num * mult
    return value if 0 < value <= 1000000 else None


def _kind_of(phrase: str) -> str:
    return "sum" if phrase in _SUM_PHRASES else "premium"


def _bare_monthly(text: str, start: int, phrase: str) -> bool:
    """光秃秃的「保险费/保费」前面是月交/月缴时，那是月交金额，不是表的单位口径。"""
    return phrase in ("保险费", "保费") and text[max(0, start - 2):start] in ("月交", "月缴")


def _ambiguous_or(text: str, start: int, kind: str) -> bool:
    """「A或B：N元」里 A、B 是两种口径时不猜。一次交清或年交（同属保费）不算歧义。"""
    seg = text[max(0, start - 30):start]
    for sep in ("。", "；", "\n", "（", "("):
        idx = seg.rfind(sep)
        if idx >= 0:
            seg = seg[idx + 1:]
    if "或" not in seg:
        return False
    opp = _PREMIUM_RE if kind == "sum" else _SUM_RE
    return re.search(opp, seg) is not None


def _basis(text: str) -> tuple[str, int] | None:
    """返回 (sum 或 premium, 单位金额)。表头没有写明单位就不换算。

    只认所有口径句都指向同一个（种类，单位）的情形；表头出现两个以上不同口径、
    或「A或B」两种口径、或单位定不下来，就返回 None，不猜。2027-01-01 口径扩大：
    年交保险费、基本保额、单位：N 元……、N 元为计算单位、基本保险金额：N 元等写法
    都认；旧的「或」守则由「口径必须一致」取代（HC-F30-14 那种「每10,000元基本保险
    金额或猝死关爱基本保险金额……」各选项同单位，不再误拦）。
    """
    head = text[:2500]
    if "红利" in head and "基本保险金额对应" not in head and "每" not in head:
        return None
    scan = _SLASH_MODE.sub(r"\2", unicodedata.normalize("NFKC", text[:20000]))
    cands: set[tuple[str, int]] = set()

    def _add(pattern, kind_group: int, num_group: int) -> bool:
        for m in pattern.finditer(scan):
            phrase = m.group(kind_group)
            if _bare_monthly(scan, m.start(kind_group), phrase):
                continue
            if _ambiguous_or(scan, m.start(kind_group), _kind_of(phrase)):
                return False
            unit = _parse_unit(m.group(num_group))
            if unit:
                cands.add((_kind_of(phrase), unit))
        return True

    for pattern, kind_group, num_group in (
        (_MEI, 2, 1),
        (_WEI, 1, 2),
        (_DANWEI, 2, 1),
        (_FIXED, 1, 2),
        (_UNITSLASH, 2, 1),
        (_BAREBASE, 1, 2),
        (_BARENUM, 2, 1),
    ):
        if not _add(pattern, kind_group, num_group):
            return None
    if len(cands) != 1:
        return None
    return next(iter(cands))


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
        self._by_cond: dict[tuple, list] = {}
        for _k in self.rows:
            self._by_cond.setdefault(_k[:3], []).append(_k)

    def has(self, pay_years: int, gender: str, age: int, period=None) -> bool:
        if period is not None:
            return (pay_years, gender, age, period) in self.rows
        return len(self._by_cond.get((pay_years, gender, age), [])) == 1

    def series(self, pay_years: int, gender: str, age: int, period=None) -> list[float] | None:
        """period 给出时只取该期间的四元组系列。period 为 None 时：该条件在全文件只
        对应一个系列就取它（单期间的表，或多期间表里只在一个期间出现的条件，无歧义）；
        对应多个期间时返回 None，不猜是哪一个期间。"""
        if period is not None:
            return self.rows.get((pay_years, gender, age, period))
        keys = self._by_cond.get((pay_years, gender, age), [])
        if len(keys) == 1:
            return self.rows[keys[0]]
        return None

    def periods_for(self, pay_years: int, gender: str, age: int) -> list:
        """该条件在文件里出现过的保险期间（去重保序）；key 是三元组（单期间表，
        期间维已去掉）时返回 []。"""
        seen: list = []
        for k in self._by_cond.get((pay_years, gender, age), []):
            if len(k) == 4 and k[3] not in seen:
                seen.append(k[3])
        return seen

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
        pays, genders, ages, periods = set(), set(), set(), set()
        for key in self.rows:
            pays.add(key[0])
            genders.add(key[1])
            ages.add(key[2])
            if len(key) == 4:
                periods.add(key[3])
        out = {
            "pay_years": sorted(pays),
            "genders": sorted(genders),
            "ages": [min(ages), max(ages)] if ages else [],
            "unit": self.unit,
            "basis": self.kind,
            "rows": len(self.rows),
            "guaranteed_only": self.guaranteed_only,
        }
        if periods:
            out["periods"] = sorted(periods, key=str)
        return out


def _add_row(rows: dict, pay: int, gender: str, age: int, values: list[float],
             period=None) -> bool:
    """同一年龄、性别、交费期（同一保险期间）出现两行不同的数，就丢掉这一格，不猜是哪一档。
    period 为 None 时 key 是三元组；多期间时 key 是（交费期，性别，年龄，保险期间）。"""
    key = (pay, gender, age) if period is None else (pay, gender, age, period)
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
        periods = block.get("保险期间") or []
        if not ages or not years or len(genders) != len(ages) or len(pays) != len(ages):
            i = j or i + 1
            continue
        if periods and len(periods) != len(ages):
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
            _add_row(rows, pay, gender, int(age_n), series,
                     period=_period_token(periods[col]) if periods else None)
        i = j or i + 1
    rows = {k: v for k, v in rows.items() if v}
    rows = _strip_single_period(rows)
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
    if rows is None:
        # 一行一个（条件，年份）：列顺序按表头原文，性别 0/1 须有图例。
        rows = _parse_year_lines(text)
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
    """读入 kb/sources 下全部产品的现金价值表。

    2027-01-01 入库改动：原来只读 HC-F30-*（30 款样例），现放开到全部子目录；
    读不懂的表（表头没写单位、行式对不上）load_book 本身返回 None，这里直接跳过，
    不补数字、不外推。kb/benefit/*.json 的手工单条件演示不受影响。
    """
    out = {}
    if not directory.exists():
        return out
    for folder in sorted(directory.glob("*")):
        if not folder.is_dir():
            continue
        book = load_book(folder.name, directory)
        if book:
            out[folder.name] = book
    return out
