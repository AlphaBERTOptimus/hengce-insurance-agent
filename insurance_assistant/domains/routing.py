"""Decide which domains a question touches. Intent scoring stays in each domain."""

from __future__ import annotations

import re

from ..catalog import mentioned_products
from . import fund as fund_domain
from . import wealth as wealth_domain

_INSURANCE_EXCLUSIVE = (
    "重疾",
    "医疗",
    "寿险",
    "意外",
    "年金",
    "保额",
    "保费",
    "保单",
    "犹豫期",
    "健康告知",
    "核保",
    "理赔",
    "承保",
    "退保",
    "可回溯",
    "等待期",
    "豁免",
    "投保",
    "保险",
    "现金价值",
    "如实告知",
    "险种",
    "双录",
)


def detect_domains(query: str, history: list[str] | None = None) -> set[str]:
    text = query
    if history and re.search(r"这个|这款|刚才|上面|前面", query):
        text = query + "\n" + "\n".join(history)
    found: set[str] = set()
    if mentioned_products(text):
        found.add("insurance")
    elif any(word in text for word in _INSURANCE_EXCLUSIVE if word != "双录"):
        found.add("insurance")
    elif "双录" in text and "理财" not in text:
        found.add("insurance")
    if fund_domain.exclusive(text):
        found.add("fund")
    if wealth_domain.exclusive(text):
        found.add("wealth")
    if "基金" in text and "理财" not in text:
        found.discard("wealth")
    if "理财" in text and "基金" not in text:
        found.discard("fund")
    return found


def non_insurance_routes(query: str, detected: set[str]) -> list[tuple[str, str]]:
    routes: list[tuple[str, str]] = []
    if "fund" in detected:
        for intent in fund_domain.intents_for(query):
            routes.append(("fund", intent))
    if "wealth" in detected:
        for intent in wealth_domain.intents_for(query):
            routes.append(("wealth", intent))
    return routes
