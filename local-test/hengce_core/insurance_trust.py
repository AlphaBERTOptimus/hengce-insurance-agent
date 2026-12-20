"""保险金信托模块：知识问答 + 场景模拟报告 + 保司×信托对照表（纯标准库）。

边界（与知全口径一致）：
- 只做知识整理与场景模拟，不推荐信托公司、不代办设立、不构成投保建议。
- 对照表每条标公开来源 URL 与查证日期；查不到的门槛明示「待核实」，不编造。
- 模拟数字同源可复算：报告 HTML 与返回 dict 共用同一份 schedule；
  缺参数明示「未计入」，不猜测填充（费用未给就不计费用，受益人比例未给就不拆分）。
- 全部对外文本（answer / report_html）过 consumer_review.review 后才返回，
  返回修订稿与 review_findings，并带 ai_label。
"""
from __future__ import annotations

import html
import re
from typing import Optional

from .consumer_review import AI_LABEL, review

CHECKED_DATE = "2026-12-21"
DISCLAIMER = ("本内容只做保险金信托知识整理与场景模拟，不推荐信托公司，"
              "不代办设立，不构成投保建议；具体门槛、费用与分配规则以保险公司、"
              "信托公司当期公开口径和信托合同原文为准。")

# ---------------------------------------------------------------------------
# 保司 × 信托对照表（首批头部）
# threshold_verified=True 表示门槛有公开来源直接支持；False 表示现行门槛待核实，
# threshold_text 只写已查证的合作事实或历史口径并注明，不把历史/行业口径当现行门槛。
# ---------------------------------------------------------------------------
COMPARISON_TABLE: tuple[dict, ...] = (
    {
        "insurer": "中信保诚人寿",
        "trust_partner": "中信信托",
        "cooperation": "2014年5月联合推出中国大陆首款保险金信托「传家」系列",
        "threshold_text": "现行门槛待核实（2018年公开报告曾载中信信托一般要求身故保额300万元以上、年金年交保费30万元以上，属历史口径，不作现行门槛）",
        "threshold_verified": False,
        "source_url": "https://promote.caixin.com/cxzt/china-insurance-trust-development-report.pdf",
        "source_name": "财新《中国保险金信托发展报告》",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "平安人寿",
        "trust_partner": "平安信托",
        "cooperation": "平安银行私人银行、平安信托、平安人寿协同推动保险金信托",
        "threshold_text": "设立门槛100万元（公开口径称以应交总保费或基本保险金额计算）",
        "threshold_verified": True,
        "source_url": "https://www.pingan.cn/zh/common/cn_news/1479794124732.shtml",
        "source_name": "中国平安官网新闻通稿《平安信托推出保险金信托服务》",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "招商信诺人寿",
        "trust_partner": "待核实（公开报道未列明现行合作信托公司全名单）",
        "cooperation": "2015年布局保险金信托，2023年5月推出「家庭保险金信托」",
        "threshold_text": "设立门槛100万元总保费/基本保额（2023年5月由500万元下调）",
        "threshold_verified": True,
        "source_url": "https://www.news.cn/money/20250509/3a827bc36e97468c947ff7cacc9645a6/c.html",
        "source_name": "新华网《招商信诺的十年坚守：保险金信托的中国式创新之路》",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "泰康人寿",
        "trust_partner": "国投泰康信托（公开理赔案例中受益人变更为该信托公司）；另有与五矿信托的养老类保险金信托公开报道，合作名单不止一家",
        "cooperation": "开展保险金信托，合作信托公司数量由最初3家扩展至20家以上（公开报道口径）",
        "threshold_text": "泰康人寿现行设立门槛待核实（行业公开报道的100万元起步为行业口径，不作该公司门槛）",
        "threshold_verified": False,
        "source_url": "http://www.360elib.com:2027/detail.aspx?NewsId=23704718&NewsCode=NC343&OrgId=001",
        "source_name": "公开报道转载《保险金信托规模持续刷新纪录》",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "友邦人寿",
        "trust_partner": "上海国际信托（上海信托）",
        "cooperation": "2018年签署合作协议、首单项目成立；其后公开报道深度合作养老传承综合解决方案",
        "threshold_text": "现行门槛待核实",
        "threshold_verified": False,
        "source_url": "http://dianzibao.cb.com.cn/images/2023-02/27/11/2493B07B.pdf",
        "source_name": "《中国经营报》2023-02-27保险金信托业务布局表",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "中国人寿",
        "trust_partner": "中信信托",
        "cooperation": "2021年12月中国人寿、广发银行联合中信信托提供「保险+信托」服务（银寿信协同）",
        "threshold_text": "现行门槛待核实",
        "threshold_verified": False,
        "source_url": "http://dianzibao.cb.com.cn/images/2023-02/27/11/2493B07B.pdf",
        "source_name": "《中国经营报》2023-02-27保险金信托业务布局表",
        "checked_date": CHECKED_DATE,
    },
    {
        "insurer": "太保寿险",
        "trust_partner": "上海信托",
        "cooperation": "2020年11月与上海信托签约对接信托服务合作协议",
        "threshold_text": "现行门槛待核实",
        "threshold_verified": False,
        "source_url": "http://dianzibao.cb.com.cn/images/2023-02/27/11/2493B07B.pdf",
        "source_name": "《中国经营报》2023-02-27保险金信托业务布局表",
        "checked_date": CHECKED_DATE,
    },
)


