"""保单整理报告 + 家庭保障年检报告（不存敏感数据版，纯标准库）。

备案未完成阶段的口径：
- 录入当场生成、关页面即删、不落库：本模块不写文件、不写数据库、不做任何持久化，
  每次调用只在内存里解析与渲染；报告与数据结构里明示不保存。
- 结构预留备案后落库：每条保单、汇总与返回结果都带 ``schema_version`` 与
  ``persist=False`` 字段，备案后落库时只需把 persist 改为 True 并接存储层，
  字段口径不用再改。

计算防错口径：
- 存量 / 流量不混减：保额是某一时点的存量，年缴保费是每年的流量；汇总与年检增减
  分开列示，绝不拿保费去减保额算「净保障」之类。
- 保费不重复计：同一张保单同时写了月缴与年缴时只计年缴一次；总保费（累计口径）
  单独列示，不并入年缴合计；汇总总额按保单逐张相加一次，不再叠加分类小计。
- 单位与四舍五入同源：所有金额先用 Decimal 换算成元（万=10000、千=1000），
  汇总在元口径上相加、只在展示时四舍五入（ROUND_HALF_UP）；万元展示由同一元值
  派生，表内同时给出元值可复算，不会出现「万元相加对不上」。
- 缺字段明示未计入、不猜：保额 / 保费 / 年限 / 险种抽不到就标未计入并从对应
  合计中剔除（合计只含已提供该字段的保单并注明份数）；全部缺失时合计为 None，
  不冒充 0。保费没写缴费频率时不默认年缴；保额没写单位且数值不足以判断量级时
  不默认万元 / 元。
- 日期边界：缴费年数含首期（2020 年起交 20 年，末次为 2039 年同日）；
  2 月 29 日起保的周年日 在非闰年落在 2 月 28 日；提醒以生成日为界，
  当天到期 / 缴费计入提醒（剩余 0 天），一年内（含第 365 天）标为临近。
- 年检只提示类别空缺、不推荐产品；无上年数据时明示未计入增减，不编造上年数字。
- 生成后全量过 consumer_review.review 审核层，返回修订稿与 findings。
"""
from __future__ import annotations

import html as _html
import re
from datetime import date, timedelta, timezone, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

try:  # 与 product_report 一致的导入方式（local-test 在 sys.path 上时）
    from hengce_core import consumer_review
except ImportError:  # 作为包内模块被相对导入时
    from . import consumer_review  # type: ignore

SCHEMA_VERSION = 1
PERSIST = False

AI_LABEL = ("本内容由 AI 生成，数据来自本次录入的保单信息，请以保险合同条款原文为准。")
PRIVACY_NOTE = ("隐私说明：本次录入的保单信息仅用于当场生成本报告，不保存、不落库；"
                "关闭页面后即删除、不再保留。如需留存，请自行下载或截图保存本报告。")
DISCLAIMER = ("本报告仅按本次录入信息整理已有保单，不构成投保建议，不推荐任何产品，"
              "不评价产品优劣；类别空缺提示只说明本次录入清单中未见该类别，"
              "可能只是未录入。保障责任与金额请以保险合同条款原文为准。")

NOT_COUNTED = "未计入"
# 年检类别空缺只看这四类家庭基础类别；只提示空缺，不延伸到具体产品。
CORE_CATEGORIES = ("重疾险", "医疗险", "寿险", "意外险")

# (标准险种, 别名...)：长别名在前，避免「增额终身寿险」被「寿险」截胡。
_CATEGORY_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("增额终身寿险", ("增额终身寿险", "增额寿险")),
    ("重疾险", ("重大疾病保险", "重大疾病险", "重疾险", "重疾")),
    ("医疗险", ("百万医疗保险", "百万医疗险", "百万医疗", "医疗保险", "医疗险", "住院医疗险")),
    ("防癌险", ("防癌保险", "防癌险")),
    ("护理险", ("长期护理保险", "护理保险", "护理险")),
    ("年金险", ("年金保险", "年金险", "养老年金")),
    ("寿险", ("定期寿险", "终身寿险", "人寿保险", "寿险")),
    ("意外险", ("意外伤害保险", "意外伤害险", "意外险")),
    ("教育金保险", ("教育金保险", "教育金")),
    ("家财险", ("家庭财产保险", "家财险")),
    ("车险", ("机动车保险", "车险")),
    ("旅行险", ("旅行保险", "旅行险", "旅游险")),
    ("责任险", ("责任保险", "责任险")),
)
_ALIAS_TO_CATEGORY = {alias: cat for cat, aliases in _CATEGORY_ALIASES for alias in aliases}
_CATEGORY_RE = re.compile("|".join(
    re.escape(a) for a in sorted(_ALIAS_TO_CATEGORY, key=len, reverse=True)))

_MEMBERS = ("爸爸", "妈妈", "父亲", "母亲", "本人", "配偶", "丈夫", "妻子", "先生", "太太",
            "儿子", "女儿", "孩子", "宝宝", "爷爷", "奶奶", "外公", "外婆", "全家")
_MEMBER_RE = re.compile("|".join(_MEMBERS))

_NUM = r"(?:\d[\d,]*(?:\.\d+)?|[零一二两三四五六七八九十百千万亿]+)"
_UNIT = r"(万元|万|千元|千|元|块)?"
_AMOUNT_RE_TAIL = rf"\s*(?:为|是|约|:|：)?\s*(?:各|每份)?\s*({_NUM})\s*{_UNIT}"

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}


# ---------------------------------------------------------------- 数字口径

def _cn_to_number(text: str) -> Optional[Decimal]:
    """简单中文数字：五十 / 六千 / 一万二千 / 二十。解析不了返回 None，不猜。"""
    if not text or any(ch not in _CN_DIGITS and ch not in _CN_UNITS for ch in text):
        return None
    total, section, digit = 0, 0, 0
    for ch in text:
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch in ("十", "百", "千"):
            section += (digit or 1) * _CN_UNITS[ch]
            digit = 0
        else:  # 万 / 亿：结算一节
            section = (section + digit) * _CN_UNITS[ch]
            total += section
            section, digit = 0, 0
    return Decimal(total + section + digit)


