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
    death = member(result, "death", "陈先生")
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
    assert member(left, "death", "李先生")["gap_exact_yuan"] == member(right, "death", "李先生")["gap_exact_yuan"]


def test_child_has_no_death_gap_and_no_income_multiple_for_critical_illness():
    case = load_demo("single-income")
    case["members"][2]["annual_income"] = {"status": "confirmed", "amount": "10", "unit": "wan"}
    result = calculate(case)
    child_death = member(result, "death", "李小雨")
    child_ci = member(result, "critical", "李小雨")
    assert child_death["status"] == "not_applicable"
    assert child_death["gap_exact_yuan"] is None
    assert child_ci["gap_exact_yuan"] == "300000.00"
    assert "不按收入倍数" in child_ci["formula"]


def test_single_income_and_cover_expiring_before_the_horizon():
    result = calculate(load_demo("single-income"))
    death = member(result, "death", "李先生")
    spouse = member(result, "death", "李太太")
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
    critical = member(result, "critical", "李先生")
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
    death = member(result, "death", "李先生")
    assert death["gap_exact_yuan"] == "1000000.00"
    assert any("不计入" in note and "月供" in note for note in death["notes"])

    overlapped = copy.deepcopy(case)
    overlapped["household"]["living_expense"] = {"status": "confirmed", "amount": "200000", "unit": "yuan"}
    overlapped["household"]["living_includes_mortgage_payment"] = "yes"
    overlapped = calculate(overlapped)
    adjusted = member(overlapped, "death", "李先生")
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
    death = member(result, "death", "李先生")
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
    death = member(result, "death", "李先生")
    assert death["status"] == "provisional"
    assert death["gap_exact_yuan"] == member(confirmed, "death", "李先生")["gap_exact_yuan"]
    assert result["confirmation"]["eligible"] is False
    verdict = review_confirmation(case, {"input_hash": result["input_hash"], "operator_label": "王经理"}, result)
    assert verdict["valid"] is False


def test_changing_input_invalidates_confirmation():
    case = load_demo("single-income")
    result = calculate(case)
    verdict = review_confirmation(case, {"input_hash": result["input_hash"], "operator_label": "王经理"}, result)
    assert verdict["valid"] is True
    changed = copy.deepcopy(case)
    changed["household"]["living_expense"]["amount"] = "120001"
    moved = calculate(changed)
    assert moved["input_hash"] != result["input_hash"]
    stale = review_confirmation(changed, {"input_hash": result["input_hash"], "operator_label": "王经理"}, moved)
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
    assert restored["case"]["title"] == "李先生一家 · 单收入保障将到期"
    assert calculate(restored["case"])["input_hash"] == calculate(load_demo("single-income"))["input_hash"]
    assert member(calculate(restored["case"]), "death", "李先生")["gap_exact_yuan"] == "1050000.00"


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
    confirmed = build_pdf(result, confirmed=True, operator_label="王经理")
    confirmed_text = _pdf_text(confirmed)
    for figure in result["figure_strings"]:
        assert figure in confirmed_text
    assert "草稿，未经办人确认" not in confirmed_text
    assert "经办人已确认" in confirmed_text
    assert "682000.00" in confirmed_text
    assert "68万元" in confirmed_text
    assert "结论 已完整" in document
    assert "结论 不适用" in document
    assert "结论 complete" not in document
    assert "结论 not_applicable" not in document
    assert member(result, "death", "李先生")["status"] == "complete"
    assert result["input_hash"] in confirmed_text
    assert build_pdf(result, confirmed=True, operator_label="王经理") == confirmed
    _assert_client_page(result, confirmed)


def _assert_client_page(result, raw: bytes) -> None:
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw))
    assert len(reader.pages) >= 3
    cover = reader.pages[0].extract_text() or ""
    page1 = reader.pages[1].extract_text() or ""
    later = "\n".join((page.extract_text() or "") for page in reader.pages[2:])
    assert "家庭保障缺口测算报告" in cover
    assert "测算明细（供经纪人核对）" not in cover
    assert "测算明细（供经纪人核对）" not in page1
    assert "测算明细（供经纪人核对）" in later
    assert "不能相加" in page1
    assert "责任核对" in page1
    assert "不列金额" in page1
    assert "需求分析辅助，不构成投保建议。结论须经纪人审核。本页不列产品。" in page1
    assert result["rule_version"] in page1
    assert result["assumption_version"] in page1
    assert result["input_hash"][:8] in page1
    assert "仅使用虚构案例进行验证" in page1
    death = member(result, "death", "李先生")
    assert death["gap_talk_yuan"][:-1] in page1


