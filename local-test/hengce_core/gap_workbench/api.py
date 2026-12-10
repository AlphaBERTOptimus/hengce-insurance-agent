"""供网页调用的校验、测算和 PDF。不写案例内容到日志。"""

from __future__ import annotations

from typing import Any

from .engine import calculate
from .model import RULE_NOTES, RULE_VERSION, ASSUMPTION_VERSION, PAGE_BANNER, PAGE_PRIVACY, CaseError, apply_import, review_confirmation
from .pdf import PdfUnavailable, build_pdf

DRAFT_NAME = "hengce-gap-draft.pdf"
CONFIRMED_NAME = "hengce-gap-confirmed.pdf"


def unwrap_case(data: Any) -> Any:
    if isinstance(data, dict) and "case" in data and "schema" not in data:
        return data["case"]
    return data


def validate_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"ok": False, "errors": ["请提交 JSON 对象。"]}
    try:
        load_target = unwrap_case(data)
        from .model import load_case

        load_case(load_target)
    except CaseError as exc:
        return {"ok": False, "errors": list(exc.errors)}
    return {"ok": True, "errors": []}


def import_payload(current: dict | None, raw: str) -> dict[str, Any]:
    return apply_import(current, raw)


def calculate_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CaseError(["请提交 JSON 对象。"])
    result = calculate(unwrap_case(data))
    return {"ok": True, "result": result}


def pdf_payload(data: Any) -> tuple[bytes | None, str, dict[str, Any] | None]:
    if not isinstance(data, dict):
        raise CaseError(["请提交 JSON 对象。"])
    case = unwrap_case(data)
    result = calculate(case)
    if data.get("draft", True) is not False:
        return build_pdf(result, confirmed=False), DRAFT_NAME, None
    verdict = review_confirmation(case, data.get("confirmation"), result)
    if not verdict["valid"]:
        return None, "", {"ok": False, "message": "确认与当前输入不一致，或仍有待核实项，未生成确认版。", "confirmation": {"valid": False, "reason": verdict["reason"]}}
    return build_pdf(result, confirmed=True, operator_label=verdict["operator_label"]), CONFIRMED_NAME, None


def rules_payload() -> dict[str, Any]:
    return {
        "ok": True,
        "rule_version": RULE_VERSION,
        "assumption_version": ASSUMPTION_VERSION,
        "banner": PAGE_BANNER,
        "privacy": PAGE_PRIVACY,
        "notes": list(RULE_NOTES),
        "login_required": False,
    }