def comparison_table() -> list[dict]:
    """返回对照表副本（调用方改动不污染模块数据）。"""
    return [dict(row) for row in COMPARISON_TABLE]


def _table_text() -> str:
    lines = ["保司×信托对照表（首批头部，查证日期 " + CHECKED_DATE + "）："]
    for row in COMPARISON_TABLE:
        lines.append(
            f"- {row['insurer']} × {row['trust_partner']}：{row['cooperation']}；"
            f"门槛：{row['threshold_text']}；来源：{row['source_name']} {row['source_url']}；"
            f"查证日期：{row['checked_date']}。")
    lines.append("门槛会随机构当期政策调整，办理前请向保险公司与信托公司核对当期口径。")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 知识问答
# ---------------------------------------------------------------------------
_KNOWLEDGE: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("definition", ("什么是保险金信托", "保险金信托是什么", "定义", "概念"),
     "保险金信托是投保人（委托人）以人寿保险合同权益（如身故保险金请求权、"
     "生存金领取权益等，具体以信托合同约定为准）作为信托财产设立的信托。"
     "保险给付发生时，保险公司按约定把保险金交付信托公司，信托公司再按信托合同"
     "约定的时间、条件和比例管理、分配给信托受益人。它解决的是保险金到账之后"
     "「分给谁、何时分、按什么条件分」的问题，保险合同本身的保障责任不变。"),
    ("threshold", ("门槛", "多少钱能做", "多少保费", "多少保额", "起步", "最低"),
     "保险金信托没有法律法规统一规定的设立门槛，门槛由各信托公司按管理成本和"
     "当期政策设定，通常以总保费或基本保额（身故保额）计算。公开口径中，"
     "平安保险金信托设立门槛为100万元，招商信诺2023年5月起为100万元总保费/"
     "基本保额；其他机构的现行门槛见对照表，标「待核实」的不要按行业口径推定，"
     "办理前向保险公司与信托公司核对当期数字。保费可分期交纳时，达到门槛看的是"
     "总保费或保额口径，不等于要一次交清同等现金，具体口径以机构当期规则为准。"),
    ("vs_family_trust", ("家族信托区别", "和家族信托", "与家族信托", "区别", "不同"),
     "与家族信托的主要区别有四点。一是信托财产：家族信托装入的是现金、股权、"
     "不动产等既有财产，保险金信托主要装入保险合同权益，保险金到账后才形成"
     "可分配资金（另行装入现金的模式除外）。二是门槛：监管口径下家族信托财产"
     "金额或价值不低于1000万元，保险金信托门槛由机构设定，公开口径多在100万元"
     "量级（以总保费或保额计）。三是受益人：家族信托受益人应包括委托人在内的"
     "家庭成员且委托人不得为唯一受益人，保险金信托不受该条约束，安排空间较大，"
     "仍须符合信托合同与机构规则。四是生效节奏：家族信托设立后即可按约分配，"
     "保险金信托在保险给付前主要是架构安排，给付后才进入分配阶段。"),
    ("isolation", ("隔离", "债务", "离婚", "强制执行", "破产", "债权人"),
     "隔离原理来自信托财产独立性：《信托法》规定信托财产与委托人未设立信托的"
     "其他财产相区别、与受托人的固有财产相区别，除法定情形外对信托财产不得"
     "强制执行。法定例外包括设立前债权人已对该财产享有优先受偿权利、受托人"
     "处理信托事务所生债务、信托财产本身应担负的税款等。边界也要说清：以逃避"
     "债务为目的设立、损害债权人利益的信托存在被撤销的风险；保险金信托1.0模式下"
     "投保人通常仍持有保单的退保、变更等权利，保单现金价值层面的隔离程度与"
     "保险金进入信托之后不同，不能把隔离理解为对一切司法执行的豁免。具体个案"
     "涉及债务、婚姻财产时应咨询律师，本模块不做个案法律判断。"),
    ("process", ("流程", "怎么设立", "如何设立", "办理", "步骤", "手续"),
     "设立流程一般分五步。第一步确认保单可对接：险种多为终身寿险、年金保险等，"
     "且总保费或保额达到合作信托公司的当期门槛。第二步选定合作信托公司并做"
     "委托人身份与资金来源等合规核验。第三步签订信托合同，写明受益人、分配"
     "时间与条件、信托期限、费用和变更规则。第四步办理保险受益人变更或权益"
     "安排，把信托公司列为保险金受益人（具体方式以保险公司与信托公司规则为准）。"
     "第五步保险给付发生后，保险公司把保险金交付信托专户，信托公司按合同分配。"
     "本模块只讲流程，不代办设立。"),
    ("beneficiaries", ("受益人", "分给谁", "分配安排", "未成年", "子女", "条件分配"),
     "受益人安排写在信托合同里，可按时间（如分期、到达约定年龄）、按事件"
     "（如升学、婚嫁、养老入住）、按条件（如完成约定事项后给付）组合设计，"
     "也可约定多名受益人的比例与顺位、受益人先于分配期身故时的承接安排。"
     "未成年子女场景常用分期给付避免一笔资金一次到账后失去约束；养老场景可约定"
     "由信托按期支付生活费或机构费用。分配条件须可核验、写得明确，模糊表述会"
     "增加执行争议；受益人范围与变更规则以信托合同和机构当期规则为准。"),
    ("fees", ("费用", "收费", "设立费", "管理费", "托管费", "多少钱"),
     "费用一般由三部分构成：设立费（签约时一次性收取，部分机构在活动期或达到"
     "规模时减免）、信托报酬或管理费（多按信托财产规模的一定比例按年计收）、"
     "托管等第三方费用；条款变更等事项可能另行收费。各家费率与减免条件差异较大，"
     "且随当期政策调整，本模块未查证到统一现行费率，标待核实，不报具体数字；"
     "签约前应索取信托合同费用条款逐项核对，并把费用计入长期分配测算，"
     "本模块的场景模拟支持传入设立费与年费率后同源复算。"),
    ("modes", ("1.0", "2.0", "3.0", "模式", "家庭保单"),
     "行业常用1.0、2.0、3.0区分模式，但各机构定义不完全一致，大致为：1.0是"
     "单张保单的保险金请求权装入信托，投保人仍持有保单权利；2.0在保险权益之外"
     "再装入现金等生前资产，生前即可按约分配，门槛通常更高；3.0多指家庭保单"
     "整合或信托作为投保人的安排，多张保单、多名被保险人统筹到同一信托架构，"
     "隔离与统筹程度不同。模式名称是行业说法不是法定分类，判断时看信托财产"
     "范围、投保人是谁、分配何时启动这三项合同事实。"),
    ("change_revoke", ("变更", "撤销", "解除", "改受益人", "退出", "终止"),
     "变更与终止规则以信托合同为准：合同通常约定委托人保留的变更权利范围"
     "（如调整受益人、分配比例）、变更次数与费用，以及信托终止条件"
     "（如期限届满、信托目的实现或不能实现、合同约定情形）。保险金尚未进入信托前"
     "解除安排与进入之后终止信托，涉及的保险受益人恢复、财产归属处理不同，"
     "须按保险公司与信托公司的当期规则办理；不可撤销安排一经设立约束较强，"
     "签约前应逐条确认。个案能否变更待核实，本模块不做个案判断。"),
    ("tax", ("税", "税务", "遗产税", "避税"),
     "税务问题本模块标待核实：保险金信托涉及的所得税、未来税制变化等没有可直接"
     "套用到个案的统一结论，本模块不做避税筹划，也不承诺税务效果。涉及大额保单、"
     "跨境身份或企业资产时，应咨询税务与法律专业人士，并以届时有效的法律法规为准。"),
    ("risks", ("风险", "缺点", "注意", "坑", "适合", "要不要做"),
     "注意事项有五点。一是门槛与费用随机构政策变化，签约前核对当期口径。"
     "二是分配条件写不清会产生执行争议，条件须可核验。三是隔离有法定例外与"
     "撤销风险，不能理解为豁免一切执行。四是信托期限长，机构服务、费率与"
     "受益人情况变化都要靠合同预留变更机制。五是保险金进入信托后由信托公司"
     "管理运用，运用方式与风险等级写在合同里，应确认与家庭目标一致。"
     "是否设立取决于家庭的分配与传承安排需求，本模块只列事实，不做设立结论。"),
)