def test_client_page_matches_engine_figures():
    dual = calculate(load_demo("dual-income"))
    assert member(dual, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert member(dual, "death", "张太太")["gap_exact_yuan"] == "1070000.00"
    assert member(dual, "death", "张先生")["need_exact_yuan"] == "1220000.00"
    assert member(dual, "death", "张先生")["offset_exact_yuan"] == "450000.00"
    assert member(dual, "critical", "张先生")["gap_exact_yuan"] == "740000.00"
    assert member(dual, "critical", "张太太")["gap_exact_yuan"] == "610000.00"
    assert member(dual, "critical", "张小明")["gap_exact_yuan"] == "300000.00"
    assert dual["compare"][0]["rows"][0]["gap_talk_yuan"] == "77万元"
    assert dual["compare"][1]["rows"][0]["gap_talk_yuan"] == "77万元"
    raw = build_pdf(dual, confirmed=True, operator_label="王经理", branding={"firm": "示例经纪"}, fictional=True)
    page1 = _pdf_text_page(raw, 1)
    later = _pdf_text_page(raw, None)
    for label in ("122万", "45万", "77万", "107万", "74万", "61万", "30万", "不适用"):
        assert label in page1
    assert "示例经纪" in page1
    assert "不当作 0" not in page1
    assert "1220000.00" in later
    assert "770000.00" in later
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")
    assert f"出具日期 {today}" in page1
    assert "2026-12-10" not in page1
    assert "输入哈希用于核对本报告与工作台输入是否一致" in later
    assert dual["input_hash"] in later
    assert "18 万元" in later
    assert "本人" in later
    assert "已确认" in later
    assert "{" not in later
    assert "schema" not in later
    assert "hengce.gap" not in later
    assert "confirmed" not in later
    cover = _pdf_text_page(raw, 0)
    assert "家庭保障缺口测算报告" in cover
    assert "中意守护挚爱" not in cover
    assert "中意守护挚爱" not in page1
    assert "中意守护挚爱3.0定期寿险（互联网专属）" in later
    assert "同方全球「臻爱2026」（A款）互联网定期寿险" in later
    assert "中英人寿爱守护C款重大疾病保险" in later
    assert "中英人寿爱相伴（典藏版）重大疾病保险" in later
    assert "产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。" in later
    bare = calculate(load_demo("dual-income"))
    saved = bare["input_hash"]
    from hengce_core.gap_workbench.products import attach_products
    attach_products(bare)
    assert bare["input_hash"] == saved
    assert member(bare, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert "product_refs" not in calculate(load_demo("dual-income"))
    single = calculate(load_demo("single-income"))
    assert member(single, "death", "李先生")["gap_exact_yuan"] == "1050000.00"
    assert single["compare"][0]["rows"][0]["gap_exact_yuan"] == "682000.00"
    single_pdf = build_pdf(single, confirmed=True, operator_label="王经理", fictional=True)
    single_page = _pdf_text_page(single_pdf, 1)
    single_all = _pdf_text_page(single_pdf, None)
    assert "105万" in single_page
    assert "68万" in single_page
    assert "1050000.00" in single_all
    assert "682000.00" in single_all
    unknown = calculate(load_demo("unknown-fields"))
    assert member(unknown, "death", "陈先生")["gap_exact_yuan"] is None
    unknown_page = _pdf_text_page(build_pdf(unknown, confirmed=True, operator_label="王经理", fictional=True), 1)
    assert "待核实，不当作 0" in unknown_page
    assert "缺口 0万" not in unknown_page
    english = calculate(load_demo("dual-income"), "en")
    english_page = _pdf_text_page(
        build_pdf(english, confirmed=True, operator_label="post", lang="en", fictional=True),
        1,
    )
    assert "Need" in english_page
    assert "1,220,000.00" in english_page
    assert "770,000.00" in english_page
    assert "Not applicable" in english_page
    assert "Fictional cases only." in english_page
    assert "Workings for the broker" not in english_page
    english_all = _pdf_text_page(
        build_pdf(english, confirmed=True, operator_label="post", lang="en", fictional=True),
        None,
    )
    assert "The input hash checks that this report matches the workbench input." in english_all
    assert "180,000 CNY" in english_all
    assert "{" not in english_all


def _pdf_text_page(raw: bytes, index: int | None) -> str:
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw))
    if index is None:
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    return reader.pages[index].extract_text() or ""


