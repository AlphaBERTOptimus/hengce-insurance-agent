"""家庭缺口工作台的规则、导入和 PDF。不改既有单人测算。"""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-test"))

from hengce_core.gap import SAMPLE_EXPECTED, SAMPLE_SLOTS, calculate as legacy_calculate  # noqa: E402
from hengce_core.gap_workbench.engine import calculate  # noqa: E402
from hengce_core.gap_workbench.model import RULE_NOTES, apply_import, review_confirmation  # noqa: E402
from hengce_core.gap_workbench.pdf import build_pdf  # noqa: E402

DEMOS = ROOT / "local-test" / "gap_demos"
RULES = ROOT / "docs" / "gap-workbench-rules.md"


def load_demo(name: str) -> dict:
    return json.loads((DEMOS / f"{name}.json").read_text(encoding="utf-8"))


def member(result: dict, kind: str, label: str) -> dict:
    return next(item for item in result[kind]["members"] if item["label"] == label)


def test_legacy_single_person_gap_is_unchanged():
    result = legacy_calculate(SAMPLE_SLOTS, age=35)
    for key, gap in SAMPLE_EXPECTED.items():
        assert result["items"][key]["gap"] == gap


def test_rules_document_matches_engine_notes():
    text = RULES.read_text(encoding="utf-8")
    assert "gap-wb-1" in text
    assert "demo-2026.12-a" in text
    for note in RULE_NOTES:
        assert note in text


def test_unknown_is_not_treated_as_zero():
    result = calculate(load_demo("unknown-fields"))
    death = member(result, "death", "成员甲")
    assert death["status"] == "blocked"
    assert death["gap_exact_yuan"] is None
    assert death["display"] == "待核实"
    blob = json.dumps(death, ensure_ascii=False)
    assert "不能当作 0" in blob
    assert result["confirmation"]["eligible"] is False


def test_yuan_and_wan_are_the_same_amount():
    wan = load_demo("single-income")
    yuan = copy.deepcopy(wan)
    yuan["members"][0]["annual_income"] = {"status": "confirmed", "amount": "250000", "unit": "yuan"}
    yuan["household"]["mortgage_balance"] = {"status": "confirmed", "amount": "500000", "unit": "yuan"}
    left = calculate(wan)
    right = calculate(yuan)
    assert left["input_hash"] == right["input_hash"]
    assert member(left, "death", "成员甲")["gap_exact_yuan"] == member(right, "death", "成员甲")["gap_exact_yuan"]


def test_child_has_no_death_gap_and_no_income_multiple_for_critical_illness():
    case = load_demo("single-income")
    case["members"][2]["annual_income"] = {"status": "confirmed", "amount": "10", "unit": "wan"}
    result = calculate(case)
    child_death = member(result, "death", "成员丙")
    child_ci = member(result, "critical", "成员丙")
    assert child_death["status"] == "not_applicable"
    assert child_death["gap_exact_yuan"] is None
    assert child_ci["gap_exact_yuan"] == "300000.00"
    assert "不按收入倍数" in child_ci["formula"]


def test_single_income_and_cover_expiring_before_the_horizon():
    result = calculate(load_demo("single-income"))
    death = member(result, "death", "成员甲")
    spouse = member(result, "death", "成员乙")
    assert spouse["status"] == "not_applicable"
    assert death["gap_exact_yuan"] == "1050000.00"
    assert death["gap_talk_yuan"] == "105万元"
    assert death["life_cover_exact_yuan"] == "0.00"
    assert any("期限前到期" in note for note in death["notes"])
    by_year = {block["living_years"]: block for block in result["compare"]}
    assert by_year[5]["rows"][0]["gap_exact_yuan"] == "1050000.00"
    assert by_year[3]["rows"][0]["gap_exact_yuan"] == "682000.00"
    assert by_year[3]["rows"][0]["gap_talk_yuan"] == "68万元"
    assert by_year[5]["rows"][0]["gap_exact_yuan"] == death["gap_exact_yuan"]
    critical = member(result, "critical", "成员甲")
    assert critical["gap_exact_yuan"] == "1050000.00"
    assert critical["offset_exact_yuan"] == "0.00"