_REFUSAL_MARKERS = ("推荐信托公司", "推荐一家信托", "选哪家信托", "代办", "帮我设立",
                    "帮我办信托", "股权装进", "股权信托")


def _knowledge_answer(question: str) -> Optional[tuple[str, str]]:
    q = question or ""
    for topic, keywords, text in _KNOWLEDGE:
        if any(k in q for k in keywords):
            return topic, text
    return None


# ---------------------------------------------------------------------------
# 场景模拟
# ---------------------------------------------------------------------------
def _money(value: float) -> float:
    return round(float(value) + 0.0, 2)


def _fmt(value: float) -> str:
    return f"{value:,.2f}"


def _normalize_beneficiaries(beneficiaries) -> tuple[list[dict], Optional[str]]:
    """返回 ([{name, share|None}], 错误说明|None)。比例未给不猜，合计不为1不拆分。"""
    if beneficiaries is None:
        return [], None
    if isinstance(beneficiaries, int) and not isinstance(beneficiaries, bool):
        if beneficiaries <= 0:
            return [], "受益人数须为正整数"
        return [{"name": f"受益人{i + 1}", "share": None}
                for i in range(beneficiaries)], None
    if isinstance(beneficiaries, (list, tuple)):
        out = []
        for i, item in enumerate(beneficiaries):
            if isinstance(item, dict):
                name = str(item.get("name") or f"受益人{i + 1}")
                share = item.get("share")
            else:
                name, share = str(item), None
            if share is not None:
                try:
                    share = float(share)
                except (TypeError, ValueError):
                    return [], f"受益人「{name}」的比例不是数字"
                if share < 0 or share > 1:
                    return [], f"受益人「{name}」的比例须在0到1之间"
            out.append({"name": name, "share": share})
        shares = [b["share"] for b in out]
        if out and all(s is not None for s in shares):
            if abs(sum(shares) - 1.0) > 1e-9:
                return out, f"受益人比例合计为{sum(shares):.4f}，不等于1，未做归一化猜测"
        elif any(s is not None for s in shares):
            return out, "部分受益人未给比例，未做拆分猜测"
        return out, None
    return [], "beneficiaries 须为人数、姓名列表或含 name/share 的列表"