def _number_value(token: str) -> Optional[Decimal]:
    token = (token or "").replace(",", "").strip()
    if not token:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", token):
        return Decimal(token)
    return _cn_to_number(token)


def _amount_yuan(token: str, unit: Optional[str]) -> Optional[Decimal]:
    """金额 token + 单位 -> 元（Decimal）。中文数字自带万/亿时不重复乘单位。"""
    value = _number_value(token)
    if value is None:
        return None
    is_cn = not re.fullmatch(r"[\d,.]+", token or "")
    if unit in ("万", "万元"):
        if not (is_cn and token.endswith(("万", "亿"))):
            value *= 10000
    elif unit in ("千", "千元"):
        if not (is_cn and token.endswith(("千", "万", "亿"))):
            value *= 1000
    return value


def round_half_up(value, digits: int = 1) -> float:
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP))


def _money_out(value: Optional[Decimal]):
    """Decimal 元 -> 可 JSON 化的 int/float（分位四舍五入，只在此处收口）。"""
    if value is None:
        return None
    q = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(q) if q == q.to_integral_value() else float(q)


def fmt_yuan(value) -> str:
    if value is None:
        return NOT_COUNTED
    d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if d == d.to_integral_value():
        return f"{int(d):,} 元"
    return f"{d:,.2f} 元"


def fmt_wan(value) -> str:
    """万元展示由元值同源派生（四舍五入到 2 位），不单独取数。"""
    if value is None:
        return NOT_COUNTED
    wan = (Decimal(str(value)) / 10000).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{wan:,.2f} 万元"


def fmt_money(value) -> str:
    """大额同时给万元与元，读者可复算；小额只给元。"""
    if value is None:
        return NOT_COUNTED
    if abs(Decimal(str(value))) >= 10000:
        return f"{fmt_wan(value)}（{fmt_yuan(value)}）"
    return fmt_yuan(value)


def fmt_signed_money(value) -> str:
    if value is None:
        return NOT_COUNTED
    d = Decimal(str(value))
    if d == 0:
        return "0 元（无增减）"
    return ("+" if d > 0 else "-") + fmt_money(abs(d))


def _pct(part, whole, digits: int = 1) -> Optional[float]:
    if part is None or not whole:
        return None
    return round_half_up(Decimal(str(part)) * 100 / Decimal(str(whole)), digits)


def esc(value) -> str:
    return _html.escape("" if value is None else str(value), quote=True)


# ---------------------------------------------------------------- 日期口径

def add_years(d: date, years: int) -> date:
    """周年日：2 月 29 日在非闰年落到 2 月 28 日（不顺延到 3 月 1 日）。"""
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 2 月 29 日 -> 非闰年 2 月 28 日
        return d.replace(year=d.year + years, day=28)


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _next_month_day(month: int, day: int, today: date) -> Optional[date]:
    """每年 M 月 D 日的下一次（含今天）；2 月 29 日非闰年按 2 月 28 日。"""
    for year in (today.year, today.year + 1):
        cand = _safe_date(year, month, day) or (
            date(year, 2, 28) if (month, day) == (2, 29) else None)
        if cand is not None and cand >= today:
            return cand
    return None


# ---------------------------------------------------------------- 一句话抽参

def _mask(text: str, span: tuple[int, int]) -> str:
    return text[:span[0]] + " " * (span[1] - span[0]) + text[span[1]:]


def _search_amount(work: str, pattern: str):
    """按 pattern 找金额，返回 (元 Decimal 或 None, 匹配, 单位是否缺失)。"""
    m = re.search(pattern, work)
    if not m:
        return None, None, False
    token, unit = m.group(1), m.group(2)
    return _amount_yuan(token, unit), m, unit is None


