"""税优双额度测算：个人养老金 + 税优商业健康险（综合所得口径）。

政策口径（规格《知全-税优双额度测算规格与验收用例-2026-12-20》）：
- 个人养老金缴费按 12,000 元/年限额据实扣除；领取时不并入综合所得，
  单独按 3% 计税（财政部 税务总局公告 2024 年第 21 号）。
- 税优商业健康险扣除限额 2,400 元/年（200 元/月），多份保单不叠加、
  合计封顶 2,400；未获得税优识别码的支出不得税前扣除
  （财税〔2017〕39 号；国家税务总局公告 2017 年第 17 号）。
- 两项都是从应纳税所得额里扣，不是从税额里直接减。

防错核心：
- 节税额 = 税额(扣除前应纳税所得额) − 税额(max(扣除前 − 可扣额, 0))，
  逐档用七档速算扣除数算税额再相减；禁止「可扣额 × 边际税率」
  （跨税档、应纳税所得额不足时都会算错）。
- 个人养老金分开报两笔：当年少缴与领取时 3% 分列，不相抵、
  不包装成净收益。
- 只给年收入时不把年收入当应纳税所得额：只出按假设应纳税所得额
  计算的情景表 + 一句追问，不给精确节税数。
- 税优健康险年中生效时当年可扣额是否按月折算：待核实，不猜、
  不按月份折算，报告标注按保单实际扣除凭证为准。
- 测算默认综合所得；经营所得扣除路径不同，报告注明适用范围。

报告 HTML 生成后全量过 consumer_review.review 才返回。
纯标准库（内部模块 consumer_review 除外）。
"""
from __future__ import annotations

import html as _html
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional, Union

try:
    from hengce_core import consumer_review
except ImportError:  # 以包方式导入时
    from . import consumer_review  # type: ignore

PENSION_LIMIT = 12000          # 个人养老金年扣除限额（元）
HEALTH_LIMIT = 2400            # 税优商业健康险年扣除限额（元，多单不叠加）
PENSION_WITHDRAWAL_RATE = Decimal("0.03")   # 个养领取单独计税税率

POLICY_BASIS = (
    "个人养老金：缴费按 12,000 元/年限额据实扣除，领取时不并入综合所得、"
    "单独按 3% 计税（财政部 税务总局公告 2024 年第 21 号）。",
    "税优商业健康险：扣除限额 2,400 元/年（200 元/月），多份保单不叠加、"
    "合计封顶 2,400 元；未获得税优识别码的支出不得税前扣除"
    "（财税〔2017〕39 号；国家税务总局公告 2017 年第 17 号）。",
)

# 综合所得七档：(应纳税所得额上限, 税率, 速算扣除数)
_BRACKETS: tuple[tuple[Optional[Decimal], Decimal, Decimal], ...] = (
    (Decimal("36000"), Decimal("0.03"), Decimal("0")),
    (Decimal("144000"), Decimal("0.10"), Decimal("2520")),
    (Decimal("300000"), Decimal("0.20"), Decimal("16920")),
    (Decimal("420000"), Decimal("0.25"), Decimal("31920")),
    (Decimal("660000"), Decimal("0.30"), Decimal("52920")),
    (Decimal("960000"), Decimal("0.35"), Decimal("85920")),
    (None, Decimal("0.45"), Decimal("181920")),
)

_CENT = Decimal("0.01")
_MIDYEAR_NOTE = ("税优健康险年中生效时，当年可扣额是否按 200 元/月折算月份"
                 "待核实；本测算未按月份折算，以保单实际扣除凭证为准。")
_SCOPE_NOTE = ("适用范围：综合所得。经营所得纳税人的扣除路径与综合所得不同，"
               "不在本测算范围内。")
_NO_PROMISE = "按现行政策测算，不承诺节税金额，实际以税务申报与扣除凭证为准。"


class ReportHTML(str):
    """HTML 字符串 + 审核记录 + 同源数据（与 product_report 同约定）。"""

    review: dict
    data: dict


# ------------------------------------------------------------------ 数字口径

def _dec(value, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} 必须是数字")
    try:
        out = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} 必须是数字：{value!r}") from None
    if out < 0:
        raise ValueError(f"{field} 不能为负数：{value!r}")
    return out


def _num(value: Decimal) -> Union[int, float]:
    """金额对外口径：整数给 int，小数保留两位（四舍五入）。"""
    q = value.quantize(_CENT, rounding=ROUND_HALF_UP)
    if q == q.to_integral_value():
        return int(q)
    return float(q)