def simulate(amount=None, years=None, beneficiaries=None, *,
             setup_fee=None, annual_fee_rate=None) -> dict:
    """直接给付 vs 信托分期分配模拟。

    amount: 进入安排的保险金总额（元）；years: 信托分期年数（每年一期）。
    beneficiaries: 人数 / 姓名列表 / [{name, share}]；比例合计须为1才拆分。
    setup_fee / annual_fee_rate: 未传明示未计入，不猜费率。
    年费按每期期初信托余额计收，剩余余额在剩余期数内等额分配，末期结清；
    全部金额保留2位小数，末期做尾差调整，保证 分配+费用=amount 可复算。
    """
    missing: list[str] = []
    not_included: list[str] = []
    amt: Optional[float] = None
    yrs: Optional[int] = None
    try:
        amt = float(amount) if amount is not None else None
    except (TypeError, ValueError):
        amt = None
    if amt is None or amt <= 0:
        missing.append("amount（保险金总额，元）")
        amt = None
    try:
        yrs = int(years) if years is not None and float(years) == int(float(years)) else None
    except (TypeError, ValueError):
        yrs = None
    if yrs is None or yrs <= 0 or yrs > 100:
        missing.append("years（分期年数，1到100的整数）")
        yrs = None

    people, people_error = _normalize_beneficiaries(beneficiaries)
    shares_known = bool(people) and all(p["share"] is not None for p in people) \
        and people_error is None
    if not people:
        not_included.append("受益人拆分（未提供 beneficiaries）")
    elif not shares_known:
        not_included.append("受益人拆分（" + (people_error or "未提供比例") + "）")
    if setup_fee is None:
        not_included.append("信托设立费（未提供 setup_fee）")
    if annual_fee_rate is None:
        not_included.append("信托年费（未提供 annual_fee_rate）")

    if missing:
        text = ("场景模拟参数不完整，未生成数字结论。缺失：" + "、".join(missing) +
                "。未计入：" + ("、".join(not_included) if not_included else "无") +
                "。补齐参数后可复算，本模块不猜测填充。" + DISCLAIMER)
        result = review(text)
        return {"ok": False, "kind": "simulation", "missing": missing,
                "not_included": not_included, "schedule": [],
                "answer": result["revised"], "report_html": "",
                "ai_label": AI_LABEL, "review_findings": result["findings"]}

    fee_setup = _money(setup_fee) if setup_fee is not None else 0.0
    rate = float(annual_fee_rate) if annual_fee_rate is not None else 0.0
    if fee_setup < 0 or fee_setup >= amt or rate < 0 or rate >= 1:
        text = ("费用参数超出可测算范围（设立费须小于保险金总额、年费率须在0到1之间），"
                "未生成数字结论，不猜测修正。" + DISCLAIMER)
        result = review(text)
        return {"ok": False, "kind": "simulation", "missing": [],
                "not_included": not_included, "schedule": [],
                "answer": result["revised"], "report_html": "",
                "ai_label": AI_LABEL, "review_findings": result["findings"]}

    balance = _money(amt - fee_setup)
    schedule: list[dict] = []
    total_fee = 0.0
    total_payout = 0.0
    for year in range(1, yrs + 1):
        fee = _money(balance * rate)
        available = _money(balance - fee)
        remaining = yrs - year + 1
        payout = available if remaining == 1 else _money(available / remaining)
        balance = _money(available - payout)
        total_fee = _money(total_fee + fee)
        total_payout = _money(total_payout + payout)
        row = {"year": year, "fee": fee, "payout": payout,
               "balance_after": balance,
               "cumulative_payout": total_payout}
        if shares_known:
            splits, acc = [], 0.0
            for i, person in enumerate(people):
                part = (_money(payout - acc) if i == len(people) - 1
                        else _money(payout * person["share"]))
                acc = _money(acc + part)
                splits.append({"name": person["name"], "share": person["share"],
                               "amount": part})
            row["beneficiaries"] = splits
        schedule.append(row)

    direct = [{"name": p["name"], "share": p["share"],
               "amount": _money(amt * p["share"])} for p in people] if shares_known else []
    if direct:  # 尾差落到最后一位，保证合计等于 amount
        direct[-1]["amount"] = _money(amt - sum(d["amount"] for d in direct[:-1]))

    data = {
        "amount": _money(amt), "years": yrs,
        "setup_fee": fee_setup if setup_fee is not None else None,
        "annual_fee_rate": rate if annual_fee_rate is not None else None,
        "total_fee": total_fee, "total_payout": total_payout,
        "direct_lump_sum": _money(amt), "direct_beneficiaries": direct,
        "beneficiaries": people, "schedule": schedule,
        "not_included": not_included,
        "formula": ("每期年费=期初余额×年费率（未提供费率时未计入）；"
                    "每期分配=(期初余额-年费)÷剩余期数，末期结清余额；"
                    "分配合计+年费合计+设立费=保险金总额。"),
    }
    report_html = _simulation_html(data)
    result = review(report_html)
    summary = (f"保险金{_fmt(amt)}元：直接给付为一次性到账{_fmt(amt)}元；"
               f"信托分{yrs}年分配，分配合计{_fmt(total_payout)}元，"
               f"年费合计{_fmt(total_fee)}元"
               + (f"，设立费{_fmt(fee_setup)}元" if setup_fee is not None else "")
               + "。未计入：" + ("、".join(not_included) if not_included else "无")
               + "。" + DISCLAIMER)
    summary_result = review(summary)
    return {"ok": True, "kind": "simulation", "missing": [],
            "not_included": not_included, "data": data, "schedule": schedule,
            "answer": summary_result["revised"],
            "report_html": result["revised"], "ai_label": AI_LABEL,
            "review_findings": result["findings"] + summary_result["findings"]}


