"""8–12 page family-plan PDF. Drafts are watermarked on every page."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

from .cjk_font import use_cjk_font

METHOD_TITLES = {
    "double_ten": "双十原则",
    "human_life": "生命价值法",
    "survivor": "遗属需求法",
}
KIND_TITLES = {
    "term_life": "定期寿险",
    "critical": "重疾险",
    "medical": "医疗险",
    "accident": "意外险",
}


def yuan_text(amount: int) -> str:
    amount = int(amount)
    if amount % 10_000 == 0:
        return f"{amount // 10_000} 万元"
    return f"{amount / 10_000:.2f} 万元"


class PlanPDF(FPDF):
    def __init__(self, draft: bool) -> None:
        super().__init__(format="A4")
        self.draft = draft
        use_cjk_font(self)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()

    def header(self) -> None:
        if self.draft:
            self.set_font("hei", size=28)
            self.set_text_color(214, 214, 214)
            with self.rotation(32, self.w / 2, self.h / 2):
                self.text(28, self.h / 2, "草稿，不得发给客户")
            self.set_text_color(20, 20, 20)
        self.set_font("hei", size=9)
        self.set_y(8)
        self.cell(0, 6, "衡策 · 家庭保障规划底稿    虚构演示    示例费率，非真实报价", align="L")
        self.ln(8)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("hei", size=8)
        self.set_text_color(90, 90, 90)
        mark = "草稿，不得发给客户" if self.draft else "顾问已确认底稿"
        self.cell(0, 6, f"{mark}    {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(20, 20, 20)


def _body(pdf: PlanPDF, text: str, size: int = 11) -> None:
    pdf.set_font("hei", size=size)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 6, text)


def _h1(pdf: PlanPDF, text: str) -> None:
    pdf.set_font("hei", size=16)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 9, text)
    pdf.ln(1)


def build_pdf(plan: dict, destination: Path) -> Path:
    if plan.get("market") == "hk":
        from .hk_pdf import build_hk_pdf

        return build_hk_pdf(plan, destination)
    draft = bool(plan["draft"])
    pdf = PlanPDF(draft=draft)
    profile = plan["profile"]
    gap = plan["gap"]
    allocation = plan["allocation"]

    pdf.add_page()
    _h1(pdf, "家庭保障规划底稿")
    _body(pdf, "本文件只给持牌中介顾问核对。它不是保险合同，也不是向客户直接发送的建议书。")
    _body(pdf, plan["label"])
    _body(pdf, "覆盖范围只含四类：定期寿险、重疾险、医疗险、意外险。不讨论基金和理财。")
    _body(pdf, " ".join(plan["statements"]))

    pdf.add_page()
    _h1(pdf, "一、家庭画像")
    _body(pdf, f"家庭年收入：{yuan_text(profile['household_income'])}")
    _body(pdf, f"房贷余额：{yuan_text(profile['mortgage'])}；其他负债：{yuan_text(profile.get('other_debt') or 0)}")
    _body(pdf, f"可变现资产：{yuan_text(profile.get('liquid_assets') or 0)}")
    _body(pdf, "成员（虚构角色，没有真实姓名）：")
    for member in profile["members"]:
        medical = "有" if member.get("existing_medical") else "无"
        _body(
            pdf,
            f"{member['role']}  {member['age']}岁 {member['gender']}  "
            f"个人年收入 {yuan_text(member.get('annual_income') or 0)}  "
            f"已有寿险 {yuan_text(member.get('existing_life') or 0)}  "
            f"重疾 {yuan_text(member.get('existing_ci') or 0)}  "
            f"意外 {yuan_text(member.get('existing_accident') or 0)}  "
            f"百万医疗 {medical}",
        )

    pdf.add_page()
    _h1(pdf, "二、测算假设")
    _body(pdf, "下面的假设是规则引擎的固定参数。对话层不能改这些数字。")
    for index, line in enumerate(gap["assumptions"], start=1):
        _body(pdf, f"{index}. {line}")
    inputs = gap["inputs"]
    _body(
        pdf,
        "本次代入："
        f"教育金储备 {yuan_text(inputs['education_reserve'])}，"
        f"生活费准备 {inputs['living_years']} 年，现值 {yuan_text(inputs['living_pv'])}，"
        f"遗属需求池 {yuan_text(inputs['survivor_pool'])}。",
    )

    for title, method in (
        ("三、双十原则口径", "double_ten"),
        ("四、生命价值法口径", "human_life"),
        ("五、遗属需求法口径", "survivor"),
    ):
        pdf.add_page()
        _h1(pdf, title)
        _body(pdf, METHOD_TITLES[method] + "。表内是扣除已有保额后的缺口，单位已换算成万元。")
        for person in gap["members"]:
            amounts = person["methods"][method]
            bits = "  ".join(f"{KIND_TITLES[key]} {yuan_text(amounts[key])}" for key in KIND_TITLES)
            _body(pdf, f"{person['role']}（{person['age']}岁）：{bits}")
        household = gap["household"][method]
        total = "  ".join(f"{KIND_TITLES[key]} {yuan_text(household[key])}" for key in KIND_TITLES)
        _body(pdf, "全家合计：" + total)

    pdf.add_page()
    _h1(pdf, "六、建议保额与示例保费")
    if profile.get("annual_budget"):
        _body(pdf, f"年度保费预算（按口述年预算）：{yuan_text(gap['premium_budget'])}。")
    else:
        _body(pdf, f"年度保费预算（家庭年收入的 10%）：{yuan_text(gap['premium_budget'])}。")
    _body(pdf, "建议保额是三种口径的中位数，再向上取整到 10 万元。医疗险固定按 200 万元演示。")
    for person in gap["members"]:
        rec = person["recommended"]
        bits = "  ".join(f"{KIND_TITLES[key]} {yuan_text(rec[key])}" for key in KIND_TITLES)
        _body(pdf, f"{person['role']}建议：{bits}")
    _body(pdf, "按下表匹配虚构产品。费率来自示例费率表，按年龄和性别就近档取值。")
    for item in allocation["kept"]:
        _body(
            pdf,
            f"纳入预算 · {item['role']} · {item['name']} · 保额 {yuan_text(item['coverage'])} · "
            f"示例年缴 {item['premium']} 元 · 费率档 {item['age_band']}岁 · {item['rate_note']}",
        )
    if not allocation["kept"]:
        _body(pdf, "预算内没有放入任何产品。请顾问核对画像是否过严。")
    _body(pdf, f"示例年缴合计 {allocation['spent']} 元，预算还剩 {allocation['remaining']} 元。")

    pdf.add_page()
    _h1(pdf, "七、优先级")
    _body(pdf, "预算不够时按这个顺序保留：医疗险、定期寿险、重疾险、意外险。先保收入最高的成员。")
    _body(pdf, "被预算挤出的项目不是不需要，而是这份演示预算装不下。顾问可以改预算前提后再算一版。")
    if allocation["deferred"]:
        for item in allocation["deferred"]:
            _body(pdf, f"未纳入 · {item['role']} · {item['name']} · 示例年缴 {item['premium']} 元 · {item['reason']}")
    else:
        _body(pdf, "按当前中位数建议和示例费率，预算可以装下全部匹配项。")

    pdf.add_page()
    _h1(pdf, "八、已有保单与退保提示")
    _body(pdf, "若需替换已有保单，请勿先退保。")
    _body(pdf, "先并列写清：现有合同的保险责任、等待期、现金价值和未到期保费，再决定是否投保新单。新单未生效、健康告知未通过之前，旧单仍是家庭唯一的保障。")
    _body(pdf, "本工具不办理退保，也不比较任何真实保单。上面的「已有保额」只来自顾问录入的数字。")

    pdf.add_page()
    _h1(pdf, "九、合规检查")
    for item in plan["compliance"]["items"]:
        mark = "通过" if item["pass"] else "未通过"
        _body(pdf, f"{mark} · {item['text']}")
    _body(pdf, "检查结论：" + ("可以通过顾问复核。" if plan["compliance"]["ok"] else "未通过，不能下载给客户。"))

    pdf.add_page()
    _h1(pdf, "十、免责声明")
    _body(pdf, "示例费率，非真实报价。公司名和产品名都是虚构的，库里没有真实保险公司的条款。")
    _body(pdf, "三种口径会给出不同保额。差异来自假设，不是计算错误。顾问应向客户解释哪一个口径更贴近这个家庭，而不是把中位数说成唯一正确答案。")
    _body(pdf, "本工具不构成投保建议，不保证承保，不保证理赔。健康告知、等待期和责任免除以将来可能投保的正式条款为准。")

    pdf.add_page()
    _h1(pdf, "十一、顾问确认与签字")
    if plan.get("advisor_name"):
        _body(pdf, f"顾问确认人：{plan['advisor_name']}")
        _body(pdf, f"确认时间：{plan.get('confirmed_at') or ''}")
    else:
        _body(pdf, "顾问确认人：________________    （确认前不得把本文件发给客户）")
        _body(pdf, "确认时间：________________")
    _body(pdf, "执业登记：________________")
    _body(pdf, "顾问签字：________________")
    _body(pdf, "客户签字栏留空。本演示不采集真实客户签名。")
    _body(pdf, "我已核对规则引擎输出的保额和示例保费，没有改过数字。")

    destination.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(destination))
    return destination
