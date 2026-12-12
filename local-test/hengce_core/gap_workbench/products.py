"""从免费版 30 款目录里为已算出的缺口配参考卡片。不改缺口数字，也不写入输入哈希。"""

from __future__ import annotations

import csv
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

NOTICE = "产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。"
MISSING = "未录入"
_CATALOG = Path(__file__).resolve().parents[2] / "kb" / "catalog_free30.csv"


@lru_cache(maxsize=1)
def _rows() -> tuple[dict[str, str], ...]:
    with _CATALOG.open(encoding="utf-8-sig", newline="") as handle:
        return tuple(dict(row) for row in csv.DictReader(handle))


def _pool(category: str, prefer: str = "") -> list[dict[str, str]]:
    rows = [row for row in _rows() if row.get("category") == category]
    rows.sort(key=lambda row: (0 if prefer and prefer in row.get("product_name", "") else 1, row.get("product_id", "")))
    return rows


def _has_gap(item: dict[str, Any]) -> bool:
    if item.get("status") == "not_applicable":
        return False
    exact = item.get("gap_exact_yuan")
    if not exact:
        return False
    return Decimal(str(exact)) > 0


def _card(row: dict[str, str], member: dict[str, Any], kind_label: str) -> dict[str, str]:
    name = row.get("product_name") or ""
    category = row.get("category") or ""
    if kind_label == "寿险" and "定期寿" in name:
        why = f"目录险种为寿险，产品名称含定期寿，与{member.get('label') or '该成员'}的身故缺口对应。"
    else:
        why = f"目录险种为{category}，与{member.get('label') or '该成员'}的{kind_label}缺口对应。"
    why += "投保年龄、保障期和保额上限未录入，未按年龄或保额筛除。"
    sales = (row.get("sales_status") or "").strip()
    check = "投保年龄：未录入。保障期：未录入。保额上限：未录入，请对照条款核对能否覆盖缺口。"
    if sales:
        check += f"目录记载的销售状态：{sales}。"
    return {
        "product_name": name,
        "insurer": row.get("insurer") or "",
        "category": category,
        "issue_age": MISSING,
        "cover_term": MISSING,
        "sum_cap": MISSING,
        "why": why,
        "check": check,
    }


def match_refs(result: dict[str, Any]) -> list[dict[str, Any]]:
    life = _pool("寿险", "定期寿")[:2]
    critical = _pool("重疾")[:2]
    found = []
    for kind, pool, kind_label in (("death", life, "寿险"), ("critical", critical, "重疾")):
        for member in result.get(kind, {}).get("members") or []:
            if not _has_gap(member):
                continue
            found.append({
                "member_id": member.get("member_id"),
                "label": member.get("label"),
                "age": member.get("age"),
                "kind": kind,
                "kind_label": kind_label,
                "gap_exact_yuan": member.get("gap_exact_yuan"),
                "products": [_card(row, member, kind_label) for row in pool],
                "notice": NOTICE,
            })
    return found


def choices(kind: str) -> list[dict[str, str]]:
    category = "寿险" if kind == "death" else "重疾"
    prefer = "定期寿" if kind == "death" else ""
    return [
        {
            "product_id": row.get("product_id") or "",
            "product_name": row.get("product_name") or "",
            "insurer": row.get("insurer") or "",
            "category": row.get("category") or "",
        }
        for row in _pool(category, prefer)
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


def attach_products(result: dict[str, Any], picks: list[dict[str, Any]] | None = None, pro: bool = False) -> dict[str, Any]:
    result["product_refs"] = apply_picks(match_refs(result), picks)
    result["can_swap_products"] = bool(pro)
    if pro:
        result["catalog_choices"] = {"death": choices("death"), "critical": choices("critical")}
    elif result["product_refs"]:
        result["swap_hint"] = "替换为本机构推荐产品需专业版。"
    return result
