"""从免费版 30 款目录里为已算出的缺口配参考卡片。不改缺口数字，也不写入输入哈希。"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

NOTICE = "产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。"
MISSING = "未录入"
_KB = Path(__file__).resolve().parents[2] / "kb"
_CATALOG = _KB / "catalog_free30.csv"
_TERMS = _KB / "catalog_terms.json"


@lru_cache(maxsize=1)
def _terms() -> dict[str, Any]:
    data = json.loads(_TERMS.read_text(encoding="utf-8"))
    return data


@lru_cache(maxsize=1)
def _rows() -> tuple[dict[str, str], ...]:
    with _CATALOG.open(encoding="utf-8-sig", newline="") as handle:
        return tuple(dict(row) for row in csv.DictReader(handle))


def _fact(product_id: str) -> dict[str, Any]:
    pack = _terms()
    item = dict((pack.get("products") or {}).get(product_id) or {})
    item["checked"] = pack.get("checked") or ""
    return item


def _source_url(row: dict[str, str], fact: dict[str, Any]) -> str:
    kind = fact.get("source") or "clause"
    return (row.get("manual_url") if kind == "manual" else row.get("clause_url")) or row.get("clause_url") or ""


def _pool(category: str) -> list[dict[str, str]]:
    return [row for row in _rows() if row.get("category") == category]


def _age_ok(fact: dict[str, Any], age: int | None) -> bool:
    band = fact.get("issue_age") or {}
    if age is None or "min" not in band or "max" not in band:
        return True
    return int(band["min"]) <= int(age) <= int(band["max"])


def _rank(row: dict[str, str], age: int | None, gap: Decimal, prefer: str) -> tuple:
    fact = _fact(row.get("product_id") or "")
    band = fact.get("issue_age") or {}
    cap = fact.get("sum_cap") or {}
    cap_yuan = cap.get("yuan")
    if cap_yuan is not None and Decimal(str(cap_yuan)) >= gap:
        cap_tier = 0
    elif not cap:
        cap_tier = 1
    else:
        cap_tier = 2
    filled = sum(1 for key in ("issue_age", "cover_term", "waiting", "sum_cap") if fact.get(key))
    age_known = 0 if band else 1
    term_first = 0 if prefer and prefer in (row.get("product_name") or "") else 1
    min_age = int(band["min"]) if "min" in band else -1
    return (age_known, cap_tier, -filled, term_first, -min_age, row.get("product_id") or "")


def _has_gap(item: dict[str, Any]) -> bool:
    if item.get("status") == "not_applicable":
        return False
    exact = item.get("gap_exact_yuan")
    if not exact:
        return False
    return Decimal(str(exact)) > 0


def _shown(fact: dict[str, Any], key: str) -> str:
    block = fact.get(key) or {}
    return block.get("text") or MISSING


def _wan_text(gap: Decimal) -> str:
    wan = (gap / Decimal("10000")).quantize(Decimal("1"))
    return f"{int(wan)}万"


def _term_highlight(text: str) -> str:
    if "终身" in text:
        return "保障期终身"
    if "一年" in text:
        return "保障期一年"
    for token in text.replace("、", "，").split("，"):
        token = token.strip()
        if token.startswith("保至"):
            return f"{token}可选"
    if text and len(text) <= 16:
        return f"保障期{text}"
    return "保障期见条款" if text else ""


def _card(row: dict[str, str], member: dict[str, Any], kind_label: str) -> dict[str, str]:
    name = row.get("product_name") or ""
    category = row.get("category") or ""
    fact = _fact(row.get("product_id") or "")
    age = member.get("age")
    gap = Decimal(str(member.get("gap_exact_yuan") or "0"))
    bits = []
    if age is not None and fact.get("issue_age"):
        bits.append(f"{age}岁可投")
    highlight = _term_highlight((fact.get("cover_term") or {}).get("text") or "")
    if highlight:
        bits.append(highlight)
    waiting = (fact.get("waiting") or {}).get("text") or ""
    if waiting:
        bits.append(f"等待期{waiting.split('，')[0]}")
    cap = fact.get("sum_cap") or {}
    if cap.get("text"):
        bits.append(f"最高保额{cap['text']}")
        if cap.get("yuan") is not None and Decimal(str(cap["yuan"])) >= gap:
            bits.append(f"可覆盖{_wan_text(gap)}缺口")
        elif cap.get("yuan") is not None:
            bits.append(f"公开上限低于{_wan_text(gap)}缺口")
    why = "，".join(bits) + "。" if bits else f"目录险种为{category}。"
    if not cap.get("text"):
        why += f"请核对条款能否覆盖{_wan_text(gap)}缺口。"
    checked = fact.get("checked") or ""
    source = "产品说明书" if fact.get("source") == "manual" else "保险条款"
    return {
        "product_id": row.get("product_id") or "",
        "product_name": name,
        "insurer": row.get("insurer") or "",
        "category": category,
        "issue_age": _shown(fact, "issue_age"),
        "cover_term": _shown(fact, "cover_term"),
        "waiting": _shown(fact, "waiting"),
        "sum_cap": _shown(fact, "sum_cap"),
        "why": why,
        "source_url": _source_url(row, fact),
        "checked": checked,
        "source_label": f"{source}，{checked}核对" if checked else source,
    }


def _pick(category: str, member: dict[str, Any], prefer: str) -> list[dict[str, str]]:
    gap = Decimal(str(member.get("gap_exact_yuan") or "0"))
    age = member.get("age")
    eligible = []
    for row in _pool(category):
        fact = _fact(row.get("product_id") or "")
        if not _age_ok(fact, age if isinstance(age, int) else None):
            continue
        eligible.append(row)
    eligible.sort(key=lambda row: _rank(row, age if isinstance(age, int) else None, gap, prefer))
    chosen = []
    seen = set()
    for row in eligible:
        pid = row.get("product_id")
        if pid in seen:
            continue
        seen.add(pid)
        chosen.append(row)
        if len(chosen) == 2:
            break
    return chosen


def match_refs(result: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    for kind, category, kind_label, prefer in (
        ("death", "寿险", "寿险", "定期寿"),
        ("critical", "重疾", "重疾", ""),
    ):
        for member in result.get(kind, {}).get("members") or []:
            if not _has_gap(member):
                continue
            products = [_card(row, member, kind_label) for row in _pick(category, member, prefer)]
            found.append({
                "member_id": member.get("member_id"),
                "label": member.get("label"),
                "age": member.get("age"),
                "kind": kind,
                "kind_label": kind_label,
                "gap_exact_yuan": member.get("gap_exact_yuan"),
                "products": products,
                "notice": NOTICE,
            })
    return found


def choices(kind: str) -> list[dict[str, str]]:
    category = "寿险" if kind == "death" else "重疾"
    return [
        {
            "product_id": row.get("product_id") or "",
            "product_name": row.get("product_name") or "",
            "insurer": row.get("insurer") or "",
            "category": row.get("category") or "",
        }
        for row in _pool(category)
    ]


def card_for_pick(kind: str, mode: str, fields: dict[str, str], member: dict[str, Any] | None = None) -> dict[str, str] | None:
    member = member or {"label": "该成员"}
    kind_label = "寿险" if kind == "death" else "重疾"
    if mode == "catalog":
        wanted = fields.get("product_id") or ""
        category = "寿险" if kind == "death" else "重疾"
        row = next((item for item in _rows() if item.get("product_id") == wanted and item.get("category") == category), None)
        if not row:
            return None
        card = _card(row, member, kind_label)
        card["source"] = "org"
        card["why"] = "机构从产品库改选。" + card["why"]
        return card
    if mode != "manual":
        return None
    name = (fields.get("product_name") or "").strip()
    insurer = (fields.get("insurer") or "").strip()
    category = (fields.get("category") or "").strip()
    note = (fields.get("note") or "").strip()
    if not name or not insurer or not category or not note:
        return None
    if max(len(name), len(insurer), len(category), len(note)) > 80:
        return None
    if any(ord(ch) < 32 for ch in name + insurer + category + note):
        return None
    return {
        "product_name": name,
        "insurer": insurer,
        "category": category,
        "issue_age": MISSING,
        "cover_term": MISSING,
        "sum_cap": MISSING,
        "why": note,
        "check": "这是机构自行填写的参考，不是目录自动匹配。请核对条款、投保年龄和保额。",
        "source": "org",
    }


def _blank(value: str) -> str:
    text = " ".join(str(value or "").split())
    return text or MISSING


def _org_library_card(row: dict[str, Any]) -> dict[str, str]:
    note = " ".join(str(row.get("note") or "").split())
    return {
        "product_name": _blank(str(row.get("product_name") or "")),
        "insurer": _blank(str(row.get("insurer") or "")),
        "category": _blank(str(row.get("category") or "")),
        "issue_age": MISSING,
        "cover_term": MISSING,
        "waiting": MISSING,
        "sum_cap": _blank(str(row.get("sum_range") or "")),
        "why": note or "这是机构产品库里的参考。",
        "source": "library",
        "source_label": "机构产品库",
        "source_url": "",
        "checked": "",
    }


def prefer_org_library(refs: list[dict[str, Any]], org_rows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """机构产品库里同一险种有条目时，用这些卡片替换目录自动匹配。没填的字段保持未录入。"""
    if not org_rows:
        return refs
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in org_rows:
        grouped.setdefault(str(row.get("category") or ""), []).append(row)
    changed = []
    for block in refs:
        category = "寿险" if block.get("kind") == "death" else "重疾"
        owned = grouped.get(category) or []
        if not owned:
            changed.append(block)
            continue
        nxt = dict(block)
        nxt["products"] = [_org_library_card(item) for item in owned[:2]]
        nxt["notice"] = NOTICE
        changed.append(nxt)
    return changed


def apply_picks(refs: list[dict[str, Any]], picks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not picks:
        return refs
    chosen = {(item.get("member_id"), item.get("kind")): item.get("card") for item in picks if item.get("card")}
    out = []
    for block in refs:
        card = chosen.get((block.get("member_id"), block.get("kind")))
        if not card:
            out.append(block)
            continue
        replaced = dict(block)
        replaced["products"] = [card]
        replaced["picked"] = True
        out.append(replaced)
    return out


def attach_products(result: dict[str, Any], picks: list[dict[str, Any]] | None = None, pro: bool = False,
                    org_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    result["product_refs"] = apply_picks(prefer_org_library(match_refs(result), org_rows), picks)
    result["can_swap_products"] = bool(pro)
    if pro:
        result["catalog_choices"] = {"death": choices("death"), "critical": choices("critical")}
    elif result["product_refs"]:
        result["swap_hint"] = "替换为本机构推荐产品需专业版。"
    return result
