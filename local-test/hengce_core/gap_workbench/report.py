"""把引擎结果整理成一份能读的报告结构。

只抄写引擎已经算出的数字；三种口径对照与敏感性在引擎里算好后传入。
首页示例、工作台报告页、PDF 共用这一份结构，数字同源。
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .model import talk_str, yuan_str

_NEED_LABELS = ("房贷本金", "其他负债本金", "教育支出合计", "家庭日常支出准备", "身故一次性费用")
_SUPPORT_LABELS = ("可计入的可变现资产", "可计入的身故保障")
_CI_NEED = ("重疾需求",)
_CI_SUPPORT = ("可计入的重疾保障",)


def _d(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def _pct(part: Decimal, total: Decimal) -> str:
    if total <= 0:
        return "—"
    value = (part / total * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{value}%"


_PLAIN_NOTES = {
    "房贷本金": "房贷还剩的本金，只算本金，月供不重复算。",
    "其他负债本金": "房贷之外的借款本金。",
    "教育支出合计": "孩子教育准备到设定年龄，未包含在日常支出里的部分。",
    "身故一次性费用": "丧葬等一次性费用，默认数字可以改。",
    "可计入的可变现资产": "能动用的存款等资产，已减去指定用于教育的部分。",
    "可计入的身故保障": "已有身故保障中，期限覆盖这个情景的部分。",
    "可计入的重疾保障": "已有重疾保障中，期限覆盖这个情景的部分。",
}


def _items(lines: list[dict], labels: tuple, total: Decimal) -> list[dict]:
    by_label = {line["label"]: line for line in lines}
    out = []
    for label in labels:
        line = by_label.get(label)
        if not line:
            continue
        amount = _d(line["exact_yuan"])
        note = _PLAIN_NOTES.get(label, line["note"])
        if label == "家庭日常支出准备":
            note = (
                "其他成员的收入已覆盖日常支出，这一项不用再准备。"
                if amount == 0
                else "收入中断后，日常支出减去其他成员收入，差额按保障年数准备。"
            )
        if label == "重疾需求":
            note = "治疗储备加收入补偿年数，不抵扣寿险、医疗和意外保障。"
        out.append({
            "label": label,
            "exact_yuan": line["exact_yuan"],
            "talk": talk_str(amount),
            "share": _pct(amount, total),
            "note": note,
        })
    return out


def _scenario(item: dict, kind: str) -> dict:
    base = {
        "member_id": item["member_id"],
        "label": item["label"],
        "kind": kind,
        "status": item["status"],
        "display": item["display"],
        "gap_talk_yuan": item.get("gap_talk_yuan"),
        "need_items": [],
        "support_items": [],
        "need_talk": None,
        "support_talk": None,
        "coverage_share": None,
        "conclusion": "",
    }
    if not item.get("gap_exact_yuan"):
        base["conclusion"] = (
            "这个情景不适用，不是缺口为 0。" if item["status"] == "not_applicable"
            else "还有没核实的信息，本次不算缺口，未知不会当成 0。"
        )
        return base
    need = _d(item["need_exact_yuan"])
    support = _d(item["offset_exact_yuan"])
    gap = _d(item["gap_exact_yuan"])
    if kind == "death":
        base["need_items"] = _items(item["lines"], _NEED_LABELS, need)
        base["support_items"] = _items(item["lines"], _SUPPORT_LABELS, support)
    else:
        base["need_items"] = _items(item["lines"], _CI_NEED, need)
        base["support_items"] = _items(item["lines"], _CI_SUPPORT, support)
    base["need_talk"] = talk_str(need)
    base["support_talk"] = talk_str(support)
    base["coverage_share"] = _pct(support, need)
    if gap == 0:
        base["conclusion"] = f"按当前假设，已有支持 {talk_str(support)} 已覆盖需求 {talk_str(need)}，这个情景没有缺口。"
    elif support > 0:
        base["conclusion"] = (
            f"需求 {talk_str(need)}，已有支持覆盖了 {_pct(support, need)}（{talk_str(support)}），"
            f"还差 {item['gap_talk_yuan']}。"
        )
    else:
        base["conclusion"] = f"需求 {talk_str(need)}，目前没有可计入的支持，缺口就是全部的 {item['gap_talk_yuan']}。"
    return base


def build_report(norm: dict, evaluated: dict, compare: list, sensitivity: dict,
                 crosscheck: list) -> dict:
    household = norm["household"]
    assumptions = norm["assumptions"]

    def money(field: dict) -> str:
        if field["status"] == "confirmed_absent":
            return "确认没有"
        if field["status"] == "unknown":
            return "待核实"
        return talk_str(field["yuan"])

    profile = {
        "members": [
            {
                "label": m["label"],
                "age": m["age"],
                "income": money(m["annual_income"]),
                "life_cover": money(m["life"]),
                "critical_cover": money(m["critical"]),
            }
            for m in norm["members"]
        ],
        "living_expense": money(household["living_expense"]),
        "mortgage_balance": money(household["mortgage_balance"]),
        "liquid_assets": money(household["liquid_assets"]),
    }
    death = [_scenario(item, "death") for item in evaluated["death"]]
    critical = [_scenario(item, "critical") for item in evaluated["critical"]]
    ratio_pct = (assumptions["consumption_ratio"] * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    assumption_lines = [
        f"家庭日常支出按 {assumptions['living_years']} 年准备，身故成员本人消费占日常支出的 {ratio_pct}% 先扣掉，其余靠其他成员收入和这笔准备金。",
        f"子女教育准备到 {assumptions['education_end_age']} 岁；已经包含在日常支出里的教育费不重复计算。",
        "房贷只算本金，不和月供重复计算；日常支出里含月供的，先扣掉年供再算本金。",
        f"重疾按治疗储备 {talk_str(assumptions['ci_treatment_reserve_yuan'])} 加 {assumptions['ci_income_years']} 年个人收入估算，不抵扣寿险、医疗和意外保障。",
        "已有保障只有覆盖到情景期限才计入；期限不够或没核实的，不计入，也不当成 0。",
        "金额没有折现，也没有计入通货膨胀；数字是参考缺口，不是必须买到的保额。以上假设都可以按客户情况调整后重算。",
    ]
    not_counted = [
        "医疗和意外只核对责任是否齐全，本次不计算保额缺口。",
        "失能（长期不能工作）的收入损失没有单独计算。",
        "赡养父母、社保遗属待遇、年金和已交保费没有计入抵扣。",
        "身故一次性费用目前按 " + talk_str(assumptions["final_expense_yuan"]) + " 计，需要时可以改。",
    ]
    balance = _balance_sheet(norm)
    cashflow = _cashflow(norm)
    matrix = _coverage_matrix(norm, evaluated, death, critical)
    timeline = _timeline(norm, assumptions)
    actions = _action_plan(death, critical, matrix, balance, cashflow)
    return {
        "profile": profile,
        "balance_sheet": balance,
        "cashflow": cashflow,
        "coverage_matrix": matrix,
        "timeline": timeline,
        "action_plan": actions,
        "meeting_guide": _meeting_guide(death, critical, cashflow, actions),
        "objections": _objections(cashflow),
        "follow_up": _follow_up(timeline),
        "death": death,
        "critical": critical,
        "crosscheck": crosscheck,
        "assumptions": assumption_lines,
        "sensitivity": sensitivity,
        "not_counted": not_counted,
        "next_steps": _next_steps(death, critical, evaluated),
    }


def _known(field: dict) -> Decimal | None:
    if field["status"] == "confirmed_absent":
        return Decimal(0)
    if field["status"] in ("confirmed", "stated_pending") and field.get("yuan") is not None:
        return _d(field["yuan"])
    return None


def _talk_or_pending(value: Decimal | None) -> str:
    return "待核实" if value is None else talk_str(value)


def _balance_sheet(norm: dict) -> dict:
    household = norm["household"]
    liquid = _known(household["liquid_assets"])
    earmarked = _known(household["liquid_earmarked"])
    mortgage = _known(household["mortgage_balance"])
    other_debt = _known(household["other_debt"])
    living = _known(household["living_expense"])
    income = sum((_known(m["annual_income"]) or Decimal(0)) for m in norm["members"]
                 if m["role"] != "child" and _known(m["annual_income"]) is not None)
    debts = None if mortgage is None or other_debt is None else mortgage + other_debt
    net_liquid = None if liquid is None or debts is None else liquid - debts
    emergency = None
    if liquid is not None and living:
        emergency = (liquid / (living / 12)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    debt_ratio = None
    if debts is not None and income:
        debt_ratio = (debts / income).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return {
        "rows": [
            {"label": "可变现资产（存款等）", "talk": _talk_or_pending(liquid),
             "note": "能较快动用的钱；房产市值这次没有采集，不计入净资产。"},
            {"label": "其中已指定用于教育", "talk": _talk_or_pending(earmarked),
             "note": "这部分已专款专用，不重复抵扣其他责任。"},
            {"label": "房贷本金", "talk": _talk_or_pending(mortgage), "note": "只算本金余额。"},
            {"label": "其他负债本金", "talk": _talk_or_pending(other_debt), "note": "车贷、消费贷等借款本金。"},
            {"label": "可变现资产减负债", "talk": _talk_or_pending(net_liquid),
             "note": "不是家庭净资产：房子等不易变现资产没有算进来。"},
        ],
        "emergency_months": None if emergency is None else f"{emergency}个月",
        "emergency_note": (
            "应急金还没核实，先确认能动用的存款有多少。" if emergency is None
            else f"可变现资产约够 {emergency} 个月家庭日常支出；一般先留 3–6 个月再谈长期配置。"
        ),
        "debt_to_income": None if debt_ratio is None else f"{debt_ratio}倍",
        "debt_note": (
            "负债或收入还没核实，算不出负债收入比。" if debt_ratio is None
            else f"负债本金约是家庭年收入的 {debt_ratio} 倍；倍数越高，主要收入中断时越先要保住还款能力。"
        ),
    }


def _cashflow(norm: dict) -> dict:
    household = norm["household"]
    incomes = [_known(m["annual_income"]) for m in norm["members"] if m["role"] != "child"]
    income = sum(v for v in incomes if v is not None) if incomes and all(v is not None for v in incomes) else None
    living = _known(household["living_expense"])
    monthly = _known(household["mortgage_payment_monthly"])
    mortgage_annual = None
    if monthly is not None:
        mortgage_annual = Decimal(0) if household["living_includes_mortgage_payment"] == "yes" else monthly * 12
    surplus = None
    if income is not None and living is not None and mortgage_annual is not None:
        surplus = income - living - mortgage_annual
    savings_rate = None
    if surplus is not None and income:
        savings_rate = _pct(surplus, income)
    budget10 = None if income is None else income * Decimal("0.10")
    budget15 = None if income is None else income * Decimal("0.15")
    return {
        "income_talk": _talk_or_pending(income),
        "living_talk": _talk_or_pending(living),
        "mortgage_annual_talk": _talk_or_pending(mortgage_annual),
        "surplus_talk": _talk_or_pending(surplus),
        "savings_rate": savings_rate,
        "premium_budget_10": _talk_or_pending(budget10),
        "premium_budget_15": _talk_or_pending(budget15),
        "note": (
            "收入或支出还没核实，保费预算先不算，核实后再定。" if budget10 is None
            else f"保费预算常用口径是家庭年收入的 10% 左右（约 {talk_str(budget10)}/年），"
                 f"结余宽裕时可到 15%（约 {talk_str(budget15)}/年）。这是讨论预算的锚，不是必须花满；"
                 "已有保单年交保费这次没有采集，定预算前先把存量保费加上。"
        ),
        "surplus_note": (
            "现金流还没核实完整，先确认收入、日常支出和房贷月供。" if surplus is None
            else f"按已填数字，年结余约 {talk_str(surplus)}"
                 + (f"，储蓄率约 {savings_rate}。" if savings_rate else "。")
                 + "结余为负或很薄时，先保主要收入和医疗责任，额度分步补。"
        ),
    }


def _check_summary(person: dict) -> dict:
    confirmed = [row["label"] for row in person["items"] if row["status"] == "confirmed"]
    absent = [row["label"] for row in person["items"] if row["status"] == "confirmed_absent"]
    pending = [row["label"] for row in person["items"] if row["status"] in ("unknown", "stated_pending")]
    parts = []
    if confirmed:
        parts.append("已确认：" + "、".join(confirmed))
    if absent:
        parts.append("确认没有：" + "、".join(absent))
    if pending:
        parts.append("待核实：" + "、".join(pending))
    return {"confirmed": len(confirmed), "total": len(person["items"]),
            "absent": absent, "pending": pending, "text": "；".join(parts) or "待核实"}


def _coverage_matrix(norm: dict, evaluated: dict, death: list, critical: list) -> list[dict]:
    death_by = {row["member_id"]: row for row in death}
    critical_by = {row["member_id"]: row for row in critical}
    medical_by = {row["member_id"]: row for row in evaluated["medical"]["members"]}
    accident_by = {row["member_id"]: row for row in evaluated["accident"]["members"]}
    rows = []
    for member in norm["members"]:
        d = death_by.get(member["id"], {})
        c = critical_by.get(member["id"], {})
        med = _check_summary(medical_by[member["id"]])
        acc = _check_summary(accident_by[member["id"]])
        rows.append({
            "label": member["label"],
            "role": member["role"],
            "life_gap": d.get("gap_talk_yuan") or d.get("display") or "待核实",
            "critical_gap": c.get("gap_talk_yuan") or c.get("display") or "待核实",
            "medical": med,
            "accident": acc,
            "disability": "未单独测算：长期不能工作的收入损失这次没算，先核对已有保障里有没有失能相关责任。",
        })
    return rows


def _timeline(norm: dict, assumptions: dict) -> list[dict]:
    events = [{"years": 0, "when": "现在", "title": "按今天的家庭情况测算",
               "detail": "缺口是「今天出事」的口径；收入、房贷和孩子年龄变了，缺口就变。"}]
    for member in norm["members"]:
        age = member["age"]
        if age is None:
            continue
        if member["role"] == "child":
            years = assumptions["education_end_age"] - age
            if years > 0:
                events.append({"years": years, "when": f"{years}年后",
                               "title": f"{member['label']}到 {assumptions['education_end_age']} 岁",
                               "detail": "教育准备基本完成，身故需求里的教育部分随之下降，适合复核额度。"})
        else:
            years = 60 - age
            if years > 0:
                events.append({"years": years, "when": f"{years}年后",
                               "title": f"{member['label']}到 60 岁",
                               "detail": "接近退休，收入责任下降，保障重点从保收入转向医疗和养老现金流。"})
        for key, label in (("life", "身故保障"), ("critical", "重疾保障")):
            term = member[key].get("term") or {}
            end_age = term.get("end_age")
            if end_age and end_age > age:
                events.append({"years": end_age - age, "when": f"{end_age - age}年后",
                               "title": f"{member['label']}已有{label}到 {end_age} 岁止期",
                               "detail": "止期之后这份保障不再抵扣缺口，提前一年年检要不要续上或换成长期限。"})
    events.append({"years": assumptions["living_years"], "when": f"{assumptions['living_years']}年后",
                   "title": "本次日常支出准备期结束",
                   "detail": "报告按这个年数准备日常支出；家庭想保更久，把年数调大重算。"})
    seen = set()
    unique = []
    for event in sorted(events, key=lambda row: row["years"]):
        key = (event["years"], event["title"])
        if key not in seen:
            seen.add(key)
            unique.append(event)
    return unique


def _gap_value(row: dict) -> Decimal:
    text = row.get("gap_talk_yuan") or ""
    return _d(text.replace("万元", "")) if text.endswith("万元") else Decimal(0)


def _action_plan(death: list, critical: list, matrix: list, balance: dict, cashflow: dict) -> list[dict]:
    actions = []
    death_gaps = sorted([r for r in death if _gap_value(r) > 0], key=_gap_value, reverse=True)
    critical_gaps = sorted([r for r in critical if _gap_value(r) > 0], key=_gap_value, reverse=True)
    for row in death_gaps:
        actions.append({"priority": len(actions) + 1, "title": f"先补{row['label']}身故缺口",
                        "amount": row["gap_talk_yuan"],
                        "detail": "定期寿险额度思路参照缺口与三口径中位数，分步补齐；预算紧时先覆盖房贷和 3–5 年生活费。"})
    for row in critical_gaps:
        actions.append({"priority": len(actions) + 1, "title": f"补{row['label']}重疾缺口",
                        "amount": row["gap_talk_yuan"],
                        "detail": "重疾额度按治疗储备加收入补偿年数讨论，不和寿险、医疗重复抵扣。"})
    for row in matrix:
        if row["medical"]["absent"] or row["medical"]["pending"]:
            actions.append({"priority": len(actions) + 1, "title": f"核对{row['label']}医疗责任",
                            "amount": "先核对",
                            "detail": row["medical"]["text"] + "。医疗先齐全、再谈额度，免赔额和社保外费用要讲清。"})
        if row["accident"]["absent"] or row["accident"]["pending"]:
            actions.append({"priority": len(actions) + 1, "title": f"核对{row['label']}意外责任",
                            "amount": "先核对",
                            "detail": row["accident"]["text"] + "。意外身故、伤残、医疗三项分开看，别只看一个总数。"})
    if balance["emergency_months"] and Decimal(balance["emergency_months"].replace("个月", "")) < 3:
        actions.append({"priority": len(actions) + 1, "title": "先留应急金",
                        "amount": "3–6个月支出",
                        "detail": balance["emergency_note"] + "应急金不足时，长期保费承诺要更保守。"})
    actions.append({"priority": len(actions) + 1, "title": "定保费预算再选产品",
                    "amount": cashflow["premium_budget_10"],
                    "detail": cashflow["note"]})
    actions.append({"priority": len(actions) + 1, "title": "约定年检",
                    "amount": "每年一次",
                    "detail": "收入、房贷、孩子入学、保障止期变化时复核；年检先看缺口变没变，再谈加保。"})
    return actions[:10]


def _meeting_guide(death: list, critical: list, cashflow: dict, actions: list) -> list[dict]:
    biggest = max(death + critical, key=_gap_value, default=None)
    opening = "先确认家庭情况对不对：成员、收入、支出、房贷和已有保障，数字错了后面都白算。"
    if biggest and _gap_value(biggest) > 0:
        kind = "身故" if biggest in death else "重疾"
        opening = (f"先讲最大的一个数：{biggest['label']}{kind}缺口 {biggest['gap_talk_yuan']}，"
                   "再拆它由哪几项构成、已有支持覆盖了多少。")
    return [
        {"step": "开场对齐", "talk": opening},
        {"step": "拆需求", "talk": "按房贷、教育、日常支出逐项讲，每项问一句「这个数字和你们家情况对得上吗」，当场改假设重算。"},
        {"step": "看已有", "talk": "已有保单先审计再谈新增：保了什么、保到几岁、受益人写的是谁；不要先退保。"},
        {"step": "定预算", "talk": f"保费预算先锚在年收入 10% 左右（约 {cashflow['premium_budget_10']}/年），预算内按行动清单顺序分步补，不必一次补满。"},
        {"step": "确认下一步", "talk": "当场确认三件事：先补哪一项、预算上限多少、哪天看具体方案；没核实的数字列成待办，不猜。"},
    ]


def _objections(cashflow: dict) -> list[dict]:
    return [
        {"q": "太贵了，保费压力大",
         "a": f"先把预算锚说清：常用口径约年收入 10%（约 {cashflow['premium_budget_10']}/年）。预算内先保主要收入和医疗，额度分步补，缺口不用一次补满。"},
        {"q": "已经有社保了，还需要吗",
         "a": "社保解决基础医疗和养老的一部分，这份报告算的是收入中断后房贷、教育和日常支出谁来付。两笔账分开看，社保待遇这次没有计入抵扣，核实后可以再算。"},
        {"q": "我再想想，过两年再说",
         "a": "可以分步，但先把待核实数字和保障止期确认下来；年龄和健康状况变化会影响以后能不能买、多少钱。约定一个复核日期，比无限期搁置好。"},
        {"q": "先给孩子买，大人以后再说",
         "a": "孩子的保障靠大人的收入供养。先保主要收入来源，孩子医疗责任核对齐全，教育金用储蓄和保障分开规划。"},
        {"q": "以前买过保险了，应该够了",
         "a": "先审计存量：保额多少、保到几岁、责任齐不齐、受益人对不对。报告里的已有支持就是按这个口径抵扣的，不够的部分才是缺口。"},
    ]


def _follow_up(timeline: list) -> list[str]:
    lines = ["每年年检一次：收入、支出、房贷余额、已有保障止期逐项更新，缺口重算后再谈调整。"]
    for event in timeline:
        if event["years"] > 0:
            lines.append(f"{event['when']}（{event['title']}）提前复核：{event['detail']}")
    lines.append("家庭变化随时复核：生娃、换工作、买房、父母赡养变化、已有保单到期或理赔后。")
    lines.append("转介绍时机：年检讲清缺口变化后，请客户想一位同样有房贷或孩子的朋友，先做免费测算再谈方案。")
    return lines


def _next_steps(death: list, critical: list, evaluated: dict) -> list[str]:
    steps = []
    gaps = [s for s in death + critical if s["gap_talk_yuan"] and s["gap_talk_yuan"] != "0万元"]
    if gaps:
        biggest = max(gaps, key=lambda s: _d(s["need_talk"].replace("万元", "")) if s["need_talk"] else Decimal(0))
        steps.append(
            "先补最大的缺口：按当前假设，先讨论定期寿险和重疾险这两类保障的额度思路，"
            "额度参照上面的缺口和三种口径对照，不必一次补满，可以分步。"
        )
        steps.append("预算有限时先保主要收入来源，再保配偶；医疗责任先核对齐全，再谈额度。")
    else:
        steps.append("按当前假设主要情景没有缺口，下一步是核对医疗和意外责任是否齐全，并定期复核假设。")
    pending_check = any(
        row["status"] in ("unknown", "stated_pending")
        for block in (evaluated["medical"], evaluated["accident"])
        for person in block["members"] for row in person["items"]
    )
    if pending_check:
        steps.append("医疗和意外还有没核对完的责任，先逐项确认，再决定要不要补充。")
    steps.append("已有保单不要先退保：先核对责任、等待期和现金价值，新保障生效后再决定旧的去留。")
    steps.append("面谈时逐项确认：收入、支出、房贷和已有保障的数字对不对，保障年数和教育准备到几岁是否符合这个家庭的想法。")
    return steps


def report_lines(report: dict) -> list[str]:
    """给 PDF 明细页的纯文本版，与网页同一份结构。"""
    lines = ["报告解读："]
    for scenario in report["death"] + report["critical"]:
        kind = "身故" if scenario["kind"] == "death" else "重疾"
        lines.append(f"{scenario['label']} · {kind}情景：{scenario['conclusion']}")
        for item in scenario["need_items"]:
            lines.append(f"  需求 · {item['label']} {item['talk']}（占需求 {item['share']}）。{item['note']}")
        for item in scenario["support_items"]:
            lines.append(f"  支持 · {item['label']} {item['talk']}。{item['note']}")
    if report["crosscheck"]:
        lines.append("三种口径对照（身故，均为扣除已有身故保障后的缺口）：")
        for row in report["crosscheck"]:
            lines.append(
                f"  {row['label']}：双十原则 {row['double_ten']}；生命价值法 {row['human_life']}；"
                f"遗属需求法（本报告口径）{row['survivor']}；三者中位数 {row['median']}。"
            )
        lines.append("三种口径差多少，来自假设不同，不是算错。选哪一档由经纪人和客户一起定。")
    lines.append("测算假设：")
    lines.extend(f"  {line}" for line in report["assumptions"])
    lines.append("假设变了，缺口怎么变：")
    for row in report["sensitivity"].get("rows", []):
        lines.append(f"  {row['label']}：{row['detail']}")
    lines.append("这次没有计入的：")
    lines.extend(f"  {line}" for line in report["not_counted"])
    lines.append("结论与下一步：")
    lines.extend(f"  {index}. {line}" for index, line in enumerate(report["next_steps"], start=1))
    balance = report.get("balance_sheet") or {}
    if balance:
        lines.append("家庭资产负债概览：")
        for row in balance["rows"]:
            lines.append(f"  {row['label']} {row['talk']}。{row['note']}")
        lines.append(f"  {balance['emergency_note']}")
        lines.append(f"  {balance['debt_note']}")
    cashflow = report.get("cashflow") or {}
    if cashflow:
        lines.append("现金流与保费预算：")
        lines.append(f"  家庭年收入 {cashflow['income_talk']}，年日常支出 {cashflow['living_talk']}，"
                     f"房贷年供 {cashflow['mortgage_annual_talk']}，年结余 {cashflow['surplus_talk']}。")
        lines.append(f"  {cashflow['surplus_note']}")
        lines.append(f"  {cashflow['note']}")
    if report.get("coverage_matrix"):
        lines.append("分险种缺口矩阵：")
        for row in report["coverage_matrix"]:
            lines.append(f"  {row['label']}：寿险缺口 {row['life_gap']}；重疾缺口 {row['critical_gap']}；"
                         f"医疗 {row['medical']['text']}；意外 {row['accident']['text']}；失能 {row['disability']}")
    if report.get("timeline"):
        lines.append("时间轴：")
        for event in report["timeline"]:
            lines.append(f"  {event['when']} · {event['title']}。{event['detail']}")
    if report.get("action_plan"):
        lines.append("优先级行动清单：")
        for row in report["action_plan"]:
            lines.append(f"  {row['priority']}. {row['title']}（{row['amount']}）。{row['detail']}")
    if report.get("meeting_guide"):
        lines.append("面谈提纲（经纪人用）：")
        for row in report["meeting_guide"]:
            lines.append(f"  {row['step']}：{row['talk']}")
    if report.get("objections"):
        lines.append("常见异议应答（经纪人用）：")
        for row in report["objections"]:
            lines.append(f"  客户说「{row['q']}」——{row['a']}")
    if report.get("follow_up"):
        lines.append("年检与跟进：")
        lines.extend(f"  {line}" for line in report["follow_up"])
    lines.append("合规说明：本报告是需求分析辅助，不构成投保建议，不推荐具体产品，不承诺收益；"
                 "最终方案由持牌经纪人结合客户情况判断。客户与经纪人确认后在签字页留痕。")
    return lines
