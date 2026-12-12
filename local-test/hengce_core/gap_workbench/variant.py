"""对比方案只是另一份案例。原方案不被改写，假设保额只加一次。"""
from __future__ import annotations

import copy
from decimal import Decimal, InvalidOperation
from typing import Any

from .model import CaseError, fen, yuan_str


def apply_hypothetical_life(case: dict, adds: dict | None) -> dict:
    """返回副本。已确认或口述待确认的保额只加一次；确认没有时，假设额就是这份保障。"""
    out = copy.deepcopy(case)
    extra = adds or {}
    if not isinstance(extra, dict):
        raise CaseError(["假设保额的格式不正确。"])
    by_id = {member["id"]: member for member in out.get("members", [])}
    for member_id, raw in extra.items():
        if raw in (None, "", 0, "0", "0.00"):
            continue
        member = by_id.get(member_id)
        if member is None:
            raise CaseError(["假设保额对应的成员不存在。"])
        try:
            yuan = Decimal(str(raw))
        except (InvalidOperation, ValueError) as exc:
            raise CaseError(["假设保额不是数字。"]) from exc
        if yuan < 0:
            raise CaseError(["假设保额不能为负。"])
        life = member.setdefault("life", {"status": "unknown"})
        status = life.get("status")
        if status in ("confirmed", "stated_pending"):
            current = Decimal(str(life.get("amount") or "0"))
            if life.get("unit") == "wan":
                current *= Decimal(10000)
            life["amount"] = format(current + yuan, "f")
            life["unit"] = "yuan"
        elif status in ("confirmed_absent", "unknown"):
            member["life"] = {
                "status": "confirmed",
                "amount": format(yuan, "f"),
                "unit": "yuan",
                "term_end_age": {"status": "confirmed", "lifelong": True},
            }
        else:
            raise CaseError(["这份身故保障的状态不能加上假设保额。"])
    return out


def _diff(left: str | None, right: str | None) -> str | None:
    if not left or not right:
        return None
    return yuan_str(fen(Decimal(right)) - fen(Decimal(left)))


def comparison_table(original: dict, variant: dict) -> list[dict[str, Any]]:
    rows = []
    for key in ("death", "critical"):
        other = {item["member_id"]: item for item in variant[key]["members"]}
        for item in original[key]["members"]:
            match = other.get(item["member_id"], {})
            rows.append(
                {
                    "scenario": key,
                    "member_id": item["member_id"],
                    "member": item["label"],
                    "need": item.get("need_exact_yuan"),
                    "support": item.get("offset_exact_yuan"),
                    "gap": item.get("gap_exact_yuan"),
                    "variant_need": match.get("need_exact_yuan"),
                    "variant_support": match.get("offset_exact_yuan"),
                    "variant_gap": match.get("gap_exact_yuan"),
                    "gap_difference": _diff(item.get("gap_exact_yuan"), match.get("gap_exact_yuan")),
                }
            )
    return rows