def test_dual_income_demo_numbers_and_mutually_exclusive_deaths():
    result = calculate(load_demo("dual-income"))
    assert result["confirmation"]["eligible"] is True
    assert member(result, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert member(result, "death", "张太太")["gap_exact_yuan"] == "1070000.00"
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
    assert member(with_items, "death", "张先生")["gap_exact_yuan"] == member(without, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    assert member(with_items, "death", "张太太")["gap_exact_yuan"] == "1070000.00"
    assert member(with_items, "critical", "张先生")["gap_exact_yuan"] == "740000.00"
    changed = copy.deepcopy(case)
    changed["priorities"][0]["importance"] = "低"
    moved = calculate(changed)
    assert moved["input_hash"] != with_items["input_hash"]
    assert member(moved, "death", "张先生")["gap_exact_yuan"] == "770000.00"
    verdict = review_confirmation(changed, {"input_hash": with_items["input_hash"], "operator_label": "王经理"}, moved)
    assert verdict["valid"] is False
    exported = json.dumps(case, ensure_ascii=False)
    restored = apply_import({"title": "旧"}, exported)
    assert restored["ok"] is True
    assert restored["case"]["priorities"][1]["title"] == "房贷与子女教育责任"
    assert calculate(restored["case"])["input_hash"] == with_items["input_hash"]
    single = calculate(load_demo("single-income"))
    assert member(single, "death", "李先生")["gap_exact_yuan"] == "1050000.00"
    assert single["compare"][0]["rows"][0]["gap_exact_yuan"] == "682000.00"
    unknown = calculate(load_demo("unknown-fields"))
    assert member(unknown, "death", "陈先生")["status"] == "blocked"
    assert unknown["priorities"][0]["status"] == "待讨论"
    assert "本次优先讨论事项" in "\n".join(with_items["document"]["summary"])
    assert "客户说明（经办人记录）" in "\n".join(with_items["document"]["summary"])
    landing = (ROOT / "local-test" / "web" / "gap.html").read_text(encoding="utf-8")
    page = (ROOT / "local-test" / "web" / "gap-workbench.html").read_text(encoding="utf-8")
    data = (ROOT / "local-test" / "web" / "gap-data.html").read_text(encoding="utf-8")
    css = (ROOT / "local-test" / "web" / "gap.css").read_text(encoding="utf-8")
    script = (ROOT / "local-test" / "web" / "gap.js").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "gap-workbench-guide.md").read_text(encoding="utf-8")
    assert "虚构案例可免费体验" in landing
    assert "体验虚构家庭" in landing
    assert "770000.00" in landing
    fresh = calculate(load_demo("dual-income"))
    assert fresh["rule_version"] == "gap-wb-1"
    assert member(fresh, "death", "张先生")["gap_exact_yuan"] in landing
    assert member(fresh, "death", "张太太")["gap_exact_yuan"] in landing
    assert "demo-2026.12-a" in landing
    assert fresh["rule_version"] in landing
    assert "案例保存在本机，计算时发送至服务器处理" in page
    assert "导出 PDF 需登录" in page
    assert "查看数据处理说明" in page
    library = (ROOT / "local-test" / "web" / "library.html").read_text(encoding="utf-8")
    assert "每导出一份 PDF 算一份报告" in library
    assert "可替换为本机构推荐产品" in library
    assert "报告首页为一页客户版" in (ROOT / "local-test" / "web" / "library.html").read_text(encoding="utf-8")
    assert "报告首页为一页客户版" in page
    assert "一份报告 = 一个导出的 PDF" in (ROOT / "local-test" / "web" / "terms.html").read_text(encoding="utf-8")
    assert "下载草稿" not in script
    assert "导出 PDF" in script
    assert "只保存在你自己的浏览器里" in data
    assert "算完就丢掉，不保存" in data
    assert "不收姓名、身份证号和电话" in data
    assert "最多保留 7 天" in data
    assert "不要在留言里写客户的身份信息或健康情况" in data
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


def test_gap_messages_and_anonymous_chat(gap_server):
    import urllib.error
    import urllib.request

    sys.path.insert(0, str(ROOT / "local-test"))
    from hengce_core.captcha import recognize

    base, err_path = gap_server

    def captcha_fields():
        meta = json.loads(_get(base + "/api/captcha").text)
        image = _get(base + meta["image"]).raw
        return {"captcha_id": meta["id"], "captcha_answer": recognize(image)}

    def post(path, payload, cookie=""):
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return _Response(response.status, dict(response.headers), response.read())
        except urllib.error.HTTPError as exc:
            return _Response(exc.code, dict(exc.headers), exc.read())

    missing = post("/api/gap/message", {"email": "a@zhiquan-demo.org", "body": "你好", "consent": True})
    assert missing.status == 400
    assert "人机校验" in missing.text

    bad = post("/api/gap/message", {"body": "只有留言", "consent": True, **captcha_fields()})
    assert bad.status == 400
    assert "邮箱" in json.loads(bad.text)["message"]
    assert "只有留言" not in err_path.read_text(encoding="utf-8", errors="replace")

    token = "函件编号GAPMSG88421"
    payload = {"name": "王经理", "email": "post@zhiquan-demo.org", "phone": "wx-demo",
               "org_type": "保险经纪", "body": "想了解试用合作。" + token, "consent": True}
    first = post("/api/gap/message", {**payload, **captcha_fields()})
    assert first.status == 200, first.text
    assert json.loads(first.text)["ok"] is True
    again = post("/api/gap/message", {**payload, **captcha_fields()})
    assert json.loads(again.text)["duplicate"] is True
    logs = err_path.read_text(encoding="utf-8", errors="replace")
    assert token not in logs

    for index in range(8):
        extra = post("/api/gap/message", {
            "email": f"n{index}@zhiquan-demo.org", "body": f"另一条留言{index}", "consent": True, **captcha_fields(),
        })
        assert extra.status == 200, extra.text
    limited = post("/api/gap/message", {
        "email": "late@zhiquan-demo.org", "body": "超过次数", "consent": True, **captcha_fields(),
    })
    assert limited.status == 429

    anon = _post(base + "/api/chat", {"question": "等待期是什么意思？"})
    assert anon.status == 401

    declined = post("/api/gap/ask", {"question": "推荐一款重疾险"}, "hc_vid=aaaaaaaaaaaaaaaaaaaaaaaa")
    body = json.loads(declined.text)
    assert declined.status == 200
    assert body["mode"] == "decline"
    assert body["leave_message"] is True
    assert "给我留言" in body["answer"]
    assert "建议购买" not in body["answer"]
    assert "推荐一款重疾险" not in err_path.read_text(encoding="utf-8", errors="replace")

    for _ in range(5):
        step = post("/api/gap/ask", {"question": "这个演示怎么用？"}, "hc_vid=aaaaaaaaaaaaaaaaaaaaaaaa")
        assert step.status == 200
    capped = post("/api/gap/ask", {"question": "这个演示怎么用？"}, "hc_vid=aaaaaaaaaaaaaaaaaaaaaaaa")
    assert capped.status == 429
    assert "给我留言" in json.loads(capped.text)["message"]

    for index in range(4):
        vid = f"{index:024x}"
        ok = post("/api/gap/ask", {"question": "案例数据存在哪里？"}, f"hc_vid={vid}")
        assert ok.status == 200, ok.text
    day = post("/api/gap/ask", {"question": "案例数据存在哪里？"}, "hc_vid=bbbbbbbbbbbbbbbbbbbbbbbb")
    assert day.status == 429

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(base + "/admin", timeout=10)
        raise AssertionError("admin should redirect")
    except urllib.error.HTTPError as exc:
        assert exc.code in (302, 303)
        assert "/login" in (exc.headers.get("Location") or "")

    guest = _get_cookie(base + "/api/admin/gap-messages", "")
    assert guest.status == 401
    assert post("/api/admin/gap-message-delete", {"id": 1}).status == 401

    def session_for(email):
        import http.cookiejar
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def opener_post(path, payload):
            request = urllib.request.Request(
                base + path,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            try:
                with opener.open(request, timeout=20) as response:
                    return response.status, response.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read().decode("utf-8")

        status, text = opener_post("/api/register", {
            "email": email, "password": "test-pass-1", "consent": True, **captcha_fields(),
        })
        assert status == 200, text
        status, text = opener_post("/api/login", {"email": email, "password": "test-pass-1", **captcha_fields()})
        assert status == 200, text
        return "; ".join(f"{item.name}={item.value}" for item in jar)

    stranger = session_for("gap-guest@zhiquan-demo.org")
    forbidden = _get_cookie(base + "/api/admin/gap-messages", stranger)
    assert forbidden.status == 403
    admin = session_for("gap-admin@zhiquan-demo.org")
    page = _get_cookie(base + "/admin", admin)
    assert page.status == 200
    assert "家庭缺口页留言" in page.text
    listed = json.loads(_get_cookie(base + "/api/admin/gap-messages", admin).text)
    assert any(token in item["body"] for item in listed["messages"])
    target = next(item["id"] for item in listed["messages"] if token in item["body"])
    removed = post("/api/admin/gap-message-delete", {"id": target}, admin)
    assert removed.status == 200, removed.text
    after = json.loads(_get_cookie(base + "/api/admin/gap-messages", admin).text)
    assert all(token not in item["body"] for item in after["messages"])
    assert token not in err_path.read_text(encoding="utf-8", errors="replace")


def _get_cookie(url, cookie):
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return _Response(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as exc:
        return _Response(exc.code, dict(exc.headers), exc.read())


def test_http_gap_is_public_and_does_not_log_case_content(gap_server):
    base, err_path = gap_server
    page = _get(base + "/gap")
    assert page.status == 200
    assert "虚构案例可免费体验" in page.text
    assert "体验虚构家庭" in page.text
    bench = _get(base + "/gap/workbench")
    assert bench.status == 200
    assert "案例保存在本机，计算时发送至服务器处理" in bench.text
    data = _get(base + "/gap/data")
    assert data.status == 200
    assert "只保存在你自己的浏览器里" in data.text
    assert "算完就丢掉，不保存" in data.text
    assert _get(base + "/gap/guide").status == 200
    assert _get(base + "/api/meta").status == 200

    case = load_demo("single-income")
    case["members"][0]["annual_income"] = {"status": "confirmed", "amount": "87654321", "unit": "yuan"}
    calculated = _post(base + "/api/gap/calculate", {"case": case})
    assert calculated.status == 200, calculated.text[:300]
    body = json.loads(calculated.text)
    death = member(body["result"], "death", "李先生")
    assert death["gap_exact_yuan"]
    logs = err_path.read_text(encoding="utf-8", errors="replace")
    assert "87654321" not in logs
    assert "gap workbench failed" not in logs

    draft = _post(base + "/api/gap/pdf", {"case": load_demo("single-income"), "draft": True})
    assert draft.status == 410
    assert "不再提供草稿" in draft.text
    assert not (draft.headers.get("Content-Type") or "").startswith("application/pdf")
    refused = _post(base + "/api/gap/pdf", {"case": load_demo("single-income"), "draft": False, "confirmation": {"input_hash": "0" * 64, "operator_label": "王经理"}})
    assert refused.status == 401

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
    env.update({
        "HENGCE_DB": str(tmp / "u.db"),
        "HENGCE_PORT": str(port),
        "HENGCE_LLM": "off",
        "HENGCE_ADMIN_EMAILS": "gap-admin@zhiquan-demo.org",
    })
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
