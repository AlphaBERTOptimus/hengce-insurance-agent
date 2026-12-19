"""家庭缺口页的留言校验和自动回复路由。

只做规则和检索前的分流，不调用外部模型，也不把留言或问题写进日志。
"""
from __future__ import annotations

import re

MESSAGE_MAX = 400
NAME_MAX = 20
PHONE_MAX = 40
WECHAT_MAX = 20
PREFERRED_CHANNELS = ("phone", "wechat", "email")
CHANNEL_LABELS = {"phone": "手机", "wechat": "微信", "email": "邮箱"}
ASK_MAX = 200
ASK_DAY_MAX = 10
ASK_SESSION_MAX = 6
ORG_TYPES = ("", "保险经纪", "保险代理", "保险公司", "银行", "其他")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

DECLINE_TEXT = "这里不给出购买指令。登录后的工作台可看产品库匹配参考，不构成投保建议，最终方案由持牌经纪人判断。这个问题也可以点「给我留言」。"
FAMILY_TEXT = "这里不收集家庭收入、负债或健康情况。案例请只在工作台里用虚构数字试算。需要联系可以点「给我留言」。"
NONE_TEXT = "这个问题超出自动回复的范围。可以点「给我留言」，由经办人稍后回复。"
LIMIT_TEXT = "今天的自动回复次数已用完。可以点「给我留言」，由经办人稍后回复。"

_DECLINE = ("推荐", "哪款好", "哪款适合", "买什么", "怎么买", "帮我选", "选一款", "买一款", "投保建议", "性价比", "配置方案", "给家人买")
_FAMILY = re.compile(r"(我|客户|家人|本人).{0,6}(收入|负债|病史|身份证|手机|体检|健康)")
_FAQ = (
    (("存在哪", "存在哪里", "保存在", "上传", "隐私", "数据处理", "本地"),
     "案例保存在这台浏览器里，换浏览器不会自动带过去。计算和生成 PDF 时，当前案例会发送到服务器，按确定的规则计算，不调用大模型。留言的联系方式另外存在服务器上，只用于回复这条留言和沟通试用合作。不要输入客户的真实身份或健康情况。完整说明在数据处理说明。"),
    (("试用", "收费", "标价", "多少钱", "要不要登录", "需要登录"),
     "页面上的测算不需要登录。导出 PDF 需要登录，并使用报告额度或专业版。打开介绍页可以体验虚构家庭。想谈试用合作，可以点「给我留言」。"),
    (("怎么用", "如何使用", "工作台", "优先事项", "确认版", "草稿", "虚构案例", "导出"),
     "工作台有四块：家庭总览、优先事项、情景分析、报告确认。可以先载入虚构案例，再按当前资料计算。优先事项由经办人手动排列，系统不按缺口金额排序。页面上的测算可以直接看。导出 PDF 要等经办人核对，并需登录和报告额度或专业版。修改输入后，已确认的版本会失效。"),
)
_CONCEPTS = (
    (("等待期", "观察期"),
     "等待期是合同里约定的一段时间。在这段时间里发生保险事故，通常不按保险金给付。具体天数以该产品条款原文为准，这里不判断某一单赔不赔。"),
    (("犹豫期",),
     "犹豫期是合同约定的一段可以解除合同的时间。具体天数以该产品条款原文为准。"),
    (("责任免除", "免责", "不赔"),
     "责任免除是合同写明不承担给付责任的情形。以条款原文为准，这里不判断某个具体情况赔不赔。"),
    (("免赔",),
     "免赔额是约定由被保险人自行承担的金额或比例。具体数字以条款原文为准。"),
    (("现金价值", "退保"),
     "现金价值是解除合同时合同约定可能退回的金额，以条款和现金价值表为准。这里不估算收益，也不比较产品。"),
)


def _clean(value, limit: int) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    if _CONTROLS.search(value):
        return None
    text = value.strip()
    if len(text) > limit:
        return None
    return text


def normalize_phone(value: str) -> str | None:
    """中国大陆 11 位手机号；接受空格、横线、括号和 +86 前缀，返回纯数字。"""
    digits = re.sub(r"[\s\u3000\-+()（）]", "", value or "")
    if digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    return digits if re.fullmatch(r"1[3-9]\d{9}", digits) else None


def valid_wechat(value: str) -> bool:
    """微信号基本格式：字母开头，6-20 位字母、数字、下划线或横线。"""
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]{5,19}", value or ""))