def test_mortgage_principal_and_payment_are_not_both_counted():
    case = load_demo("single-income")
    case["household"]["living_expense"] = {"status": "confirmed", "amount": "0", "unit": "yuan"}
    case["household"]["mortgage_balance"] = {"status": "confirmed", "amount": "1000000", "unit": "yuan"}
    case["household"]["mortgage_payment_monthly"] = {"status": "confirmed", "amount": "5000", "unit": "yuan"}
    case["members"][2]["education_annual"] = {"status": "confirmed_absent"}
    case["household"]["liquid_assets"] = {"status": "confirmed_absent"}
    case["members"][0]["life"] = {"status": "confirmed_absent"}
    result = calculate(case)
    death = member(result, "death", "成员甲")
    assert death["gap_exact_yuan"] == "1000000.00"
    assert any("不计入" in note and "月供" in note for note in death["notes"])

    overlapped = copy.deepcopy(case)
    overlapped["household"]["living_expense"] = {"status": "confirmed", "amount": "200000", "unit": "yuan"}
    overlapped["household"]["living_includes_mortgage_payment"] = "yes"
    overlapped = calculate(overlapped)
    adjusted = member(overlapped, "death", "成员甲")
    # 年供 60000 先从 200000 里扣除，再按 0.70 乘 5 年：140000 × 0.70 × 5 = 490000，加本金 1000000。
    assert adjusted["gap_exact_yuan"] == "1490000.00"
    assert any("先扣减年供" in note for note in adjusted["notes"])


def test_education_is_not_counted_twice():
    case = load_demo("single-income")
    case["household"]["living_includes_education"] = "yes"
    case["household"]["mortgage_balance"] = {"status": "confirmed_absent"}
    case["household"]["liquid_assets"] = {"status": "confirmed_absent"}
    case["members"][0]["life"] = {"status": "confirmed_absent"}
    result = calculate(case)
    death = member(result, "death", "成员甲")
    education = next(line for line in death["lines"] if line["label"] == "教育支出合计")
    assert education["exact_yuan"] == "0.00"
    assert any("不再单列" in note for note in death["notes"])
    # 12 万 × 0.70 × 5 年 = 420000。若把每年 1.5 万再加 12 年，会多出 180000。
    assert death["gap_exact_yuan"] == "420000.00"


def test_stated_pending_is_provisional_and_cannot_be_confirmed():
    case = load_demo("single-income")
    confirmed = calculate(case)
    case["members"][0]["annual_income"]["status"] = "stated_pending"
    result = calculate(case)
    death = member(result, "death", "成员甲")
    assert death["status"] == "provisional"
    assert death["gap_exact_yuan"] == member(confirmed, "death", "成员甲")["gap_exact_yuan"]
    assert result["confirmation"]["eligible"] is False
    verdict = review_confirmation(case, {"input_hash": result["input_hash"], "operator_label": "岗位甲"}, result)
    assert verdict["valid"] is False


def test_changing_input_invalidates_confirmation():
    case = load_demo("single-income")
    result = calculate(case)
    verdict = review_confirmation(case, {"input_hash": result["input_hash"], "operator_label": "岗位甲"}, result)
    assert verdict["valid"] is True
    changed = copy.deepcopy(case)
    changed["household"]["living_expense"]["amount"] = "120001"
    moved = calculate(changed)
    assert moved["input_hash"] != result["input_hash"]
    stale = review_confirmation(changed, {"input_hash": result["input_hash"], "operator_label": "岗位甲"}, moved)
    assert stale["valid"] is False
    assert "失效" in stale["reason"]


def test_import_failure_does_not_replace_the_current_case():
    current = load_demo("dual-income")
    failed = apply_import(current, "{这不是 JSON")
    assert failed["ok"] is False
    assert failed["replaced"] is False
    assert failed["case"] is current
    rejected = apply_import(current, json.dumps({"schema": "hengce.gap.case.v1", "fictional": False}))
    assert rejected["case"] is current
    exported = json.dumps(load_demo("single-income"), ensure_ascii=False)
    restored = apply_import(current, exported)
    assert restored["ok"] is True
    assert restored["case"]["title"] == "虚构案例乙 · 单收入保障将到期"
    assert calculate(restored["case"])["input_hash"] == calculate(load_demo("single-income"))["input_hash"]
    assert member(calculate(restored["case"]), "death", "成员甲")["gap_exact_yuan"] == "1050000.00"


def test_medical_and_accident_do_not_calculate_a_sum_gap():
    result = calculate(load_demo("single-income"))
    assert result["medical"]["calculates_gap"] is False
    assert result["accident"]["calculates_gap"] is False
    assert "不计算医疗保额缺口" in result["medical"]["note"]
    assert "不按年收入倍数" in result["accident"]["note"]
    blob = json.dumps({"medical": result["medical"], "accident": result["accident"]}, ensure_ascii=False)
    assert "gap_exact_yuan" not in blob
    assert "2000000" not in blob