def _parse_segment(segment: str, category: Optional[str], alias: str,
                   member_hint: str, count: int) -> dict:
    notes: list[str] = []
    work = segment

    # 总保费先摘走（累计口径），防止被当成年缴重复计入。
    total_premium, m, _ = _search_amount(
        work, rf"(?:总保费|累计保费|保费合计|总共交|一共交|共交保费){_AMOUNT_RE_TAIL}")
    if m:
        work = _mask(work, m.span())

    # 保额：关键词式 > 反写式 > 险种后金额简写。无单位且量级不明时不猜。
    coverage, m, unit_missing = _search_amount(
        work, rf"(?:保额|保险金额|保障额度|保障金额){_AMOUNT_RE_TAIL}")
    if m and unit_missing and coverage is not None and coverage < 10000:
        notes.append("保额未标注单位（万/元不明），保额未计入，不作猜测")
        coverage = None
    if not m:
        coverage, m, _ = _search_amount(
            work, rf"({_NUM})\s*(万元|万|千元|千)\s*(?:的)?(?:保额|保障额度|保障金额)")
    if not m and alias:
        coverage, m, _ = _search_amount(
            work, rf"^{re.escape(alias)}\s*(?:的)?\s*({_NUM})\s*(万元|万|千元|千|元)")
        if m:
            notes.append("险种后金额按保额计入")
    if m:
        work = _mask(work, m.span())

    # 保费：趸交 / 月缴 / 年缴 / 未写频率，四种口径分开，绝不叠加。
    single_premium = monthly_premium = annual_premium = premium_unknown_freq = None
    value, m, _ = _search_amount(
        work, rf"(?:趸交|一次性交清|一次性交|一次交清)(?:保费)?{_AMOUNT_RE_TAIL}")
    if m:
        single_premium, work = value, _mask(work, m.span())
    value, m, _ = _search_amount(
        work, rf"(?:月缴|每月交|按月交|月保费|每月保费){_AMOUNT_RE_TAIL}")
    if not m:
        value, m, _ = _search_amount(work, rf"({_NUM})\s*(万元|万|千元|千|元|块)\s*(?:元)?\s*/\s*月")
    if m:
        monthly_premium, work = value, _mask(work, m.span())
    value, m, _ = _search_amount(
        work, rf"(?:年缴|每年交|按年交|年保费|保费每年|每年保费|一年交|每年缴){_AMOUNT_RE_TAIL}")
    if not m:
        value, m, _ = _search_amount(
            work, rf"({_NUM})\s*(万元|万|千元|千|元|块)\s*(?:元)?\s*(?:/\s*年|每年)")
    if m:
        annual_premium, work = value, _mask(work, m.span())
    value, m, _ = _search_amount(work, rf"(?:保费){_AMOUNT_RE_TAIL}")
    if m:
        premium_unknown_freq, work = value, _mask(work, m.span())

    if annual_premium is not None and monthly_premium is not None:
        notes.append("同时写了年缴与月缴，年缴合计只计年缴一次，月缴未重复计入")
        if monthly_premium * 12 != annual_premium:
            notes.append("月缴×12 与年缴不一致，以年缴为准，请核对录入")
    elif annual_premium is None and monthly_premium is not None:
        annual_premium = monthly_premium * 12
        notes.append("年缴保费按月缴×12 换算")
    if premium_unknown_freq is not None and annual_premium is None and single_premium is None:
        notes.append("保费未标注缴费频率（年缴/月缴不明），年缴合计未计入，不作猜测")

    # 年限：缴费年限与保障年限分开抽，不互相冒充。
    pay_years = term_years = coverage_end_age = None
    term_label = ""
    m = re.search(rf"(?:交费期|缴费期|交费|缴费|交|缴)\s*({_NUM})\s*年", work) or \
        re.search(rf"({_NUM})\s*年\s*(?:交费期|缴费期|交清|交)", work)
    if m:
        v = _number_value(m.group(1))
        pay_years = int(v) if v is not None and v == v.to_integral_value() and v > 0 else None
        work = _mask(work, m.span())
    if single_premium is not None and pay_years is None:
        pay_years = 1
    m = re.search(rf"(?:保障至|保至|保到|保障到)\s*({_NUM})\s*岁", work)
    if m:
        v = _number_value(m.group(1))
        coverage_end_age = int(v) if v is not None else None
        work = _mask(work, m.span())
    if re.search(r"终身保障|保障终身|保终身|终身寿险|增额终身寿险", segment):
        term_label = "终身"
    else:
        m = re.search(rf"(?:保险期间|保障期间|保障期|保障|保)\s*({_NUM})\s*年", work)
        if m:
            v = _number_value(m.group(1))
            term_years = int(v) if v is not None and v == v.to_integral_value() and v > 0 else None

    # 日期：按就近关键词定用途；用途不明或日期无效的明示未计入。
    start_date = expiry_date = next_payment_date = None
    payment_month_day = ""
    for dm in re.finditer(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", segment):
        d = _safe_date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)))
        if d is None:
            notes.append(f"录入日期 {dm.group(0)} 无效，未计入")
            continue
        window = segment[max(0, dm.start() - 12):dm.end() + 12]
        if re.search(r"到期|期满|满期", window):
            expiry_date = expiry_date or d
        elif re.search(r"下次缴费|下次交费|续期缴费|缴费日|交费日", window):
            next_payment_date = next_payment_date or d
        elif re.search(r"投保|生效|起保|购买|起期", window):
            start_date = start_date or d
        else:
            notes.append(f"日期 {d.isoformat()} 未标注用途（投保/缴费/到期不明），未计入")
    mm = re.search(r"每年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", segment)
    if mm:
        month, day = int(mm.group(1)), int(mm.group(2))
        if _safe_date(2024, month, day) is not None:  # 2024 闰年，允许 2 月 29 日
            payment_month_day = f"{month:02d}-{day:02d}"
        else:
            notes.append(f"每年 {month} 月 {day} 日无效，未计入缴费提醒")

    # 成员以险种前紧贴的称呼为准；段尾可能带下一张保单的成员词，不能覆盖。
    member = member_hint
    if not member:
        mm = _MEMBER_RE.search(segment)
        if mm:
            member = mm.group()

    missing: list[str] = []
    if category is None:
        missing.append("险种")
    if coverage is None:
        missing.append("保额")
    if annual_premium is None and single_premium is None:
        missing.append("年缴保费")
    if pay_years is None:
        missing.append("缴费年限")
    if term_years is None and not term_label and coverage_end_age is None and expiry_date is None:
        missing.append("保障年限")

    return {
        "schema_version": SCHEMA_VERSION,
        "persist": PERSIST,
        "category": category,
        "member": member or "",
        "count": count,
        "coverage_yuan": _money_out(coverage),
        "annual_premium_yuan": _money_out(annual_premium),
        "monthly_premium_yuan": _money_out(monthly_premium),
        "single_premium_yuan": _money_out(single_premium),
        "premium_unknown_freq_yuan": _money_out(premium_unknown_freq),
        "total_premium_yuan": _money_out(total_premium),
        "pay_years": pay_years,
        "term_years": term_years,
        "term_label": term_label,
        "coverage_end_age": coverage_end_age,
        "start_date": start_date.isoformat() if start_date else "",
        "expiry_date": expiry_date.isoformat() if expiry_date else "",
        "next_payment_date": next_payment_date.isoformat() if next_payment_date else "",
        "payment_month_day": payment_month_day,
        "missing_fields": missing,
        "notes": notes,
    }


