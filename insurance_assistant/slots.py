"""Turn a Chinese question into screen_products arguments.

Used by the offline path and as a readable trace of structured filters.
The online agent fills the same arguments itself; both call catalog.screen_products.
"""

from __future__ import annotations

import re

from .catalog import CATEGORIES

_CN_DIGIT = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_CATEGORY_ALIASES = (
    ("重疾险", "重疾险"),
    ("重疾", "重疾险"),
    ("大病", "重疾险"),
    ("重病", "重疾险"),
    ("医疗险", "医疗险"),
    ("百万医疗", "医疗险"),
    ("医疗", "医疗险"),
    ("意外险", "意外险"),
    ("意外", "意外险"),
    ("年金险", "年金险"),
    ("教育金", "年金险"),
    ("养老年金", "年金险"),
    ("年金", "年金险"),
    ("终身寿", "寿险"),
    ("定期寿险", "寿险"),
    ("定寿", "寿险"),
    ("两全", "寿险"),
    ("寿险", "寿险"),
)


def normalize_numbers(text: str) -> str:
    def thousand(match: re.Match[str]) -> str:
        return str(_CN_DIGIT[match.group(1)] * 1000)

    def ten_thousand(match: re.Match[str]) -> str:
        return str(_CN_DIGIT[match.group(1)] * 10000)

    text = re.sub(r"([一二两三四五六七八九])千", thousand, text)
    text = re.sub(r"([一二两三四五六七八九])万", ten_thousand, text)
    text = re.sub(r"(\d+)\s*千", lambda match: str(int(match.group(1)) * 1000), text)
    return text


def detect_categories(text: str) -> list[str]:
    found: list[str] = []
    for alias, category in _CATEGORY_ALIASES:
        if alias in text and category not in found:
            found.append(category)
    return [item for item in CATEGORIES if item in found]


def extract_screen_args(query: str) -> dict:
    text = normalize_numbers(query)
    args: dict = {"sort_by": "annual_premium", "sort_order": "asc", "limit": 8}
    categories = detect_categories(text)
    if categories:
        args["categories"] = categories

    premium_range = re.search(
        r"(?:年缴保费|年交保费|年保费|保费|预算)[^。；]{0,8}?(\d+(?:\.\d+)?)\s*(万|元)?\s*(?:到|至|-|~|—)\s*(\d+(?:\.\d+)?)\s*(万|元)?",
        text,
    )
    if premium_range:
        args["min_annual_premium"] = _money(premium_range.group(1), premium_range.group(2))
        args["max_annual_premium"] = _money(premium_range.group(3), premium_range.group(4))
    else:
        upper = re.search(
            r"(?:年缴保费|年交保费|年保费|保费|预算)\s*(?:低于|不超过|不高于|小于|少于)\s*(\d+(?:\.\d+)?)\s*(万|元)?",
            text,
        )
        if not upper:
            upper = re.search(
                r"(?:年缴保费|年交保费|年保费|保费|预算)?\s*(\d+(?:\.\d+)?)\s*(万|元)?\s*(?:以内|以下)",
                text,
            )
            if upper and not re.search(r"保费|预算|年缴|年交|年保", text):
                upper = None
        if upper:
            args["max_annual_premium"] = _money(upper.group(1), upper.group(2))
        lower = re.search(
            r"(?:年缴保费|年交保费|年保费|保费)\s*(?:高于|超过|大于|不少于|不低于)\s*(\d+(?:\.\d+)?)\s*(万|元)?",
            text,
        )
        if lower:
            args["min_annual_premium"] = _money(lower.group(1), lower.group(2))

    coverage = re.search(
        r"保额\s*(?:不低于|不少于|至少|大于|超过|≥|>=)?\s*(\d+(?:\.\d+)?)\s*万",
        text,
    )
    if coverage:
        amount = float(coverage.group(1))
        window = text[max(0, coverage.start() - 6) : coverage.end() + 4]
        if re.search(r"不超过|不高于|低于|以内|以下", window):
            args["max_coverage_wan"] = amount
        else:
            args["min_coverage_wan"] = amount

    age = re.search(r"(\d+)\s*岁", text)
    if age:
        args["age"] = int(age.group(1))

    waiting = re.search(r"等待期\s*(短于|少于|小于|不超过|不高于|以内)\s*(\d+)\s*天", text)
    if waiting:
        days = int(waiting.group(2))
        if waiting.group(1) in {"短于", "少于", "小于"}:
            days -= 1
        args["max_waiting_days"] = days

    if re.search(r"不含豁免|没有豁免|无豁免", text):
        args["waiver"] = False
    elif re.search(r"含豁免|带豁免|有豁免|投保人豁免", text):
        args["waiver"] = True

    if "终身" in text and "非终身" not in text:
        args["coverage_period"] = "终身"
    elif re.search(r"一年期|1年期|保障期限是一年|保一年", text):
        args["coverage_period"] = "1年"

    if "定期寿险" in text or "定寿" in text:
        args["exclude_coverage_periods"] = ["终身"]
        args["categories"] = ["寿险"]

    count = re.search(r"([一二两三四五]|\d+)\s*款", text)
    if count:
        token = count.group(1)
        args["limit"] = _CN_DIGIT.get(token, int(token) if token.isdigit() else 8)

    _apply_sort(text, args)
    return {key: value for key, value in args.items() if value is not None}


def _apply_sort(text: str, args: dict) -> None:
    """用户点了字段就按该字段排；没点名时保持默认的年缴保费从低到高。"""
    patterns = (
        (r"保额(?:最高|从高到低|降序)", "coverage_amount", "desc"),
        (r"保额(?:最低|从低到高|升序)", "coverage_amount", "asc"),
        (r"保费(?:最低|从低到高|最便宜|升序)", "annual_premium", "asc"),
        (r"保费(?:最高|从高到低|最贵|降序)", "annual_premium", "desc"),
        (r"等待期(?:最短|从短到长)", "waiting_days", "asc"),
        (r"等待期(?:最长|从长到短)", "waiting_days", "desc"),
    )
    hits = []
    for pattern, field, order in patterns:
        match = re.search(pattern, text)
        if match:
            hits.append((match.start(), field, order))
    if hits:
        hits.sort()
        _start, field, order = hits[0]
        args["sort_by"] = field
        args["sort_order"] = order
        return
    if re.search(r"从高到低|最高|最贵", text):
        args["sort_order"] = "desc"
    elif re.search(r"从低到高|最低|最便宜", text):
        args["sort_order"] = "asc"


def has_screen_constraint(query: str) -> bool:
    text = normalize_numbers(query)
    return bool(
        re.search(
            r"低于|不超过|不高于|以内|以下|高于|超过|大于|不少于|不低于|至少|及以上|短于|少于|最便宜|最低|最高|从低到高|从高到低|排序|排名|含豁免|不含豁免|带豁免|有豁免|投保人豁免|预算|\d+\s*岁|保额\s*(?:不低于|不少于|至少|大于|超过)?\s*\d|\d+\s*万?\s*(?:到|至|-|~)\s*\d+",
            text,
        )
    )


def _money(number: str, unit: str | None) -> float:
    value = float(number)
    if unit == "万":
        value *= 10000
    return value
