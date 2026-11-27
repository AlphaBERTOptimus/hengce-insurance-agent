"""Traditional Chinese draft PDF for the Hong Kong family-plan demo."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

from .money import convert_amount

FONT = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
METHOD_TITLES = {
    "double_ten": "雙十原則",
    "human_life": "生命價值法",
    "survivor": "遺屬需求法",
}
KIND_TITLES = {
    "term_life": "定期人壽",
    "critical": "危疾保險",
    "medical": "高端醫療",
    "accident": "意外保障",
}


def hk_text(amount_hkd: int, currency: str) -> str:
    shown = convert_amount(int(amount_hkd), "HKD", currency)
    if currency == "USD":
        return f"US${shown:,}"
    return f"HK${shown:,}"


class HkPlanPDF(FPDF):
    def __init__(self, draft: bool, currency: str) -> None:
        super().__init__(format="A4")
        self.draft = draft
        self.currency = currency
        self.add_font("hei", "", FONT)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()

    def header(self) -> None:
        if self.draft:
            self.set_font("hei", size=26)
            self.set_text_color(214, 214, 214)
            with self.rotation(32, self.w / 2, self.h / 2):
                self.text(22, self.h / 2, "草稿，不得發給客戶")
            self.set_text_color(20, 20, 20)
        self.set_font("hei", size=9)
        self.set_y(8)
        unit = "美元" if self.currency == "USD" else "港元"
        self.cell(0, 6, f"衡策 · 家庭保障規劃底稿    虛構演示    示例費率，非真實報價    {unit}", align="L")
        self.ln(8)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("hei", size=8)
        self.set_text_color(90, 90, 90)
        mark = "草稿，不得發給客戶" if self.draft else "持牌顧問已確認底稿"
        self.cell(0, 6, f"{mark}    {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(20, 20, 20)


def _body(pdf: HkPlanPDF, text: str, size: int = 11) -> None:
    pdf.set_font("hei", size=size)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 6, text)


def _h1(pdf: HkPlanPDF, text: str) -> None:
    pdf.set_font("hei", size=16)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 9, text)
    pdf.ln(1)


def build_hk_pdf(plan: dict, destination: Path) -> Path:
    currency = plan.get("currency") or "HKD"
    if currency not in {"HKD", "USD"}:
        currency = "HKD"
    money = lambda amount: hk_text(amount, currency)
    draft = bool(plan["draft"])
    pdf = HkPlanPDF(draft=draft, currency=currency)
    profile = plan["profile"]
    gap = plan["gap"]
    allocation = plan["allocation"]

    pdf.add_page()
    _h1(pdf, "家庭保障規劃底稿")
    _body(pdf, plan["label"])
    _body(pdf, "覆蓋範圍：定期人壽、危疾保險、高端醫療、意外保障，以及獨立演示的多元貨幣儲蓄。")
    for line in plan["statements"]:
        _body(pdf, line)

    pdf.add_page()
    _h1(pdf, "一、家庭畫像")
    _body(pdf, f"家庭年收入：{money(profile['household_income'])}")
    _body(pdf, f"按揭餘額：{money(profile['mortgage'])}；其他負債：{money(profile.get('other_debt') or 0)}")
    _body(pdf, f"流動資產：{money(profile.get('liquid_assets') or 0)}")
    _body(pdf, "成員（虛構角色，沒有真實姓名）：")
    for member in profile["members"]:
        medical = "有" if member.get("existing_medical") else "無"
        _body(
            pdf,
            f"{member['role']}  {member['age']}歲 {member['gender']}  "
            f"個人年收入 {money(member.get('annual_income') or 0)}  "
            f"已有定期人壽 {money(member.get('existing_life') or 0)}  "
            f"危疾 {money(member.get('existing_ci') or 0)}  "
            f"意外 {money(member.get('existing_accident') or 0)}  "
            f"住院醫療 {medical}",
        )

    pdf.add_page()
    _h1(pdf, "二、測算假設")
    _body(pdf, "下面的假設是規則引擎的固定參數。對話層不能改這些數字。")
    for index, line in enumerate(gap["assumptions"], start=1):
        _body(pdf, f"{index}. {line}")
    inputs = gap["inputs"]
    _body(
        pdf,
        "本次代入："
        f"教育金儲備 {money(inputs['education_reserve'])}，"
        f"生活費準備 {inputs['living_years']} 年，現值 {money(inputs['living_pv'])}，"
        f"遺屬需求池 {money(inputs['survivor_pool'])}。",
    )

    for title, method in (
        ("三、雙十原則口徑", "double_ten"),
        ("四、生命價值法口徑", "human_life"),
        ("五、遺屬需求法口徑", "survivor"),
    ):
        pdf.add_page()
        _h1(pdf, title)
        _body(pdf, METHOD_TITLES[method] + "。表內是扣除已有保額後的缺口。")
        for person in gap["members"]:
            amounts = person["methods"][method]
            bits = "  ".join(f"{KIND_TITLES[key]} {money(amounts[key])}" for key in KIND_TITLES)
            _body(pdf, f"{person['role']}（{person['age']}歲）：{bits}")
        household = gap["household"][method]
        total = "  ".join(f"{KIND_TITLES[key]} {money(household[key])}" for key in KIND_TITLES)
        _body(pdf, "全家合計：" + total)

    pdf.add_page()
    _h1(pdf, "六、建議保額與示例保費")
    _body(pdf, f"保費預算（家庭年收入的 10%）：{money(gap['premium_budget'])}。")
    _body(pdf, "建議保額是三種口徑的中位數，再取整到 10 萬。高端醫療固定按 400 萬港元演示後再換算。")
    for person in gap["members"]:
        rec = person["recommended"]
        bits = "  ".join(f"{KIND_TITLES[key]} {money(rec[key])}" for key in KIND_TITLES)
        _body(pdf, f"{person['role']}建議：{bits}")
    for item in allocation["kept"]:
        _body(
            pdf,
            f"納入預算 · {item['role']} · {item['name']} · {item['company']} · "
            f"保額 {money(item['coverage'])} · 示例年繳 {money(item['premium'])} · {item['rate_note']}",
        )
    _body(pdf, f"示例年繳合計 {money(allocation['spent'])}，預算還剩 {money(allocation['remaining'])}。")

    pdf.add_page()
    _h1(pdf, "七、多元貨幣儲蓄示例現金價值")
    _body(pdf, "以下三款按示例年繳從低到高選出，不計入保障預算。表內 0% 與 2% 都是固定公式，不是保證回報。")
    for item in (plan.get("comparisons") or {}).get("savings") or []:
        currencies = " / ".join(item.get("policy_currencies") or [])
        _body(pdf, f"{item['name']} · {item['company']} · 年繳 {money(item['premium'])} · 保單貨幣 {currencies} · {item['pay_period']}")
        for row in item.get("illustration") or []:
            _body(
                pdf,
                f"第 {row['year']} 年 · 已繳 {money(row['premiums_paid'])} · "
                f"0% {money(row['zero_rate_cash_value'])} · "
                f"2% 假設 {money(row['illustrated_cash_value'])}",
                size=10,
            )

    pdf.add_page()
    _h1(pdf, "八、替換現有保單")
    _body(pdf, "如需替換現有保單，請先完成新保單核保並審慎評估替換風險，切勿先行退保。")
    _body(pdf, "先並列寫清現有合同的保障責任、等候期和退保價值。新單未生效、核保未通過之前，舊單仍是這一家的保障。")
    _body(pdf, "本工具不辦理退保，也不比較任何真實保單。")

    pdf.add_page()
    _h1(pdf, "九、合規檢查")
    for item in plan["compliance"]["items"]:
        mark = "通過" if item["pass"] else "未通過"
        _body(pdf, f"{mark} · {item['text']}")

    pdf.add_page()
    _h1(pdf, "十、免責聲明")
    _body(pdf, "示例費率，非真實報價。公司名和產品名都是虛構的。")
    _body(pdf, "三種口徑會給出不同保額。差異來自假設。中位數不是唯一正確答案。")
    _body(pdf, "本報告不構成要約或投資建議，不保證承保，不保證理賠。")

    pdf.add_page()
    _h1(pdf, "十一、持牌顧問確認與簽署欄")
    if plan.get("advisor_name"):
        _body(pdf, f"持牌顧問：{plan['advisor_name']}")
        _body(pdf, f"確認時間：{plan.get('confirmed_at') or ''}")
    else:
        _body(pdf, "持牌顧問：________________    （確認前不得把本文件發給客戶）")
        _body(pdf, "確認時間：________________")
    _body(pdf, "牌照編號：________________")
    _body(pdf, "顧問簽署：________________")
    _body(pdf, "客戶簽署欄留空。本演示不採集真實客戶簽名。")
    _body(pdf, "我已核對規則引擎輸出的保額和示例保費，沒有改過數字。")

    destination.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(destination))
    return destination