def _fmt(value) -> str:
    d = Decimal(str(value))
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d:,.2f}"


def _bracket(taxable: Decimal) -> tuple[Decimal, Decimal]:
    for cap, rate, quick in _BRACKETS:
        if cap is None or taxable <= cap:
            return rate, quick
    raise AssertionError("unreachable")


def _tax(taxable: Decimal) -> Decimal:
    if taxable <= 0:
        return Decimal("0")
    rate, quick = _bracket(taxable)
    return max(taxable * rate - quick, Decimal("0")).quantize(
        _CENT, rounding=ROUND_HALF_UP)


def tax_amount(taxable_income) -> Union[int, float]:
    """综合所得应纳税额：七档税率 + 速算扣除数。"""
    return _num(_tax(_dec(taxable_income, "应纳税所得额")))


# ------------------------------------------------------------------ 核心测算

def _norm_code(value) -> Optional[bool]:
    """识别码有无归一：True 有 / False 无 / None 未确认（未确认按不得扣除）。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip()
    if text in ("有", "是", "带", "已获得", "获得", "true", "True", "1"):
        return True
    if text in ("无", "没有", "没", "否", "未获得", "未取得", "false", "False", "0"):
        return False
    return None


def _policy_parts(health_premium, has_tax_code, health_policies):
    """归一税优保费：返回 (保费合计, 有识别码保费合计, 保单数, 生效月份列表)。

    health_policies 可为：
    - None：只用 health_premium + has_tax_code；
    - int：保单份数，保费合计取 health_premium；
    - list：每份保费数字，或 dict（premium/amount、has_tax_code、
      effective_month 等键）。列表是分单明细，保费合计以列表为准，
      不与 health_premium 重复相加，避免双算。
    单份 dict 明示识别码有无时以单份为准，否则用顶层 has_tax_code。
    """
    code = _norm_code(has_tax_code)
    if health_policies is None:
        total = _dec(health_premium or 0, "税优健康险保费")
        eligible = total if code else Decimal("0")
        return total, eligible, (1 if total > 0 else 0), []
    if isinstance(health_policies, int) and not isinstance(health_policies, bool):
        if health_policies < 0:
            raise ValueError("保单份数不能为负数")
        total = _dec(health_premium or 0, "税优健康险保费")
        eligible = total if code else Decimal("0")
        return total, eligible, health_policies, []
    total = Decimal("0")
    eligible = Decimal("0")
    months: list[int] = []
    policies = list(health_policies)
    for item in policies:
        if isinstance(item, dict):
            premium = _dec(item.get("premium", item.get("amount",
                           item.get("health_premium", item.get("保费", 0)))),
                           "税优健康险保费")
            item_code = _norm_code(item.get("has_tax_code",
                                   item.get("tax_code", item.get("识别码"))))
            if item_code is None:
                item_code = code
            month = item.get("effective_month", item.get("start_month",
                             item.get("month", item.get("生效月份"))))
            if month is not None:
                month = int(month)
                if not 1 <= month <= 12:
                    raise ValueError(f"生效月份应在 1–12：{month}")
                months.append(month)
        else:
            premium = _dec(item, "税优健康险保费")
            item_code = code
        total += premium
        if item_code:
            eligible += premium
    if total == 0 and health_premium:
        total = _dec(health_premium, "税优健康险保费")
        eligible = total if code else Decimal("0")
    return total, eligible, len(policies), months


def _calculate_core(taxable_income, pension_paid, health_premium,
                    has_tax_code, health_policies=None) -> dict:
    taxable = _dec(taxable_income, "应纳税所得额")
    pension = _dec(pension_paid or 0, "个人养老金缴费")
    code = _norm_code(has_tax_code)
    health_total, health_eligible, policy_count, months = _policy_parts(
        health_premium, has_tax_code, health_policies)

    pension_deductible = min(pension, Decimal(PENSION_LIMIT))
    # 无识别码（含未确认）税优部分为 0；多单合计封顶 2,400，不叠加。
    health_deductible = min(health_eligible, Decimal(HEALTH_LIMIT))
    deductible_total = pension_deductible + health_deductible
    deductible_effective = min(deductible_total, taxable)
    taxable_after = taxable - deductible_effective

    tax_before = _tax(taxable)
    tax_after = _tax(taxable_after)
    # 节税额 = 扣除前后税额相减（禁止可扣额 × 边际税率）。
    tax_saving = tax_before - tax_after
    # 分项拆分按「先个养、后税优健康险」顺序增量拆，合计等于总节税。
    pension_saving = tax_before - _tax(max(taxable - pension_deductible,
                                           Decimal("0")))
    health_saving = tax_saving - pension_saving
    # 领取税单独报：按本次输入缴费本金测算，不含投资收益，不与当年少缴相抵。
    withdrawal_on_principal = (pension * PENSION_WITHDRAWAL_RATE).quantize(
        _CENT, rounding=ROUND_HALF_UP)

    notes = [_NO_PROMISE, _SCOPE_NOTE, _MIDYEAR_NOTE]
    pending: list[str] = []
    if health_total > 0 and health_eligible == 0:
        if code is None and not health_policies:
            notes.append("税优识别码未确认，税优健康险部分按 0 元扣除计入；"
                         "确认有识别码后再测算。")
            pending.append("税优识别码有无待确认")
        else:
            notes.append("未获得税优识别码的支出不得税前扣除，"
                         "税优健康险部分按 0 元扣除计入。")
    if policy_count > 1:
        notes.append(f"税优健康险共 {policy_count} 份，多份保单不叠加，"
                     "合计扣除封顶 2,400 元。")
    midyear = [m for m in months if m > 1]
    if midyear:
        notes.append(f"税优健康险为年中生效（{min(midyear)} 月起），"
                     "当年可扣额折算口径待核实，本测算未按月份折算，"
                     "以保单实际扣除凭证为准。")
        pending.append("税优健康险年中生效折算口径待核实")
    if deductible_total > taxable:
        notes.append("可扣额超过应纳税所得额，扣除后应纳税所得额按 0 计，"
                     "超出部分不产生节税。")
    notes.append("个人养老金当年少缴与领取时 3% 计税分开列示：两笔发生时间"
                 "不同，不相抵、不包装成净收益；领取税基含投资收益，"
                 "实际以领取额为准。")

    rate_before, _ = _bracket(taxable) if taxable > 0 else (Decimal("0"), Decimal("0"))
    rate_after, _ = _bracket(taxable_after) if taxable_after > 0 else (Decimal("0"), Decimal("0"))
    return {
        "ok": True,
        "status": "calculated",
        "basis": "综合所得",
        "taxable_income_before": _num(taxable),
        "pension_paid": _num(pension),
        "pension_deductible": _num(pension_deductible),
        "health_premium_total": _num(health_total),
        "health_premium_eligible": _num(health_eligible),
        "health_deductible": _num(health_deductible),
        "health_policy_count": policy_count,
        "has_tax_code": code,
        "deductible_total": _num(deductible_total),
        "deductible_effective": _num(deductible_effective),
        "taxable_income_after": _num(taxable_after),
        "tax_before": _num(tax_before),
        "tax_after": _num(tax_after),
        "tax_saving": _num(tax_saving),
        "pension_current_year_tax_saving": _num(pension_saving),
        "health_current_year_tax_saving": _num(health_saving),
        "pension_withdrawal_tax_rate": float(PENSION_WITHDRAWAL_RATE),
        "pension_withdrawal_tax_on_principal_estimate": _num(withdrawal_on_principal),
        "bracket_rate_before": float(rate_before),
        "bracket_rate_after": float(rate_after),
        "policy_basis": list(POLICY_BASIS),
        "notes": notes,
        "pending_verification": pending,
    }


def calculate(taxable_income, pension_paid, health_premium, has_tax_code,
              health_policies=None) -> dict:
    """精确测算。taxable_income 为扣除这两项之前的应纳税所得额（不是年收入）。

    返回 dict 含可扣额、扣除前后税额、节税额（税额相减）、个养当年少缴
    与领取 3% 分列、待核实项，以及过消费者保护审核的 report_html。
    """
    result = _calculate_core(taxable_income, pension_paid, health_premium,
                             has_tax_code, health_policies)
    report = render_report_html(result)
    result["report_html"] = report
    result["review"] = report.review
    return result


# ------------------------------------------------------------------ 报告 HTML

_CSS = ("body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;"
        "margin:24px;color:#1f2a24;line-height:1.7}main{max-width:760px;margin:auto}"
        "table{border-collapse:collapse;width:100%;margin:12px 0}"
        "th,td{border:1px solid #cfd8d2;padding:8px 10px;text-align:left}"
        "th{background:#eef3f0}.ai-label{color:#5a6b61;font-size:13px}"
        ".kpi{font-size:28px;font-weight:700}section{margin:20px 0}"
        "footer{color:#5a6b61;font-size:13px;border-top:1px solid #cfd8d2;"
        "margin-top:28px;padding-top:12px}")


def _esc(value) -> str:
    return _html.escape(str(value), quote=True)


def _finish(html_text: str, data: dict) -> ReportHTML:
    result = consumer_review.review(html_text)
    out = ReportHTML(result["revised"])
    out.review = result
    out.data = data
    return out


def _shell(title: str, body: str) -> str:
    return ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_esc(title)}</title><style>{_CSS}</style></head><body><main>'
            f'<div class="ai-label">{_esc(consumer_review.AI_LABEL)}</div>'
            + body
            + f'<footer><p>{_esc(consumer_review.DISCLAIMER)}</p>'
              f'<p>{_esc(consumer_review.AI_LABEL_SHORT)} · {_esc(_NO_PROMISE)}</p>'
              '</footer></main></body></html>')


def _product_entry() -> str:
    return ('<section class="product-entry" data-entry="product_research">'
            '<h2>产品入口</h2>'
            '<p>如需查看税优健康险产品，可从「产品研究」入口按税优健康险'
            '筛选，查看保险公司公开披露的产品信息与税优识别码相关说明；'
            '本报告不推荐具体产品。</p></section>')


def _policy_section(notes) -> str:
    items = "".join(f"<li>{_esc(t)}</li>" for t in POLICY_BASIS)
    note_items = "".join(f"<li>{_esc(t)}</li>" for t in notes)
    return (f'<section><h2>政策依据</h2><ul>{items}</ul></section>'
            f'<section><h2>说明与待核实项</h2><ul>{note_items}</ul></section>')


def render_report_html(data: dict) -> ReportHTML:
    """把 calculate 结果（或情景表 dict）渲染成报告 HTML 并过审核。"""
    if data.get("status") == "scenario_only" or data.get("scenario_table"):
        return render_scenario_html(data)
    r = data
    code_text = {True: "有税优识别码", False: "无税优识别码",
                 None: "税优识别码未确认"}[r.get("has_tax_code")]
    body = (
        '<h1>税优双额度测算报告</h1>'
        f'<p>{_esc(_NO_PROMISE)}</p>'
        '<section><h2>测算结果（综合所得）</h2>'
        f'<p>当年少缴税额（按现行政策测算）：'
        f'<span class="kpi">{_fmt(r["tax_saving"])} 元</span></p>'
        '<table><tr><th>项目</th><th>金额（元）</th></tr>'
        f'<tr><td>扣除前应纳税所得额</td><td>{_fmt(r["taxable_income_before"])}</td></tr>'
        f'<tr><td>个人养老金缴费 / 可扣额（限额 12,000）</td>'
        f'<td>{_fmt(r["pension_paid"])} / {_fmt(r["pension_deductible"])}</td></tr>'
        f'<tr><td>税优健康险保费合计 / 可扣额（限额 2,400，{_esc(code_text)}）</td>'
        f'<td>{_fmt(r["health_premium_total"])} / {_fmt(r["health_deductible"])}</td></tr>'
        f'<tr><td>可扣额合计（有效扣除 {_fmt(r["deductible_effective"])}）</td>'
        f'<td>{_fmt(r["deductible_total"])}</td></tr>'
        f'<tr><td>扣除后应纳税所得额</td><td>{_fmt(r["taxable_income_after"])}</td></tr>'
        f'<tr><td>扣除前税额</td><td>{_fmt(r["tax_before"])}</td></tr>'
        f'<tr><td>扣除后税额</td><td>{_fmt(r["tax_after"])}</td></tr>'
        f'<tr><td>节税额（扣除前后税额相减）</td><td>{_fmt(r["tax_saving"])}</td></tr>'
        '</table></section>'
        '<section><h2>个人养老金：两笔分开看</h2>'
        '<table><tr><th>时点</th><th>金额（元）</th><th>口径</th></tr>'
        f'<tr><td>当年少缴</td><td>{_fmt(r["pension_current_year_tax_saving"])}</td>'
        '<td>分项拆分按先个人养老金、后税优健康险顺序，合计与总节税额一致</td></tr>'
        f'<tr><td>领取时计税（本金部分测算）</td>'
        f'<td>{_fmt(r["pension_withdrawal_tax_on_principal_estimate"])}</td>'
        '<td>领取时不并入综合所得，单独按 3% 计税；此处仅按本次输入缴费'
        '本金测算，不含投资收益，实际税基为领取额（含投资收益）</td></tr>'
        '</table>'
        '<p>当年少缴与领取时计税发生时间不同，分开列示，不相抵。</p></section>'
        '<section><h2>税优健康险</h2>'
        f'<p>当年少缴（分项拆分）：{_fmt(r["health_current_year_tax_saving"])} 元。'
        '多份保单不叠加，合计扣除封顶 2,400 元；未获得税优识别码的支出'
        '不得税前扣除。</p></section>'
        + _product_entry()
        + _policy_section(r.get("notes") or [])
    )
    return _finish(_shell("税优双额度测算报告", body), r)


def render_scenario_html(data: dict) -> ReportHTML:
    """年收入情景报告：只给假设情景表与追问，不给精确节税数。"""
    rows = "".join(
        '<tr>'
        f'<td>{_fmt(row["assumed_taxable_income"])}</td>'
        f'<td>{row["bracket_rate"]:.0%}</td>'
        f'<td>{_fmt(row["scenario_tax_saving"])}</td>'
        '</tr>'
        for row in data.get("scenario_table") or [])
    assumptions = "".join(f"<li>{_esc(t)}</li>"
                          for t in data.get("assumptions") or [])
    body = (
        '<h1>税优双额度测算：情景估算</h1>'
        f'<p>{_esc(_NO_PROMISE)}</p>'
        '<p>年收入不是应纳税所得额：精确测算需要扣除基本减除、专项扣除、'
        '专项附加扣除之后、扣除个人养老金与税优健康险之前的应纳税所得额。'
        '以下为按假设应纳税所得额计算的情景估算，不是按年收入推算的精确数，'
        '以应纳税所得额为准。</p>'
        '<section><h2>情景表（估算）</h2>'
        '<table><tr><th>假设扣除前应纳税所得额（元）</th><th>所在税档</th>'
        '<th>情景节税额（元，税额相减）</th></tr>'
        + rows + '</table>'
        + (f'<ul>{assumptions}</ul>' if assumptions else '')
        + '</section>'
        + (f'<section><h2>还需补充</h2><p>{_esc(data["follow_up_question"])}</p></section>'
           if data.get("follow_up_question") else '')
        + _product_entry()
        + _policy_section(data.get("notes") or [_SCOPE_NOTE, _MIDYEAR_NOTE])
    )
    return _finish(_shell("税优双额度测算：情景估算", body), data)


# ------------------------------------------------------------------ 一句话抽参

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}

# 阿拉伯金额：12000 / 12,000 / 1.2万 / 1万2 / 1万2千 / 2400元
_AR_AMOUNT = (r"\d[\d,]*(?:\.\d+)?\s*万\s*\d\s*千?"
              r"|\d[\d,]*(?:\.\d+)?\s*(?:万|千|元)?")
# 中文金额：五十万 / 一万二千 / 一万二 / 三千 / 一点二万（必须含单位，
# 避免把「三份」的份数误抓成金额）
_CN_AMOUNT = (r"[一二两三四五六七八九]点[一二两三四五六七八九]+万"
              r"|[一二两三四五六七八九]*[十百千万]"
              r"[一二两三四五六七八九十百千万]*(?:元)?")
_AMOUNT = rf"(?:{_AR_AMOUNT}|{_CN_AMOUNT})"
# 关键词与金额之间允许的填充词（三份合计保费 / 每月缴 / 大概是 等），
# 不含「和」等连接词，避免跨到另一项的金额。
_FILLER = (r"(?:是|为|有|大概|大约|约|：|:|=|\s|每月|月|份|合计|保费|缴费|"
           r"缴了|交了|存了|买了|花了|缴|交|存|买|共|金额|的|"
           r"[一二两三四五六七八九十]){0,14}?")


def _parse_cn_number(text: str) -> Optional[Decimal]:
    text = text.replace("元", "").strip()
    if (not text or not any(u in text for u in _CN_UNITS)
            or not any(c in _CN_DIGITS for c in text)):
        return None
    if "点" in text:  # 一点二万
        head, _, tail = text.partition("点")
        base = _parse_cn_number(head + "万") if head else None
        frac_digits = "".join(str(_CN_DIGITS[c]) for c in tail
                              if c in _CN_DIGITS)
        if base is None or not frac_digits:
            return None
        return base + Decimal(frac_digits) * Decimal(10000) / (
            Decimal(10) ** len(frac_digits))
    total = 0
    section = 0
    digit = None
    last_unit = None
    for ch in text:
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if unit == 10000:
                section = (section + (digit or 0)) * unit
                total += section
                section = 0
            else:
                section += (digit if digit is not None else 1) * unit
            digit = None
            last_unit = unit
        else:
            return None
    if digit is not None:
        # 口语省略单位：一万二 = 12000，一千二 = 1200
        if last_unit == 10000:
            section += digit * 1000
        elif last_unit == 1000:
            section += digit * 100
        elif last_unit == 100:
            section += digit * 10
        else:
            section += digit
    return Decimal(total + section)


def _parse_amount(token: str) -> Optional[Decimal]:
    token = token.strip().replace(",", "").replace(" ", "")
    if not token:
        return None
    if token[0] in _CN_DIGITS or token[0] in _CN_UNITS:
        return _parse_cn_number(token)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)万(\d)千?", token)
    if m:  # 1万2 / 1万2千
        return Decimal(m.group(1)) * 10000 + Decimal(m.group(2)) * 1000
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(万|千|元)?", token)
    if not m:
        return None
    value = Decimal(m.group(1))
    if m.group(2) == "万":
        value *= 10000
    elif m.group(2) == "千":
        value *= 1000
    return value


def _amount_after(question: str, keywords: str, verbs: str = "") -> Optional[Decimal]:
    """关键词后（可带填充词/动词）取金额；也支持金额紧贴关键词之前。"""
    for m in re.finditer(rf"(?:{keywords}){_FILLER}({_AMOUNT})", question):
        value = _parse_amount(m.group(1))
        if value is not None:
            return value
    for m in re.finditer(rf"({_AMOUNT})(?:元)?的?(?:{keywords})", question):
        value = _parse_amount(m.group(1))
        if value is not None:
            return value
    return None


def _clause_has(question: str, keywords: str, words: str) -> bool:
    return bool(re.search(rf"(?:{keywords})[^，。；！？]{{0,10}}(?:{words})", question)
                or re.search(rf"(?:{words})[^，。；！？]{{0,6}}(?:{keywords})", question))


def _extract(question: str) -> dict:
    q = (question or "").translate(str.maketrans(
        "０１２３４５６７８９，：", "0123456789,:"))
    params: dict = {
        "taxable_income": None,
        "annual_income": None,
        "pension_paid": None,
        "health_premium": None,
        "health_policies": None,
        "has_tax_code": None,
        "health_effective_month": None,
    }
    assumptions: list[str] = []

    taxable = _amount_after(q, r"应纳税所得额|应税所得额|纳税所得额|应纳税所得")
    if taxable is not None:
        params["taxable_income"] = _num(taxable)
    annual = _amount_after(q, r"年收入|税前年薪|年薪|一年收入|年工资|税前收入")
    if annual is not None and params["taxable_income"] is None:
        params["annual_income"] = _num(annual)
    elif annual is not None:
        params["annual_income"] = _num(annual)

    pension_kw = r"个人养老金|个养|养老金账户"
    health_kw = r"税优商业健康险|税优健康险|商业健康险|税优保险|税优保费|健康险"

    both_full = bool(re.search(r"(?:双额度|两项|两个额度)[^，。；]{0,6}"
                               r"(?:缴满|交满|存满|买满|满额)", q)
                     or (re.search(pension_kw, q) and re.search(health_kw, q)
                         and re.search(r"都[^，。；]{0,4}"
                                       r"(?:缴满|交满|存满|买满|满额)", q)))
    if both_full:
        params["pension_paid"] = PENSION_LIMIT
        params["health_premium"] = HEALTH_LIMIT
        assumptions.append("按「缴满」理解：个人养老金 12,000 元、"
                           "税优健康险保费 2,400 元。")
    # 明确未缴 / 未买记 0，与「没提」区分（没提算缺参追问）。
    if _clause_has(q, pension_kw, r"没缴|未缴|没有缴|没交|未交|没存|未存"):
        params["pension_paid"] = 0
    elif params["pension_paid"] is None:
        pension = _amount_after(
            q, pension_kw, r"缴费|缴了|交了|存了|缴|交|存|投入|金额")
        if pension is not None:
            # 每月缴费须紧跟个养关键词且在金额之前，避免串到税优的每月保费。
            if re.search(rf"(?:{pension_kw})[^，。；]{{0,6}}"
                         r"(?:每月|月缴|月交)", q):
                pension *= 12
                assumptions.append("个人养老金按每月缴费 × 12 折算年缴费。")
            params["pension_paid"] = _num(pension)
        elif _clause_has(q, pension_kw, r"缴满|交满|存满|满额"):
            params["pension_paid"] = PENSION_LIMIT
            assumptions.append("按个人养老金「缴满」理解为缴费 12,000 元。")

    if _clause_has(q, health_kw, r"没买|未买|没有买|未购买"):
        params["health_premium"] = 0
    elif params["health_premium"] is None:
        # 多单分列：保费分别是 2000、2000、1000
        listed = None
        m = re.search(r"分别(?:是|为)?([^，。；！？]+)", q)
        if m and re.search(health_kw, q):
            amounts = [a for a in (_parse_amount(t) for t in
                                   re.findall(_AMOUNT, m.group(1)))
                       if a is not None]
            if len(amounts) >= 2:
                listed = amounts
        if listed:
            params["health_policies"] = [_num(a) for a in listed]
            params["health_premium"] = _num(sum(listed, Decimal("0")))
        else:
            health = _amount_after(
                q, health_kw, r"保费合计|保费|缴费|缴了|交了|买了|花了|合计|共")
            if health is not None:
                if re.search(rf"(?:{health_kw})[^，。；]{{0,6}}"
                             r"(?:每月|月缴|月交)", q) or re.search(
                        rf"(?:{health_kw})[^，。；]{{0,12}}元\s*/\s*月", q):
                    health *= 12
                    assumptions.append("税优健康险按每月保费 × 12 折算年保费。")
                params["health_premium"] = _num(health)
            if params["health_premium"] is None and re.search(health_kw, q):
                m = re.search(rf"保费{_FILLER}({_AMOUNT})", q)
                if m and _parse_amount(m.group(1)) is not None:
                    params["health_premium"] = _num(_parse_amount(m.group(1)))
            if params["health_premium"] is None and _clause_has(
                    q, health_kw, r"买满|缴满|交满|满额"):
                params["health_premium"] = HEALTH_LIMIT
                assumptions.append("按税优健康险「买满」理解为保费 2,400 元。")
    # 份数（如三份合计保费 5000）：保费合计已抽到时记份数供封顶说明。
    count_m = re.search(r"([一二两三四五六七八九十\d]+)\s*份", q)
    if (count_m and re.search(health_kw, q)
            and params["health_policies"] is None
            and params["health_premium"]):
        raw = count_m.group(1)
        count = int(raw) if raw.isdigit() else _CN_DIGITS.get(raw, 10 if raw == "十" else 0)
        if count > 1:
            params["health_policies"] = count

    # 识别码：先排除疑问句（有没有/是否有 = 未说明），再判无、判有。
    if re.search(r"(?:有没有|是否有|有无)[^，。；]{0,6}识别码", q):
        params["has_tax_code"] = None
    elif re.search(r"(?:没有|没|无|未获得|未取得|不带)[^，。；]{0,4}识别码"
                   r"|识别码[^，。；]{0,4}(?:没有|无)", q):
        params["has_tax_code"] = False
    elif re.search(r"(?:有|带|已获得|获得)[^，。；]{0,4}识别码", q):
        params["has_tax_code"] = True

    month_m = re.search(r"(\d{1,2})\s*月(?:生效|买|购买|投保|起)", q)
    if month_m and re.search(health_kw, q):
        month = int(month_m.group(1))
        if 1 <= month <= 12:
            params["health_effective_month"] = month
    elif re.search(r"年中生效|下半年(?:生效|买|购买)", q) and re.search(health_kw, q):
        params["health_effective_month"] = 7  # 仅标记年中，不据此折算

    params["_assumptions"] = assumptions
    return params


_FIELD_QUESTIONS = {
    "taxable_income": "扣除个人养老金和税优健康险之前的应纳税所得额大概是多少",
    "pension_paid": "个人养老金缴了多少",
    "health_premium": "税优健康险保费多少",
    "has_tax_code": "税优健康险是否有税优识别码",
}


def _follow_up(missing: list[str]) -> str:
    labels = "、".join(_FIELD_QUESTIONS[f] for f in missing)
    return f"请补充一句：{labels}？"


def _scenario_table(params: dict) -> tuple[list[dict], list[str]]:
    """假设应纳税所得额情景表：税额相减算，不用年收入当应纳税所得额。"""
    assumptions: list[str] = []
    pension = params.get("pension_paid")
    if pension is None:
        pension = PENSION_LIMIT
        assumptions.append("情景假设个人养老金缴满 12,000 元（未提供实际缴费）。")
    health = params.get("health_premium")
    code = params.get("has_tax_code")
    if health is None:
        health = HEALTH_LIMIT
        code = True
        assumptions.append("情景假设税优健康险保费 2,400 元且有税优识别码"
                           "（未提供实际保费与识别码情况）。")
    elif code is None:
        assumptions.append("税优识别码未确认，情景中税优健康险部分未计入扣除。")
    annual = params.get("annual_income")
    hypotheticals = [36000, 144000, 300000, 420000, 660000, 960000, 1200000]
    if annual:
        hypotheticals = [h for h in hypotheticals if h <= annual] or [36000]
    rows = []
    for assumed in hypotheticals:
        core = _calculate_core(assumed, pension, health, code,
                               params.get("health_policies"))
        rows.append({
            "assumed_taxable_income": assumed,
            "bracket_rate": core["bracket_rate_before"],
            "scenario_tax_saving": core["tax_saving"],
            "label": "假设应纳税所得额情景估算，非精确数",
        })
    assumptions.append("情景表按假设应纳税所得额逐档以扣除前后税额相减计算，"
                       "未把年收入当应纳税所得额。")
    return rows, assumptions


def parse_question(question: str) -> dict:
    """从一句话抽参并测算；缺参追问一句；只有年收入时只出情景表。

    返回 dict：status 为 calculated / scenario_only / needs_follow_up，
    params 为抽到的参数，missing 为缺参字段，follow_up_question 为
    一句追问（无缺参时 None），tax_saving 仅在精确测算时有值，
    情景/追问时为 None（不给假精确数）。
    """
    params = _extract(question)
    assumptions = params.pop("_assumptions")
    missing: list[str] = []
    if params["taxable_income"] is None:
        missing.append("taxable_income")
    if params["pension_paid"] is None:
        missing.append("pension_paid")
    if params["health_premium"] is None:
        missing.append("health_premium")
    elif params["health_premium"] and params["has_tax_code"] is None:
        missing.append("has_tax_code")

    base = {
        "question": question,
        "params": params,
        "missing": missing,
        "assumptions": assumptions,
        "tax_saving": None,
        "result": None,
        "scenario_table": None,
        "report_html": None,
        "follow_up_question": None,
    }

    # 只有年收入（无应纳税所得额）：情景表 + 追问，绝不算精确数。
    if params["taxable_income"] is None and params["annual_income"] is not None:
        rows, scenario_assumptions = _scenario_table(params)
        follow_up = ("你的专项附加扣除大概多少，或者扣除基本减除、专项扣除、"
                     "专项附加扣除后，扣除个人养老金和税优健康险之前的"
                     "应纳税所得额大概是多少？")
        if "has_tax_code" in missing:
            follow_up = ("扣除个人养老金和税优健康险之前的应纳税所得额大概"
                         "是多少，税优健康险是否有税优识别码？")
        out = {**base,
               "ok": False,
               "status": "scenario_only",
               "scenario_table": rows,
               "assumptions": assumptions + scenario_assumptions,
               "follow_up_question": follow_up,
               "message": ("年收入不是应纳税所得额，不能直接算出精确节税额；"
                           "以下为情景估算，以应纳税所得额为准。"),
               "notes": [_SCOPE_NOTE, _MIDYEAR_NOTE]}
        report = render_scenario_html(out)
        out["report_html"] = report
        out["review"] = report.review
        return out

    if missing:
        return {**base,
                "ok": False,
                "status": "needs_follow_up",
                "follow_up_question": _follow_up(missing),
                "message": "参数不全，先追问一句再测算，不猜测缺失金额。"}

    policies = params.get("health_policies")
    if params.get("health_effective_month") and isinstance(policies, list):
        policies = [dict(p) if isinstance(p, dict) else
                    {"premium": p,
                     "effective_month": params["health_effective_month"]}
                    for p in policies]
    elif params.get("health_effective_month") and policies is None:
        policies = [{"premium": params["health_premium"],
                     "effective_month": params["health_effective_month"]}]
    result = calculate(params["taxable_income"], params["pension_paid"],
                       params["health_premium"], params["has_tax_code"],
                       health_policies=policies)
    return {**base,
            "ok": True,
            "status": "calculated",
            "missing": [],
            "tax_saving": result["tax_saving"],
            "result": result,
            "report_html": result["report_html"],
            "review": result["review"],
            "message": _NO_PROMISE}