def validate_contacts(data: dict, email_problem, require: bool = True):
    """手机、微信、邮箱至少填一个（require 时）。返回字段 dict 或错误说明。

    旧版单栏 contact 兼容：按格式归类到手机/邮箱/微信。
    preferred 为偏好渠道；所选渠道没填时自动落到第一个已填渠道。
    """
    phone_raw = _clean(data.get("phone", ""), PHONE_MAX)
    wechat = _clean(data.get("wechat", ""), WECHAT_MAX)
    email = _clean(data.get("email", ""), 320)
    legacy = _clean(data.get("contact", ""), 80)
    preferred = _clean(data.get("preferred", ""), 10)
    if phone_raw is None or wechat is None or email is None or legacy is None or preferred is None:
        return None, "有栏目过长或格式不正确。"
    if legacy and not (phone_raw or wechat or email):
        if normalize_phone(legacy):
            phone_raw = legacy
        elif "@" in legacy:
            email = legacy
        else:
            wechat = legacy
    if phone_raw and not wechat and not normalize_phone(phone_raw) and valid_wechat(phone_raw):
        wechat, phone_raw = phone_raw, ""  # 旧版「手机或微信」单栏兼容
    phone = ""
    if phone_raw:
        phone = normalize_phone(phone_raw) or ""
        if not phone:
            return None, "手机号请填 11 位中国大陆号码。"
    if wechat and not valid_wechat(wechat):
        return None, "微信号请填字母开头的 6 到 20 位微信号。"
    if email:
        email = email.lower()
        if email_problem(email):
            return None, "请填写有效的邮箱。"
    if require and not (phone or wechat or email):
        return None, "请至少留一个联系方式：手机、微信或邮箱。"
    filled = {"phone": phone, "wechat": wechat, "email": email}
    if preferred not in PREFERRED_CHANNELS or not filled.get(preferred):
        preferred = next((c for c in PREFERRED_CHANNELS if filled[c]), "")
    summary = "；".join(f"{CHANNEL_LABELS[c]} {filled[c]}" for c in PREFERRED_CHANNELS if filled[c])
    if preferred:
        summary += f"（优先{CHANNEL_LABELS[preferred]}）"
    return {**filled, "preferred": preferred, "contact_summary": summary}, None


def validate_message(data: dict, email_problem) -> tuple[dict | None, str | None]:
    """返回可保存的字段，或一句不含来信正文的错误说明。"""
    if not isinstance(data, dict):
        return None, "请按页面上的栏目填写。"
    if data.get("consent") is not True:
        return None, "请先勾选联系方式的使用说明。"
    name = _clean(data.get("name", ""), NAME_MAX)
    body = _clean(data.get("body", ""), MESSAGE_MAX)
    org = _clean(data.get("org_type", ""), 20)
    if name is None or body is None or org is None:
        return None, "有栏目过长或格式不正确。"
    contacts, problem = validate_contacts(data, email_problem)
    if problem:
        return None, problem
    if not body:
        return None, "请填写留言内容。"
    if org not in ORG_TYPES:
        return None, "请重新选择机构类型。"
    return {"name": name, **contacts, "body": body, "org_type": org}, None


def message_fingerprint(email: str, phone: str, body: str, wechat: str = "") -> str:
    def squash(text: str) -> str:
        return re.sub(r"[\s\u3000]+", "", text).lower()

    contact = re.sub(r"[\s\u3000\-+()（）]", "", phone).lower()
    return "|".join((squash(email), contact, squash(wechat), squash(body)))


def prepare_ask(question: str) -> dict:
    """分流一个问题。search 为真时，调用方可以附加知识库原文，仍然不能调用模型。"""
    text = question.strip()
    if any(word in text for word in _DECLINE):
        return {"mode": "decline", "answer": DECLINE_TEXT, "search": False, "leave_message": True}
    if _FAMILY.search(text) and not any(word in text for word in ("演示", "工作台", "虚构", "怎么用", "如何使用")):
        return {"mode": "decline", "answer": FAMILY_TEXT, "search": False, "leave_message": True}
    concept = ""
    for keys, answer in _CONCEPTS:
        if any(key in text for key in keys):
            concept = answer
            break
    for keys, answer in _FAQ:
        if any(key in text for key in keys) and not concept:
            return {"mode": "faq", "answer": answer, "search": False, "leave_message": True}
    if concept:
        return {"mode": "excerpt", "answer": concept, "search": True, "leave_message": True}
    return {"mode": "search", "answer": "", "search": True, "leave_message": True}