def parse_policies(question: str) -> list[dict]:
    """从一句话抽多张保单：以险种词为锚切分，每段抽保额/保费/年限/日期。

    抽不到的字段为 None 并记入 missing_fields；金额统一换算为元。
    无险种词但写了保额/保费的，按未标注险种的保单计入，不猜险种。
    """
    text = re.sub(r"\s+", "", question or "")
    if not text:
        return []
    anchors = list(_CATEGORY_RE.finditer(text))
    policies: list[dict] = []

    if not anchors:
        for chunk in re.split(r"[；;。\n]", text):
            if chunk and re.search(r"保额|保费|保险", chunk):
                policies.append(_parse_segment(chunk, None, "", "", 1))
        return policies

    segments: list[dict] = []
    for i, anchor in enumerate(anchors):
        end = anchors[i + 1].start() if i + 1 < len(anchors) else len(text)
        segment = text[anchor.start():end]
        prefix = text[:anchor.start()] if i == 0 else ""
        # 「50万重疾险」式反写：金额紧贴在险种前，归这张保单。
        amount_before = re.search(rf"({_NUM})\s*(万元|万|千元|千)\s*的?$",
                                  text[max(0, anchor.start() - 16):anchor.start()])
        if amount_before and "保额" not in segment:
            segment = amount_before.group() + "保额" + segment
        elif i == 0 and prefix and re.search(r"保额|保费", prefix) \
                and not re.search(r"[；;。]", prefix):
            segment = prefix + segment  # 「保额50万的重疾险」字段在险种前
        # 成员与份数在险种前（爸爸的重疾险 / 两份重疾险）。
        lookback = text[max(0, anchor.start() - 12):anchor.start()]
        member_m = _MEMBER_RE.search(lookback)
        count = 1
        count_m = re.search(rf"({_NUM})\s*(?:份|张)\s*(?:的)?$", lookback)
        if count_m:
            v = _number_value(count_m.group(1))
            if v is not None and v == v.to_integral_value() and 1 < v <= 20:
                count = int(v)
        segments.append({
            "segment": segment,
            "category": _ALIAS_TO_CATEGORY[anchor.group()],
            "alias": anchor.group(),
            "member": member_m.group() if member_m else "",
            "count": count,
        })

    for seg in segments:
        policy = _parse_segment(seg["segment"], seg["category"], seg["alias"],
                                seg["member"], seg["count"])
        if seg["count"] > 1 and re.search(r"每份|各", seg["segment"]):
            # 每份口径：展开成逐张，金额逐张计入（不是重复计，是确实有这么多张）。
            for _ in range(seg["count"]):
                policies.append({**policy, "count": 1,
                                 "missing_fields": list(policy["missing_fields"]),
                                 "notes": list(policy["notes"])})
        else:
            if seg["count"] > 1 and not re.search(r"共|合计|总共", seg["segment"]):
                policy["notes"].append(
                    "标注了份数但金额口径（每份/合计）未标注，金额按录入数值计入一次，未乘份数")
            policies.append(policy)
    return policies


# ---------------------------------------------------------------- 汇总（同源）

def summarize(policies: list[dict]) -> dict:
    """汇总只算一次：分类小计与总额都从同一批保单的元值相加，不叠加小计。"""
    by_category: dict[str, dict] = {}
    for p in policies:
        key = p["category"] or "未标注险种"
        bucket = by_category.setdefault(key, {
            "category": key, "count": 0,
            "coverage_yuan": None, "coverage_known_count": 0, "coverage_missing_count": 0,
            "annual_premium_yuan": None,
            "annual_premium_known_count": 0, "annual_premium_missing_count": 0,
        })
        bucket["count"] += p["count"]
        if p["coverage_yuan"] is None:
            bucket["coverage_missing_count"] += p["count"]
        else:
            bucket["coverage_known_count"] += p["count"]
            bucket["coverage_yuan"] = (bucket["coverage_yuan"] or 0) + p["coverage_yuan"]
        if p["annual_premium_yuan"] is None:
            bucket["annual_premium_missing_count"] += p["count"]
        else:
            bucket["annual_premium_known_count"] += p["count"]
            bucket["annual_premium_yuan"] = \
                (bucket["annual_premium_yuan"] or 0) + p["annual_premium_yuan"]

    category_summary = list(by_category.values())
    known_coverage = [p["coverage_yuan"] for p in policies if p["coverage_yuan"] is not None]
    known_premium = [p["annual_premium_yuan"] for p in policies
                     if p["annual_premium_yuan"] is not None]
    return {
        "schema_version": SCHEMA_VERSION,
        "persist": PERSIST,
        "policy_count": sum(p["count"] for p in policies),
        "categories_present": [c for c in by_category if c != "未标注险种"],
        "category_summary": category_summary,
        "category_coverage_yuan": {b["category"]: b["coverage_yuan"]
                                   for b in category_summary},
        # 存量：各险种保额的算术合计（不同险种责任不同，不代表总保障）。
        "total_coverage_yuan": _money_out(
            sum((Decimal(str(v)) for v in known_coverage), Decimal(0))) if known_coverage else None,
        "coverage_known_count": sum(p["count"] for p in policies if p["coverage_yuan"] is not None),
        "coverage_missing_count": sum(p["count"] for p in policies if p["coverage_yuan"] is None),
        # 流量：每年要交的保费合计，与保额存量分开，永不相减。
        "annual_premium_yuan": _money_out(
            sum((Decimal(str(v)) for v in known_premium), Decimal(0))) if known_premium else None,
        "annual_premium_known_count": sum(
            p["count"] for p in policies if p["annual_premium_yuan"] is not None),
        "annual_premium_missing_count": sum(
            p["count"] for p in policies if p["annual_premium_yuan"] is None),
    }


# ---------------------------------------------------------------- 年检：上年对比

def _previous_summary(previous) -> Optional[dict]:
    if not previous or not isinstance(previous, dict):
        return None
    if isinstance(previous.get("summary"), dict):
        previous = previous["summary"]
    return previous or None


def _prev_category_coverage(prev: dict) -> tuple[dict, bool]:
    """返回 (险种->保额, 是否为完整快照)。完整快照里没出现的险种按 0 计，
    否则没出现只代表上年没提供该项，未计入增减，不冒充 0。"""
    complete = isinstance(prev.get("categories_present"), list)
    out: dict = {}
    if isinstance(prev.get("category_coverage_yuan"), dict):
        out.update(prev["category_coverage_yuan"])
    for bucket in prev.get("category_summary") or []:
        if isinstance(bucket, dict) and bucket.get("category"):
            out[bucket["category"]] = bucket.get("coverage_yuan")
    return out, complete