def test_pdf_uses_the_same_figures_as_the_result():
    result = calculate(load_demo("single-income"))
    document = "\n".join(result["document"]["summary"] + result["document"]["analysis"] + result["document"]["appendix"])
    for figure in result["figure_strings"]:
        assert figure in document
    draft = build_pdf(result, confirmed=False)
    confirmed = build_pdf(result, confirmed=True, operator_label="岗位甲")
    draft_text = _pdf_text(draft)
    confirmed_text = _pdf_text(confirmed)
    for figure in result["figure_strings"]:
        assert figure in draft_text
        assert figure in confirmed_text
    assert "草稿，未经办人确认" in draft_text
    assert "草稿，未经办人确认" not in confirmed_text
    assert "经办人已确认" in confirmed_text
    assert "682000.00" in draft_text
    assert "68万元" in draft_text
    assert result["input_hash"] in draft_text
    assert build_pdf(result, confirmed=False) == draft


def test_dual_income_demo_numbers_and_mutually_exclusive_deaths():
    result = calculate(load_demo("dual-income"))
    assert result["confirmation"]["eligible"] is True
    assert member(result, "death", "成员甲")["gap_exact_yuan"] == "770000.00"
    assert member(result, "death", "成员乙")["gap_exact_yuan"] == "1070000.00"
    assert "不能相加" in result["death"]["exclusive"]
    assert "household_gap" not in result["death"]


def test_priorities_enter_the_hash_without_changing_amounts():
    case = load_demo("dual-income")
    bare = copy.deepcopy(case)
    bare.pop("priorities")
    with_items = calculate(case)
    without = calculate(bare)
    assert with_items["input_snapshot"]["priorities"][0]["title"] == "主要收入中断后维持家庭生活"
    assert with_items["input_hash"] != without["input_hash"]
    assert member(with_items, "death", "成员甲")["gap_exact_yuan"] == member(without, "death", "成员甲")["gap_exact_yuan"] == "770000.00"
    assert member(with_items, "death", "成员乙")["gap_exact_yuan"] == "1070000.00"
    assert member(with_items, "critical", "成员甲")["gap_exact_yuan"] == "740000.00"
    changed = copy.deepcopy(case)
    changed["priorities"][0]["importance"] = "低"
    moved = calculate(changed)
    assert moved["input_hash"] != with_items["input_hash"]
    assert member(moved, "death", "成员甲")["gap_exact_yuan"] == "770000.00"
    verdict = review_confirmation(changed, {"input_hash": with_items["input_hash"], "operator_label": "岗位甲"}, moved)
    assert verdict["valid"] is False
    exported = json.dumps(case, ensure_ascii=False)
    restored = apply_import({"title": "旧"}, exported)
    assert restored["ok"] is True
    assert restored["case"]["priorities"][1]["title"] == "房贷与子女教育责任"
    assert calculate(restored["case"])["input_hash"] == with_items["input_hash"]
    single = calculate(load_demo("single-income"))
    assert member(single, "death", "成员甲")["gap_exact_yuan"] == "1050000.00"
    assert single["compare"][0]["rows"][0]["gap_exact_yuan"] == "682000.00"
    unknown = calculate(load_demo("unknown-fields"))
    assert member(unknown, "death", "成员甲")["status"] == "blocked"
    assert unknown["priorities"][0]["status"] == "待讨论"
    assert "本次优先讨论事项" in "\n".join(with_items["document"]["summary"])
    assert "客户说明（经办人记录）" in "\n".join(with_items["document"]["summary"])
    landing = (ROOT / "local-test" / "web" / "gap.html").read_text(encoding="utf-8")
    page = (ROOT / "local-test" / "web" / "gap-workbench.html").read_text(encoding="utf-8")
    data = (ROOT / "local-test" / "web" / "gap-data.html").read_text(encoding="utf-8")
    css = (ROOT / "local-test" / "web" / "gap.css").read_text(encoding="utf-8")
    script = (ROOT / "local-test" / "web" / "gap.js").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "gap-workbench-guide.md").read_text(encoding="utf-8")
    assert "演示验证版，仅使用虚构案例" in landing
    assert "体验虚构家庭" in landing
    assert "770000.00" in landing
    assert "演示验证版，仅使用虚构案例。案例本机保存；计算时发送至服务器处理。" in page
    assert "查看数据处理说明" in page
    assert "不是加密保险库" in data
    assert "不是防篡改审计" in data
    assert "本机保存不会自动跨设备同步，请导出备份。" in script
    assert ".only-narrow.cards { display: none; }" in css
    assert ".only-narrow { display: none; }" not in css
    assert "gap_exact_yuan" in script
    assert "gap_talk_yuan" in script
    for banned in ("工商银行", "ICBC", "工小财", "仅供营销参考", "推荐产品", "* 0.7", "* 10", "2,299", "2299"):
        assert banned not in landing
        assert banned not in page
        assert banned not in data
        assert banned not in script
    assert "不需要登录" in guide
    assert "不是防篡改审计" in guide


