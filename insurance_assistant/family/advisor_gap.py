"""客户经理视角的单人保险缺口测算。

与 family/gap.py 的家庭三口径模型并行使用：本模块面向客户经理单客户
快速测算，5 个险种（寿险/年金/重疾/医疗/意外）、8 个槽位、确定性公式、
纯文字输出。所有金额以万元计，逐项列式，不估算。
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

from .gap import round_up_100k

REQUIRED = ("annual_income", "annual_expense", "retire_age")
OPTIONAL = ("life_cov", "annuity_paid", "ci_cov", "med_cov", "acc_cov")
SLOTS = REQUIRED + OPTIONAL

KINDS = (
    ("life", "寿险"),
    ("annuity", "年金"),
    ("ci", "重疾"),
    ("medical", "医疗"),
    ("accident", "意外"),
)

# 槽位别名（用于从一句话里按标签抽取）
_ALIASES = {
    "annual_income": ("个人年收入", "年收入", "收入"),
    "annual_expense": ("家庭年生活支出", "年生活支出", "年支出", "支出"),
    "retire_age": ("预计退休年龄", "退休年龄", "退休"),
    "life_cov": ("现有寿险保额", "寿险保额", "寿险"),
    "annuity_paid": ("年金已交保费", "年金保费", "年金"),
    "ci_cov": ("现有重疾保额", "重疾保额", "重疾"),
    "med_cov": ("现有医疗保额", "医疗保额", "医疗"),
    "acc_cov": ("现有意外险保额", "意外保额", "意外"),
}

ASK_TEXT = (
    "请您输入客户的个人年收入、个人/家庭年生活支出、预计退休年龄、"
    "现有寿险保额、年金已交保费、现有重疾保额、现有医疗保额、现有意外险保额。"
    "其中个人年收入、个人/家庭年生活支出、预计退休年龄为必填项。"
)

DISCLAIMER = (
    "温馨提示：以上测算基于您提供的信息及通用模型，仅供营销参考，"
    "不构成投保建议或收益承诺；具体保障方案以产品条款及客户实际情况为准。"
)


def _to_wan(value) -> Decimal:
    """50 / 50万 / 500000元 / 50w / 8千 / 8000元 → 万元。单位跟在数字后面。"""
    if value is None:
        raise ValueError("empty")
    text = str(value).strip().lower().replace("，", "").replace(",", "").replace(" ", "")
    m = re.search(r"(-?\d+(?:\.\d+)?)(亿|万元|万|w|千元|千|元|块)?", text)
    if not m:
        raise ValueError(f"bad number: {value!r}")
    number = Decimal(m.group(1))
    unit = m.group(2) or ""
    if unit in ("元", "块"):
        number = number / Decimal(10000)
    elif unit in ("千", "千元"):
        number = number / Decimal(10)
    elif unit == "亿":
        number = number * Decimal(10000)
    elif unit in ("万", "万元", "w"):
        pass
    elif abs(number) >= 10000:
        number = number / Decimal(10000)
    return number


def extract_slots(text: str) -> dict:
    """从一句话里按标签抽取槽位；无标签时按话术顺序兜底。"""
    found: dict = {}
    compact = re.sub(r"\s+", "", text)
    for slot, aliases in _ALIASES.items():
        for alias in aliases:
            m = re.search(
                re.escape(alias) + r"[为是:：]?(-?\d+(?:\.\d+)?)(亿|万元|万|w|千元|千|元|块)?",
                compact,
                flags=re.I,
            )
            if not m and slot == "retire_age":
                m = re.search(r"(-?\d+(?:\.\d+)?)\s*岁" + re.escape(alias), compact)
            if m:
                try:
                    token = m.group(1) if m.lastindex == 1 else m.group(1) + (m.group(2) or "")
                    found[slot] = _to_wan(token)
                except ValueError:
                    pass
                break
    if found:
        return found
    numbers = re.findall(r"-?\d+(?:\.\d+)?", compact.replace("万", "").replace("w", ""))
    if len(numbers) >= 3:
        order = SLOTS
        return {slot: _to_wan(n) for slot, n in zip(order, numbers)}
    return {}


def validate(slots: dict, *, age: int | None = None) -> list[str]:
    """返回校验错误文案列表；空列表表示通过。"""
    errors = []
    income = slots.get("annual_income")
    expense = slots.get("annual_expense")
    retire = slots.get("retire_age")
    if income is None or Decimal(income) <= 0:
        errors.append("个人年收入必须大于 0")
    elif Decimal(income) > 10000:
        errors.append("年收入超过 1 亿元，请确认是否填写正确（不阻断测算，回复「确认」继续）")
    if expense is None or Decimal(expense) <= 0:
        errors.append("家庭年生活支出必须大于 0")
    elif income is not None and Decimal(expense) > Decimal(income):
        errors.append("支出大于收入，请确认是否填写正确（不阻断测算，回复「确认」继续）")
    if retire is None:
        errors.append("预计退休年龄为必填项")
    else:
        r = int(retire)
        if not (50 <= r <= 70):
            errors.append("退休年龄需在 50–70 岁之间")
        elif age is not None and r <= age:
            errors.append("退休年龄需大于当前年龄")
    for slot in OPTIONAL:
        v = slots.get(slot)
        if v is not None and Decimal(v) < 0:
            errors.append("已有保额不能为负数")
    return errors


def missing_required(slots: dict) -> list[str]:
    return [s for s in REQUIRED if slots.get(s) is None]


def calculate(slots: dict, *, age: int) -> dict:
    """确定性公式，单位万元。缺口 = max(应备 − 已备, 0)，建议补充向上取整到 10 万。"""
    income = Decimal(slots["annual_income"])
    expense = Decimal(slots["annual_expense"])
    retire = int(slots["retire_age"])

    need = {
        "life": expense * (Decimal(retire) - Decimal(age)),
        "annuity": expense * Decimal("0.7") * (Decimal(85 - retire)),
        "ci": income * 3 + Decimal(30),
        "medical": Decimal(200),
        "accident": income * 10,
    }
    have = {
        "life": Decimal(slots.get("life_cov") or 0),
        "annuity": Decimal(slots.get("annuity_paid") or 0),
        "ci": Decimal(slots.get("ci_cov") or 0),
        "medical": Decimal(slots.get("med_cov") or 0),
        "accident": Decimal(slots.get("acc_cov") or 0),
    }
    items = {}
    for key, label in KINDS:
        gap = max(need[key] - have[key], Decimal(0))
        yuan_gap = int((gap * Decimal(10000)).to_integral_value(rounding=ROUND_HALF_UP))
        suggest = Decimal(round_up_100k(yuan_gap)) / Decimal(10000)
        ratio = (have[key] / need[key] * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if need[key] > 0 else Decimal("100.0")
        items[key] = {
            "label": label,
            "need": int(need[key]),
            "have": int(have[key]),
            "gap": int(gap),
            "suggest": int(suggest),
            "ratio": float(ratio),
        }
    return {"age": age, "items": items, "unit": "万元"}


# 校验样例（SKILL 原文）：35岁，收入50，支出20，60岁退休，寿险100/年金10/重疾30/医疗0/意外50
# → 寿险400、年金340、重疾150、医疗200、意外450
SAMPLE_SLOTS = {
    "annual_income": 50, "annual_expense": 20, "retire_age": 60,
    "life_cov": 100, "annuity_paid": 10, "ci_cov": 30, "med_cov": 0, "acc_cov": 50,
}
SAMPLE_EXPECTED = {"life": 400, "annuity": 340, "ci": 150, "medical": 200, "accident": 450}


def render_text(name: str, result: dict, *, products: dict | None = None) -> str:
    """按技能模板输出纯文字。products: {kind: "一行产品文案"}，缺省为暂无匹配。"""
    age = result["age"]
    lines = [f"【{name or '客户'} · 保险保障缺口测算结果】"]
    lines.append(f"测算依据：{age}岁｜年收入{int(result['_slots']['annual_income'])}万元"
                 f"｜家庭年支出{int(result['_slots']['annual_expense'])}万元｜预计{int(result['_slots']['retire_age'])}岁退休")
    reasons = {
        "life": "寿险用于防范身故导致家庭收入中断，保障家人生活及债务偿还。",
        "annuity": "年金用于补充退休后收入，结合养老规划分期配置。",
        "ci": "重疾用于覆盖治疗储备与患病期间的收入损失。",
        "medical": "医疗用于覆盖大额住院与治疗费用，保费低、杠杆高。",
        "accident": "意外用于防范意外身故与伤残带来的收入中断。",
    }
    for idx, (key, label) in enumerate(KINDS, 1):
        item = result["items"][key]
        lines.append(f"\n{idx}、{label}")
        if item["gap"] <= 0:
            lines.append(f"保障充足（应备{item['need']}万元，已备{item['have']}万元）")
            continue
        lines.append(f"保障缺口：{item['gap']}万元（应备{item['need']}万元，已备{item['have']}万元，已备占比{item['ratio']}%）")
        lines.append(f"建议补充：{item['suggest']}万元")
        row = (products or {}).get(key) or "暂无匹配产品，可在产品库中手工选择"
        lines.append(f"推荐产品：{row}")
        lines.append(f"说明：{reasons[key]}")
    lines.append("\n【保障建议】")
    order = ["medical", "accident", "ci", "life", "annuity"]
    gaps = [label for key, label in KINDS if result["items"][key]["gap"] > 0]
    if not gaps:
        lines.append("当前保障较为完善，建议定期检视。")
    else:
        ordered = [next(l for k, l in KINDS if k == key) for key in order if result["items"][key]["gap"] > 0]
        lines.append("建议按以下顺序完善保障：" + "→".join(ordered) + "。")
        lines.append("先补保费低、杠杆高的医疗与意外，再配置重疾、寿险，年金结合养老规划分期配置。")
    lines.append("\n如需调整参数，可直接告诉我，例如「退休年龄改为65岁重新测算」。")
    lines.append("\n" + DISCLAIMER)
    return "\n".join(lines)


def run(name: str, age: int, slots: dict) -> dict:
    result = calculate(slots, age=age)
    result["_slots"] = slots
    result["text"] = render_text(name, result)
    return result