def compare_summaries(current: dict, previous) -> Optional[dict]:
    """与上年同口径对比：保额（存量）与年缴保费（流量）分开算增减。

    无上年数据返回 None；上年或今年某项缺失时该项增减未计入，不把缺失当 0
    （上年为完整快照且某险种未出现时，该险种上年保额按 0 计并注明）。
    """
    prev = _previous_summary(previous)
    if prev is None:
        return None
    rows: list[dict] = []

    def add(metric: str, kind: str, cur, old, note: str = "", money: bool = True):
        delta = pct = None
        if cur is None:
            note = (note + "；" if note else "") + "今年该项未计入，增减未计入"
        elif old is None:
            note = (note + "；" if note else "") + "上年该项未提供，增减未计入"
        else:
            delta = _money_out(Decimal(str(cur)) - Decimal(str(old))) if money else cur - old
            if old == 0:
                note = (note + "；" if note else "") + "上年为 0，不计算增减百分比"
            else:
                pct = _pct(delta, old)
        rows.append({"metric": metric, "kind": kind, "current": cur, "previous": old,
                     "delta": delta, "delta_pct": pct, "note": note, "money": money})

    add("保单份数", "份数", current["policy_count"],
        prev.get("policy_count", prev.get("count")), money=False)
    prev_cats, complete = _prev_category_coverage(prev)
    cur_cats = current["category_coverage_yuan"]
    for cat in sorted(set(cur_cats) | set(prev_cats),
                      key=lambda c: (CORE_CATEGORIES.index(c)
                                     if c in CORE_CATEGORIES else 99, c)):
        old = prev_cats.get(cat)
        note = ""
        if cat not in prev_cats and complete:
            old, note = 0, "上年清单中未见该险种，上年保额按 0 计"
        cur = cur_cats.get(cat)
        if cat not in cur_cats:
            cur, note = 0, (note + "；" if note else "") + "今年清单中未见该险种，今年保额按 0 计"
        add(f"{cat}保额", "存量", cur, old, note)
    add("保额算术合计", "存量", current["total_coverage_yuan"],
        prev.get("total_coverage_yuan", prev.get("coverage_yuan")),
        "各险种保额相加仅为算术合计，不同险种责任不同")
    add("年缴保费合计", "流量（每年）", current["annual_premium_yuan"],
        prev.get("annual_premium_yuan", prev.get("annual_premium")))
    return {"schema_version": SCHEMA_VERSION, "persist": PERSIST, "rows": rows}


# ---------------------------------------------------------------- 年检：提醒与空缺

def _policy_label(p: dict, index: int) -> str:
    who = f"{p['member']}的" if p["member"] else ""
    return f"{who}{p['category'] or '未标注险种'}（第 {index} 张）"


def _derived_expiry(p: dict) -> Optional[date]:
    if p["expiry_date"]:
        return date.fromisoformat(p["expiry_date"])
    if p["start_date"] and p["term_years"]:
        return add_years(date.fromisoformat(p["start_date"]), p["term_years"])
    return None


def build_reminders(policies: list[dict], today: date) -> list[dict]:
    """到期 / 缴费提醒清单：日期推不出的明示未计入具体日期，不编造。"""
    reminders: list[dict] = []
    for i, p in enumerate(policies, 1):
        label = _policy_label(p, i)
        # 缴费提醒
        pay_date: Optional[date] = None
        pay_note = ""
        if p["single_premium_yuan"] is not None:
            pay_note = "趸交，无续期缴费"
        elif p["next_payment_date"]:
            pay_date = date.fromisoformat(p["next_payment_date"])
            if pay_date < today:
                pay_note = "已过录入的下次缴费日，请核实是否已缴"
        elif p["payment_month_day"]:
            month, day = (int(x) for x in p["payment_month_day"].split("-"))
            pay_date = _next_month_day(month, day, today)
            pay_note = "按每年缴费月日推算"
        elif p["start_date"] and p["pay_years"]:
            start = date.fromisoformat(p["start_date"])
            upcoming = [add_years(start, k) for k in range(p["pay_years"])
                        if add_years(start, k) >= today]
            if upcoming:
                pay_date = upcoming[0]
                pay_note = "按投保日周年推算"
            else:
                pay_note = (f"按录入推算缴费期已结束"
                            f"（末次 {add_years(start, p['pay_years'] - 1).isoformat()}）")
        if pay_date is not None:
            reminders.append({"type": "缴费", "policy": label, "date": pay_date.isoformat(),
                              "days_left": (pay_date - today).days, "note": pay_note})
        else:
            reminders.append({"type": "缴费", "policy": label, "date": "",
                              "days_left": None,
                              "note": pay_note or "缴费日期未提供，未计入具体提醒日期"})
        # 到期提醒
        expiry = _derived_expiry(p)
        if expiry is not None:
            days = (expiry - today).days
            note = ("已到期，请核实保障是否延续" if days < 0 else
                    "一年内到期" if days <= 365 else "到期日在一年以后")
            if not p["expiry_date"]:
                note += "；到期日按投保日+保障年限推算"
            reminders.append({"type": "到期", "policy": label, "date": expiry.isoformat(),
                              "days_left": days, "note": note})
        elif p["term_label"] == "终身":
            reminders.append({"type": "到期", "policy": label, "date": "",
                              "days_left": None, "note": "终身保障，无到期日"})
        elif p["coverage_end_age"]:
            reminders.append({"type": "到期", "policy": label, "date": "",
                              "days_left": None,
                              "note": f"保障至 {p['coverage_end_age']} 岁，"
                                      "未提供出生日期，未计入具体到期日"})
        else:
            reminders.append({"type": "到期", "policy": label, "date": "",
                              "days_left": None,
                              "note": "到期信息未提供，未计入具体提醒日期"})
    reminders.sort(key=lambda r: (r["date"] == "", r["date"], r["type"]))
    return reminders


def gap_hints(policies: list[dict]) -> list[dict]:
    """类别空缺提示：只说清单里未见哪类，不推荐产品、不判断够不够。"""
    if not policies:
        return []
    present = {p["category"] for p in policies if p["category"]}
    unknown = sum(p["count"] for p in policies if not p["category"])
    hints = []
    for cat in CORE_CATEGORIES:
        if cat not in present:
            note = f"本次录入清单中未见{cat}类别"
            if unknown:
                note += f"（另有 {unknown} 张未标注险种，待确认后可能改变此提示）"
            note += "；可能只是未录入，仅提示类别空缺"
            hints.append({"category": cat, "note": note})
    return hints


# ---------------------------------------------------------------- HTML 渲染

_CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f1e8;color:#22312b;
font-family:"PingFang SC","Microsoft YaHei",system-ui,sans-serif;line-height:1.65}
main{max-width:960px;margin:0 auto;padding:28px 20px 48px}
.ai-label{background:#17352c;color:#f1ecdf;border-radius:10px;padding:10px 16px;font-size:14px}
.privacy{background:#fbf4dd;border:1px dashed #cbb26a;border-radius:10px;padding:10px 14px;margin:12px 0}
h1{font-family:"Songti SC","SimSun",serif;font-size:30px;margin:22px 0 4px;color:#17352c}
h2{font-size:20px;margin:34px 0 12px;color:#17352c;border-left:4px solid #b08d3e;padding-left:10px}
.sub{color:#5c6b63;font-size:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0}
.kpi{background:#fffefb;border:1px solid #e5dfd3;border-radius:14px;padding:14px 16px}
.kpi .k{font-size:13px;color:#7a857c}.kpi .v{font-size:20px;font-weight:700;color:#17352c;word-break:break-all}
.card{background:#fffefb;border:1px solid #e5dfd3;border-radius:14px;padding:16px 18px;margin:12px 0}
.missing{color:#8a6d1f;background:#fbf4dd;border:1px dashed #cbb26a;border-radius:10px;padding:10px 14px}
table{border-collapse:collapse;width:100%;background:#fffefb;font-size:14px}
th,td{border:1px solid #e5dfd3;padding:9px 11px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#efe9da;color:#17352c}
.bar-row{display:flex;align-items:center;gap:10px;margin:8px 0;font-size:14px}
.bar-label{flex:0 0 110px;text-align:right;color:#17352c;font-weight:600}
.bar-track{flex:1;background:#e9e2d0;border-radius:6px;height:20px;overflow:hidden}
.bar-fill{display:block;height:100%;background:#2e6b4f;border-radius:6px}
.bar-value{flex:0 0 auto;color:#22312b}
.timeline{list-style:none;padding:0;margin:0}
.timeline li{display:flex;gap:14px;padding:10px 0;border-bottom:1px dashed #ddd5c2}
.timeline .dot{flex:0 0 12px;width:12px;height:12px;border-radius:50%;background:#b08d3e;margin-top:7px}
.timeline .lab{flex:0 0 180px;font-weight:700;color:#17352c}
footer{margin-top:40px;font-size:13px;color:#5c6b63;border-top:1px solid #ddd5c2;padding-top:16px}
.bar-fill.c0{background:#2e6b4f}.bar-fill.c1{background:#b08d3e}.bar-fill.c2{background:#5c7a8a}
.bar-fill.c3{background:#8a5c7a}.bar-fill.c4{background:#7a8a5c}.bar-fill.c5{background:#a05c4f}
""" + "".join(f".bar-fill.w{w}{{width:{w}%}}" for w in range(101))

_BAR_COLORS = ("#2e6b4f", "#b08d3e", "#5c7a8a", "#8a5c7a", "#7a8a5c", "#a05c4f")


def _premium_cell(p: dict) -> str:
    parts = []
    if p["annual_premium_yuan"] is not None:
        parts.append(f"年缴 {fmt_yuan(p['annual_premium_yuan'])}")
        if p["monthly_premium_yuan"] is not None:
            parts.append(f"（月缴 {fmt_yuan(p['monthly_premium_yuan'])}）")
    elif p["single_premium_yuan"] is not None:
        parts.append(f"趸交 {fmt_yuan(p['single_premium_yuan'])}（不计入年缴合计）")
    elif p["premium_unknown_freq_yuan"] is not None:
        parts.append(f"保费 {fmt_yuan(p['premium_unknown_freq_yuan'])}"
                     f"（频率未标注，年缴{NOT_COUNTED}）")
    else:
        parts.append(NOT_COUNTED)
    if p["total_premium_yuan"] is not None:
        parts.append(f"总保费 {fmt_money(p['total_premium_yuan'])}（累计口径，不并入年缴）")
    return "<br>".join(esc(x) for x in parts)


def _term_cell(p: dict) -> str:
    parts = []
    parts.append(f"交 {p['pay_years']} 年" if p["pay_years"] else f"缴费年限{NOT_COUNTED}")
    if p["term_label"]:
        parts.append("保障终身")
    elif p["term_years"]:
        parts.append(f"保障 {p['term_years']} 年")
    elif p["coverage_end_age"]:
        parts.append(f"保障至 {p['coverage_end_age']} 岁")
    elif p["expiry_date"]:
        parts.append(f"{p['expiry_date']} 到期")
    else:
        parts.append(f"保障年限{NOT_COUNTED}")
    return "<br>".join(esc(x) for x in parts)


def _policy_table(policies: list[dict]) -> str:
    if not policies:
        return ('<p class="missing">未识别到保单信息：请按「险种 + 保额 + 年缴保费 + '
                '缴费年限」录入，例如「重疾险保额50万年缴6000元交20年」。'
                '未识别内容未计入任何汇总，不作猜测。</p>')
    rows = []
    for i, p in enumerate(policies, 1):
        missing = "、".join(p["missing_fields"]) if p["missing_fields"] else "无"
        rows.append(
            f"<tr><td>{i}</td><td>{esc(p['member'] or '未标注')}</td>"
            f"<td>{esc(p['category'] or '未标注险种（未计入险种汇总）')}"
            + (f" ×{p['count']}" if p["count"] > 1 else "") + "</td>"
            f"<td>{esc(fmt_money(p['coverage_yuan']))}</td>"
            f"<td>{_premium_cell(p)}</td><td>{_term_cell(p)}</td>"
            f"<td>{esc(missing)}</td></tr>")
        for note in p["notes"]:
            rows.append(f'<tr><td></td><td colspan="6" class="sub">'
                        f'第 {i} 张说明：{esc(note)}。</td></tr>')
    return ("<table><tr><th>#</th><th>成员</th><th>险种</th><th>保额（存量）</th>"
            "<th>保费</th><th>年限</th><th>缺失字段（未计入）</th></tr>"
            + "".join(rows) + "</table>")


def _category_table(summary: dict) -> str:
    if not summary["category_summary"]:
        return f'<p class="missing">无已识别保单，按险种汇总{NOT_COUNTED}。</p>'
    rows = []
    for b in summary["category_summary"]:
        cov = fmt_money(b["coverage_yuan"])
        if b["coverage_missing_count"]:
            cov += f"（另 {b['coverage_missing_count']} 张保额未计入）"
        prem = fmt_yuan(b["annual_premium_yuan"]) + "/年" \
            if b["annual_premium_yuan"] is not None else NOT_COUNTED
        if b["annual_premium_missing_count"]:
            prem += f"（另 {b['annual_premium_missing_count']} 张年缴未计入）"
        rows.append(f"<tr><td>{esc(b['category'])}</td><td>{b['count']} 张</td>"
                    f"<td>{esc(cov)}</td><td>{esc(prem)}</td></tr>")
    total_cov = fmt_money(summary["total_coverage_yuan"])
    total_prem = fmt_yuan(summary["annual_premium_yuan"]) + "/年" \
        if summary["annual_premium_yuan"] is not None else NOT_COUNTED
    rows.append(f"<tr><th>合计</th><th>{summary['policy_count']} 张</th>"
                f"<th>{esc(total_cov)}</th><th>{esc(total_prem)}</th></tr>")
    return ("<table><tr><th>险种</th><th>张数</th><th>保额汇总（存量）</th>"
            "<th>年缴保费汇总（流量）</th></tr>" + "".join(rows) + "</table>"
            '<p class="sub">口径：保额是某一时点的存量，年缴保费是每年的流量，两者分开列示、'
            '不相减。保额合计为各险种保额的算术相加，不同险种保障责任不同，'
            '不代表总保障。缺失字段的保单不计入对应合计，合计旁已注明未计入张数；'
            '金额先换算为元再相加，万元为同源派生展示。</p>')


def _structure_chart(summary: dict) -> str:
    buckets = summary["category_summary"]
    if not buckets:
        return f'<p class="missing">无已识别保单，保障结构图{NOT_COUNTED}。</p>'
    known = [b["coverage_yuan"] for b in buckets if b["coverage_yuan"] is not None]
    top = max(known) if known else None
    total = summary["total_coverage_yuan"]
    rows = []
    for i, b in enumerate(buckets):
        value = b["coverage_yuan"]
        # 条宽走 CSS 类（w0–w100）不用行内 style，站点 CSP 下也能显示。
        width = 0 if value is None or not top else int(round_half_up(
            Decimal(str(value)) * 100 / Decimal(str(top)), 0))
        share = _pct(value, total)
        label = fmt_money(value) + (f"，占算术合计 {share:.1f}%" if share is not None else "")
        if value is None:
            label = f"保额{NOT_COUNTED}"
        rows.append(
            f'<div class="bar-row"><span class="bar-label">{esc(b["category"])}</span>'
            f'<span class="bar-track"><span class="bar-fill w{width} '
            f'c{i % len(_BAR_COLORS)}"></span></span>'
            f'<span class="bar-value">{esc(label)}</span></div>')
    return ('<div class="card"><div><strong>保障结构（按险种保额，条长按最大险种缩放）</strong></div>'
            + "".join(rows)
            + '<p class="sub">占比分母为各险种保额的算术合计，仅用于看结构，'
              '不同险种责任不同、不可互相替代。</p></div>')


def _timeline(policies: list[dict]) -> str:
    if not policies:
        return f'<p class="missing">无已识别保单，缴费时间轴{NOT_COUNTED}。</p>'
    items = []
    for i, p in enumerate(policies, 1):
        label = _policy_label(p, i)
        if p["single_premium_yuan"] is not None:
            detail = "趸交一次缴清，无后续缴费时间轴"
            if p["start_date"]:
                detail += f"（投保日 {p['start_date']}）"
        elif p["start_date"] and p["pay_years"]:
            start = date.fromisoformat(p["start_date"])
            last = add_years(start, p["pay_years"] - 1)
            detail = (f"{start.isoformat()} 起交，共 {p['pay_years']} 期，"
                      f"末次缴费 {last.isoformat()}（含首期）")
        elif p["pay_years"]:
            detail = (f"共交 {p['pay_years']} 年（第 1 年至第 {p['pay_years']} 年）；"
                      "起缴日期未提供，未计入具体日期")
        else:
            detail = f"缴费年限未提供，时间轴{NOT_COUNTED}"
        expiry = _derived_expiry(p)
        if expiry is not None:
            detail += f"；到期 {expiry.isoformat()}"
        elif p["term_label"] == "终身":
            detail += "；终身保障，无到期日"
        items.append(f'<li><span class="dot"></span><span class="lab">{esc(label)}</span>'
                     f'<span>{esc(detail)}</span></li>')
    return '<ul class="timeline">' + "".join(items) + "</ul>"


def _comparison_html(comparison: Optional[dict], previous_given: bool) -> str:
    if comparison is None:
        reason = "上年汇总为空" if previous_given else "无上年数据"
        return (f'<p class="missing">{reason}：与上年的增减{NOT_COUNTED}，不编造上年数字。'
                '如需年检对比，请传入上年汇总（previous）后重新生成。</p>')
    rows = []
    for r in comparison["rows"]:
        if r["money"]:
            cur, old = fmt_money(r["current"]), fmt_money(r["previous"])
            delta = fmt_signed_money(r["delta"])
        else:
            cur = NOT_COUNTED if r["current"] is None else f"{r['current']} 张"
            old = NOT_COUNTED if r["previous"] is None else f"{r['previous']} 张"
            delta = NOT_COUNTED if r["delta"] is None else \
                f"{'+' if r['delta'] > 0 else ''}{r['delta']} 张"
        if r["delta_pct"] is not None:
            delta += f"（{'+' if r['delta_pct'] > 0 else ''}{r['delta_pct']:.1f}%）"
        rows.append(f"<tr><td>{esc(r['metric'])}</td><td>{esc(r['kind'])}</td>"
                    f"<td>{esc(old)}</td><td>{esc(cur)}</td><td>{esc(delta)}</td>"
                    f"<td>{esc(r['note'] or '—')}</td></tr>")
    return ("<table><tr><th>指标</th><th>口径</th><th>上年</th><th>今年</th>"
            "<th>增减</th><th>说明</th></tr>" + "".join(rows) + "</table>"
            '<p class="sub">保额（存量）与年缴保费（流量）分别与上年同口径比较，不混减；'
            '上年或今年某项缺失时增减未计入，不把缺失当 0。</p>')


def _reminders_html(reminders: list[dict]) -> str:
    if not reminders:
        return f'<p class="missing">无已识别保单，到期 / 缴费提醒{NOT_COUNTED}。</p>'
    rows = []
    for r in reminders:
        when = r["date"] or f"日期{NOT_COUNTED}"
        if r["days_left"] is not None:
            when += f"（{'今天' if r['days_left'] == 0 else f'还有 {r['days_left']} 天'}）" \
                if r["days_left"] >= 0 else f"（已过 {-r['days_left']} 天）"
        rows.append(f"<tr><td>{esc(r['type'])}</td><td>{esc(r['policy'])}</td>"
                    f"<td>{esc(when)}</td><td>{esc(r['note'])}</td></tr>")
    return ("<table><tr><th>类型</th><th>保单</th><th>日期</th><th>说明</th></tr>"
            + "".join(rows) + "</table>")


def _gap_html(hints: list[dict], policies: list[dict]) -> str:
    if not policies:
        return f'<p class="missing">无已识别保单，类别空缺{NOT_COUNTED}判断。</p>'
    if not hints:
        return ('<p>本次录入清单中，重疾险、医疗险、寿险、意外险四类均有记录，'
                '未见类别空缺。此提示只看类别是否出现，不判断保额是否足够。</p>')
    items = "".join(f"<li>{esc(h['note'])}。</li>" for h in hints)
    return (f"<ul>{items}</ul>"
            '<p class="sub">以上仅提示类别空缺，不推荐任何产品；'
            '是否需要补充、补充多少，请结合家庭情况自行判断。</p>')


_KIND_ALIASES = {
    "organize": "organize", "policy_organize": "organize", "整理": "organize",
    "保单整理": "organize", "保单整理报告": "organize",
    "annual": "annual", "annual_check": "annual", "year_check": "annual",
    "年检": "annual", "家庭保障年检": "annual", "年检报告": "annual",
    "家庭保障年检报告": "annual",
}


def generate(question: str, kind: str = "organize", previous=None,
             previous_summary=None, today: Optional[date] = None, model=None) -> dict:
    """生成保单整理 / 家庭保障年检报告。

    kind: "organize"（保单整理）或 "annual"（家庭保障年检），中文别名亦可。
    previous: 上年汇总（本函数上次返回的 summary 或整个返回 dict 均可），
              仅年检使用；不传则明示无上年数据。
    today: 生成日（提醒与到期判断的基准），默认北京时间今天；测试可注入。
    返回 dict 含 report_html / ai_label / review_findings / privacy_note，
    以及 policies / summary / comparison / reminders / gap_hints，
    全部带 schema_version 与 persist=False，不落库。
    """
    normalized = _KIND_ALIASES.get(str(kind).strip())
    if normalized is None:
        raise ValueError(f"未知报告类型：{kind}（可选 organize / annual）")
    if previous is None:
        previous = previous_summary
    if today is None:
        today = datetime.now(timezone(timedelta(hours=8))).date()

    policies = parse_policies(question)
    summary = summarize(policies)
    comparison = compare_summaries(summary, previous) if normalized == "annual" else None
    reminders = build_reminders(policies, today) if normalized == "annual" else []
    hints = gap_hints(policies) if normalized == "annual" else []

    title = "保单整理报告" if normalized == "organize" else "家庭保障年检报告"
    annual_premium_text = fmt_yuan(summary["annual_premium_yuan"]) + "/年" \
        if summary["annual_premium_yuan"] is not None else NOT_COUNTED
    if summary["annual_premium_missing_count"]:
        annual_premium_text += f"（{summary['annual_premium_missing_count']} 张未计入）"
    kpis = [
        ("已识别保单", f"{summary['policy_count']} 张"),
        ("保额算术合计（存量）", fmt_money(summary["total_coverage_yuan"])
         + (f"（{summary['coverage_missing_count']} 张未计入）"
            if summary["coverage_missing_count"] else "")),
        ("年缴保费合计（流量）", annual_premium_text),
        ("涉及险种", "、".join(summary["categories_present"]) or "未标注"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="k">{esc(k)}</div><div class="v">{esc(v)}</div></div>'
        for k, v in kpis)

    body = (
        f"<h1>{esc(title)}</h1>"
        f'<p class="sub">按本次录入信息当场整理 · 生成日期 {today.isoformat()}</p>'
        f'<div class="privacy">{esc(PRIVACY_NOTE)}</div>'
        f'<div class="kpis">{kpi_html}</div>'
        "<h2>保单清单</h2>" + _policy_table(policies)
        + "<h2>按险种汇总</h2>" + _category_table(summary)
        + "<h2>保障结构图</h2>" + _structure_chart(summary)
        + "<h2>缴费时间轴</h2>" + _timeline(policies)
    )
    if normalized == "annual":
        body += ("<h2>与上年对比（同口径）</h2>"
                 + _comparison_html(comparison, previous is not None)
                 + "<h2>到期 / 缴费提醒清单</h2>" + _reminders_html(reminders)
                 + "<h2>类别空缺提示</h2>" + _gap_html(hints, policies))

    html_text = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{_CSS}</style></head><body><main>"
        f'<div class="ai-label">{esc(AI_LABEL)}</div>'
        + body
        + f"<footer><p>{esc(DISCLAIMER)}</p><p>{esc(PRIVACY_NOTE)}</p>"
          f"<p>AI 生成内容 · 报告生成日期：{today.isoformat()} · "
          "数据来自本次录入，未保存、不落库。</p></footer>"
          "</main></body></html>")

    result = consumer_review.review(html_text, model=model)
    return {
        "schema_version": SCHEMA_VERSION,
        "persist": PERSIST,
        "kind": normalized,
        "generated_on": today.isoformat(),
        "policies": policies,
        "summary": summary,
        "comparison": comparison,
        "reminders": reminders,
        "gap_hints": hints,
        "report_html": result["revised"],
        "ai_label": AI_LABEL,
        "review_findings": result["findings"],
        "review_ok": result["ok"],
        "privacy_note": PRIVACY_NOTE,
    }