def test_http_gap_is_public_and_does_not_log_case_content(gap_server):
    base, err_path = gap_server
    page = _get(base + "/gap")
    assert page.status == 200
    assert "演示验证版，仅使用虚构案例" in page.text
    assert "体验虚构家庭" in page.text
    bench = _get(base + "/gap/workbench")
    assert bench.status == 200
    assert "案例本机保存；计算时发送至服务器处理。" in bench.text
    data = _get(base + "/gap/data")
    assert data.status == 200
    assert "不是加密保险库" in data.text
    assert _get(base + "/gap/guide").status == 200
    assert _get(base + "/api/meta").status == 200

    case = load_demo("single-income")
    case["members"][0]["annual_income"] = {"status": "confirmed", "amount": "87654321", "unit": "yuan"}
    calculated = _post(base + "/api/gap/calculate", {"case": case})
    assert calculated.status == 200, calculated.text[:300]
    body = json.loads(calculated.text)
    death = member(body["result"], "death", "成员甲")
    assert death["gap_exact_yuan"]
    logs = err_path.read_text(encoding="utf-8", errors="replace")
    assert "87654321" not in logs
    assert "gap workbench failed" not in logs

    draft = _post(base + "/api/gap/pdf", {"case": load_demo("single-income"), "draft": True})
    assert draft.status == 200
    assert draft.headers["Content-Type"].startswith("application/pdf")
    refused = _post(base + "/api/gap/pdf", {"case": load_demo("single-income"), "draft": False, "confirmation": {"input_hash": "0" * 64, "operator_label": "岗位甲"}})
    assert refused.status == 409
    assert "未生成确认版" in refused.text

    legacy = _post(base + "/api/advisor-gap", {"age": 35, "slots": {"annual_income": 50, "annual_expense": 20, "retire_age": 60}})
    assert legacy.status == 401

    bad = _post(base + "/api/gap/validate", {"case": {"schema": "hengce.gap.case.v1", "fictional": False}})
    assert json.loads(bad.text)["ok"] is False


@pytest.fixture(scope="module")
def gap_server(tmp_path_factory):
    import os
    import socket
    import subprocess
    import time
    import urllib.request

    tmp = tmp_path_factory.mktemp("gap-http")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    err_path = tmp / "server.err"
    env = dict(os.environ)
    env.update({"HENGCE_DB": str(tmp / "u.db"), "HENGCE_PORT": str(port), "HENGCE_LLM": "off"})
    env.pop("PORT", None)
    env.pop("ZHIPU_API_KEY", None)
    env.pop("OPENAI_API_KEY", None)
    env.pop("RESEND_API_KEY", None)
    with err_path.open("w", encoding="utf-8") as err:
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "local-test" / "server.py")],
            env=env,
            cwd=str(ROOT / "local-test"),
            stdout=subprocess.DEVNULL,
            stderr=err,
        )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/api/meta", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise AssertionError(err_path.read_text(encoding="utf-8", errors="replace")[-2000:])
        yield base, err_path
    finally:
        proc.terminate()
        proc.wait(5)


def _get(url: str):
    import urllib.request

    with urllib.request.urlopen(url, timeout=10) as response:
        return _Response(response.status, dict(response.headers), response.read())


def _post(url: str, payload: dict):
    import urllib.error
    import urllib.request

    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return _Response(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as exc:
        return _Response(exc.code, dict(exc.headers), exc.read())


class _Response:
    def __init__(self, status: int, headers: dict, raw: bytes):
        self.status = status
        self.headers = headers
        self.raw = raw
        self.text = raw.decode("utf-8", "replace")


def _pdf_text(raw: bytes) -> str:
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw))
    return "\n".join((page.extract_text() or "") for page in reader.pages)