def _bar(label: str, value: float, maximum: float, color: str) -> str:
    width = 0.0 if maximum <= 0 else max(0.0, min(100.0, value / maximum * 100.0))
    return (f'<div style="margin:4px 0"><span style="display:inline-block;width:180px">'
            f'{html.escape(label)}</span>'
            f'<span style="display:inline-block;vertical-align:middle;width:55%;'
            f'background:#e8e8e8"><span style="display:block;height:14px;'
            f'width:{width:.2f}%;background:{color}"></span></span> '
            f'{_fmt(value)}元</div>')


def _simulation_html(data: dict) -> str:
    amt, yrs = data["amount"], data["years"]
    parts = [
        '<section style="font-family:sans-serif;line-height:1.6">',
        "<h2>保险金信托场景模拟：直接给付与信托分期分配对比</h2>",
        f"<p>保险金总额{_fmt(amt)}元，分期{yrs}年（每年一期）。"
        f"{html.escape(data['formula'])}</p>",
        "<h3>图解（条形长度按金额比例）</h3>",
        _bar("直接给付（一次性）", amt, amt, "#8a8a8a"),
    ]
    for row in data["schedule"]:
        parts.append(_bar(f"信托第{row['year']}年分配", row["payout"], amt, "#2e6f5e"))
    parts.append("<h3>逐年明细（与返回数据同源）</h3>")
    parts.append('<table border="1" cellspacing="0" cellpadding="4">'
                 "<tr><th>年</th><th>年费（元）</th><th>分配（元）</th>"
                 "<th>累计分配（元）</th><th>期末余额（元）</th></tr>")
    for row in data["schedule"]:
        parts.append(f"<tr><td>{row['year']}</td><td>{_fmt(row['fee'])}</td>"
                     f"<td>{_fmt(row['payout'])}</td>"
                     f"<td>{_fmt(row['cumulative_payout'])}</td>"
                     f"<td>{_fmt(row['balance_after'])}</td></tr>")
    parts.append("</table>")
    if data["direct_beneficiaries"]:
        parts.append("<h3>受益人拆分</h3><ul>")
        trust_totals = {p["name"]: 0.0 for p in data["beneficiaries"]}
        for row in data["schedule"]:
            for split in row.get("beneficiaries", []):
                trust_totals[split["name"]] = _money(
                    trust_totals[split["name"]] + split["amount"])
        for direct in data["direct_beneficiaries"]:
            parts.append(
                f"<li>{html.escape(direct['name'])}（比例{direct['share']:.2%}）："
                f"直接给付{_fmt(direct['amount'])}元；"
                f"信托分期合计{_fmt(trust_totals[direct['name']])}元。</li>")
        parts.append("</ul>")
    parts.append(f"<p>分配合计{_fmt(data['total_payout'])}元，年费合计"
                 f"{_fmt(data['total_fee'])}元"
                 + (f"，设立费{_fmt(data['setup_fee'])}元"
                    if data["setup_fee"] is not None else "")
                 + "。</p>")
    parts.append("<p>未计入：" + html.escape(
        "、".join(data["not_included"]) if data["not_included"] else "无") + "。</p>")
    parts.append(f"<p>{html.escape(DISCLAIMER)}</p>")
    parts.append(f"<p>{html.escape(AI_LABEL)}</p></section>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
_AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万|亿)?\s*元?")
_YEARS_RE = re.compile(r"(?:分| over\s*)?(\d+)\s*(?:年|期)")
_CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5}


