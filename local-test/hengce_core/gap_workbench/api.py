"""供网页调用的校验、测算和 PDF。不写案例内容到日志。"""

from __future__ import annotations

from typing import Any

from .engine import calculate
from .locale import comparison_lines
from .model import RULE_NOTES, RULE_VERSION, ASSUMPTION_VERSION, PAGE_BANNER, PAGE_PRIVACY, CaseError, apply_import, review_confirmation
from .pdf import PdfUnavailable, build_pdf
from .variant import apply_hypothetical_life, comparison_table

CONFIRMED_NAME = "zhiquan-gap-report.pdf"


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


def _lang(data: dict) -> str:
    lang = data.get("lang")
    return lang if lang in ("zh", "en") else "zh"


def calculate_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CaseError(["请提交 JSON 对象。"])
    result = calculate(unwrap_case(data), _lang(data))
    return {"ok": True, "result": result}


def compare_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("comparison"), dict):
        raise CaseError(["请提交对比方案。"])
    lang = _lang(data)
    original = calculate(unwrap_case(data), lang)
    spec = data["comparison"]
    prepared = apply_hypothetical_life(spec.get("case") or {}, spec.get("hypothetical_life") or {})
    other = calculate(prepared, lang)
    rows = comparison_table(original, other)
    original["comparison"] = {
        "label": "对比方案（假设）" if lang != "en" else "Comparison (hypothetical)",
        "rows": rows,
        "variant_hash": other["input_hash"],
        "lines": comparison_lines(rows, lang),
        "medical": other["medical"],
        "accident": other["accident"],
    }
    return {"ok": True, "result": original}


def _with_comparison(data: dict, result: dict, lang: str) -> dict:
    spec = data.get("comparison")
    if not data.get("include_comparison") or not isinstance(spec, dict):
        return result
    prepared = apply_hypothetical_life(spec.get("case") or {}, spec.get("hypothetical_life") or {})
    other = calculate(prepared, lang)
    rows = comparison_table(result, other)
    result["document"]["summary"].extend(comparison_lines(rows, lang))
    result["comparison"] = {"rows": rows, "variant_hash": other["input_hash"]}
    return result


def pdf_payload(data: Any) -> tuple[bytes | None, str, dict[str, Any] | None]:
    if not isinstance(data, dict):
        raise CaseError(["请提交 JSON 对象。"])
    lang = _lang(data)
    case = unwrap_case(data)
    result = calculate(case, lang)
    result = _with_comparison(data, result, lang)
    if data.get("include_comparison") and isinstance(data.get("confirmation"), dict):
        expected = (result.get("comparison") or {}).get("variant_hash")
        if data["confirmation"].get("comparison_hash") != expected:
            return None, "", {"ok": False, "message": "对比方案已变化，确认已失效，未生成 PDF。"}
    if data.get("draft") is True:
        return None, "", {"ok": False, "message": "不再提供草稿 PDF。请登录，由经办人确认后导出。"}
    branding = data.get("branding") if isinstance(data.get("branding"), dict) else None
    fictional = result.get("fictional") is not False
    verdict = review_confirmation(case, data.get("confirmation"), result)
    if not verdict["valid"]:
        return None, "", {"ok": False, "message": "确认与当前输入不一致，或仍有待核实项，未生成 PDF。", "confirmation": {"valid": False, "reason": verdict["reason"]}}
    picks = data.get("product_picks") if isinstance(data.get("product_picks"), list) else None
    org_products = data.get("org_products") if isinstance(data.get("org_products"), list) else None
    return build_pdf(result, confirmed=True, operator_label=verdict["operator_label"], lang=lang, branding=branding, fictional=fictional, product_picks=picks, org_products=org_products), CONFIRMED_NAME, None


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