def _parse_simulation(question: str):
    amount = None
    for m in _AMOUNT_RE.finditer(question):
        if m.group(2) or "元" in question[m.start():m.end()]:
            amount = float(m.group(1)) * {"万": 10000, "亿": 100000000}.get(m.group(2), 1)
            break
    years = None
    ym = _YEARS_RE.search(question)
    if ym:
        years = int(ym.group(1))
    beneficiaries = None
    bm = re.search(r"([一两二三四五\d]+)\s*(?:个)?(?:孩子|子女|受益人|人)", question)
    if bm:
        token = bm.group(1)
        beneficiaries = int(token) if token.isdigit() else _CN_NUM.get(token)
    return amount, years, beneficiaries


def answer(question: str) -> dict:
    """入口：返回 {kind, answer, report_html?, ai_label, review_findings, ...}。"""
    q = (question or "").strip()
    if any(marker in q for marker in _REFUSAL_MARKERS):
        text = ("这一项不在本模块范围内：不推荐信托公司，不代办设立，"
                "股权装入信托也不在此列。可提供的是保险金信托知识问答、"
                "保司×信托对照表（标来源与查证日期）和场景模拟报告。" + DISCLAIMER)
        result = review(text)
        return {"kind": "refusal", "answer": result["revised"],
                "ai_label": AI_LABEL, "review_findings": result["findings"]}

    if any(k in q for k in ("对照表", "哪些保险公司", "哪些保司", "合作的信托",
                            "合作信托", "哪家保险公司")):
        result = review(_table_text())
        return {"kind": "comparison_table", "answer": result["revised"],
                "table": comparison_table(), "ai_label": AI_LABEL,
                "review_findings": result["findings"]}

    if any(k in q for k in ("模拟", "演示", "分期分配", "直接给付", "对比一下")):
        amount, years, beneficiaries = _parse_simulation(q)
        sim = simulate(amount=amount, years=years, beneficiaries=beneficiaries)
        return {"kind": "simulation", "answer": sim["answer"],
                "report_html": sim["report_html"], "ok": sim["ok"],
                "missing": sim["missing"], "not_included": sim["not_included"],
                "data": sim.get("data"), "schedule": sim["schedule"],
                "ai_label": AI_LABEL, "review_findings": sim["review_findings"]}

    hit = _knowledge_answer(q)
    if hit:
        topic, text = hit
        result = review(text + DISCLAIMER)
        return {"kind": "knowledge", "topic": topic, "answer": result["revised"],
                "ai_label": AI_LABEL, "review_findings": result["findings"]}

    text = ("这个问题在本模块已查证的知识范围内答不了，标待核实，不猜测作答。"
            "可问的范围：保险金信托门槛、与家族信托区别、隔离原理、设立流程、"
            "受益人安排、费用构成、1.0/2.0/3.0模式、变更与终止、保司×信托对照表，"
            "或给出保险金总额与分期年数做场景模拟。" + DISCLAIMER)
    result = review(text)
    return {"kind": "unknown", "answer": result["revised"],
            "ai_label": AI_LABEL, "review_findings": result["findings"]}
