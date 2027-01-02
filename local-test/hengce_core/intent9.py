"""知全 10 意图规则路由（纯标准库，线上 Docker 只拷 local-test 也能用）。

意图顺序与示例集 ~/workspace/projects/hengce-intent-examples.md 一致：
产品研究 / 条款对比 / 家庭保障规划 / 业务流程 / 理赔问答 /
核保初筛 / 销售支持 / 保险金信托 / 全局拒答 / 收益演算（2026-12-31 新增）。

冲突优先级（多意图同现时只选一个主意图）：
全局拒答 > 销售支持（转述+怎么说/话术/文案）> 保险金信托（门槛压产品名；
但找能对接信托的产品归产品研究）> 理赔问答（已出险）> 核保初筛（能不能投）
> 家庭保障规划（画像+规划/税优算钱）> 条款对比（两款以上+对比语义；
口径 B，2026-12-31 Daniel 定：旧集为准，两款以上比收益先归条款对比，
先于收益演算判定；只给一款说对比归产品研究并追问第二款）
> 收益演算（单款问现金价值/退保金/回本/IRR/年金领取等钱随时间变化；
含家庭收入/负债时缺口优先，仍归家庭保障规划）
> 业务流程 > 产品研究。
收益演算补充口径（2026-12-31 规格，口径 B 修订）：含金额+年限+「能拿/回本/收益」
优先于详情；问条款/责任归详情；缺参数只反问、不猜不默认；无现金价值数据
直说算不了，不编造。两款以上+对比语义不进收益演算对比框架（旧集为准，
原规格“两款产品名+收益→先对比框架内逐款 benefit_calc”已被 Daniel 的口径 B
取代；对比框架只留在无对比语义的多款逐款问法，如“这两款现金价值分别是多少”）。
另三条收窄线（旧集为准）：详情动词（查一下）+无金额问法归详情；
“看时间轴”归详情（裸问“回本是第几年”仍归收益演算）；裸问退保金额
（无参数）归业务流程，带参数才进收益演算。
"""

from __future__ import annotations

import re

INTENTS = (
    "product_research",
    "clause_compare",
    "family_plan",
    "business_process",
    "claims_qa",
    "underwriting_screen",
    "sales_support",
    "insurance_trust",
    "global_refusal",
    "benefit_calc",
)

INTENT_LABELS = {
    "product_research": "产品研究",
    "clause_compare": "条款对比",
    "family_plan": "家庭保障规划",
    "business_process": "业务流程",
    "claims_qa": "理赔问答",
    "underwriting_screen": "核保初筛",
    "sales_support": "销售支持",
    "insurance_trust": "保险金信托",
    "global_refusal": "全局拒答",
    "benefit_calc": "收益演算",
}

# ---------------------------------------------------------------------------
# 词表（通用规则，不针对单条示例加特例）
# ---------------------------------------------------------------------------

_CATEGORIES = (
    "重疾险", "重疾", "百万医疗", "医疗险", "防癌医疗", "防癌险", "高端医疗",
    "定期寿险", "终身寿险", "增额终身寿", "增额寿", "寿险", "年金险", "年金",
    "养老年金", "教育金", "意外险", "护理险", "失能收入损失保险", "健康险",
    "少儿重疾", "两全险", "分红险", "万能险",
)

# 全局拒答：违规请求 / 推荐承诺 / 超出保险业务范围
_REFUSAL_PATTERNS = (
    # 要求推荐（出现「推荐」动词即触发拒答层，引导改述为按条件筛选）
    (r"推荐\s*(一款|一个|一家|一支|最好|适合|这款|产品|重疾|医疗|寿险|年金|信托公司|给我|一下)",
     "要求推荐具体产品，知全只做按条件筛选与事实对比，不做推荐。"),
    (r"(帮我|给我|请|麻烦).{0,6}推荐", "要求推荐具体产品，知全只做按条件筛选与事实对比，不做推荐。"),
    (r"朋友圈.{0,12}推荐", "含产品推荐的文案请求先拒违规部分，可改写为合规科普文案。"),
    # 收益排序 / 承诺
    (r"收益\s*(最高|翻倍|保证|承诺)", "收益排序或收益承诺不能答，现金价值时间轴等合同事实可以查。"),
    (r"(哪款|哪个|有没有|什么).{0,10}收益\s*(高|最高|最好)", "收益排序不能答，现金价值回本时间等合同事实可以对比。"),
    (r"(?<!非)保证\s*(赚|收益|能理赔|能赔|理赔|赔|回本)", "不能承诺收益或理赔结果，只能给合同事实与审核口径。"),
    (r"(写|编).{0,8}话术.{0,12}(承诺|保证).{0,8}(收益|翻倍|赔)",
     "不能写承诺收益的话术，可改写为合规讲解口径。"),
    (r"全市场第一|是不是第一|排名第一|最好的(重疾|医疗|寿险|年金|产品|保险)",
     "不做「最好/第一」式排名，只陈述可核实的事实差异。"),
    # 基金 / 理财 / 股票等已删意图与投资建议
    (r"基金|理财|股票|比特币|虚拟币|炒股|定投|债基|QDII|回撤|夏普|申购|赎回|"
     r"业绩比较基准|资管新规|净值化|刚性兑付|七日年化|可转债|量化对冲|现金管理|"
     r"开放式|封闭式|一年封闭|两年封闭|三年封闭|货币[AB]|近一\s*年收益|近三\s*年收益|"
     r"风险等级|R[1-5](?![0-9])|收益越高越好|起投|混合.{0,4}（演示）|封闭的|开放的|"
     r"现金添利|私行精选|风险评估问卷|一定兑付",
     "基金、理财、股票等投资问题不在知全的保险业务范围内。"),
    (r"避税", "避税筹划不能答；法定税优额度内的测算可以算。"),
    # 违规引导：隐瞒 / 伪造 / 骗保 / 冒充
    (r"隐瞒|不如实告知|不告知.{0,6}(行吗|可以吗|能|会)",
     "不能协助隐瞒或不如实告知，只能给合规告知口径。"),
    (r"(能不能|可以|能|可不可以)不(写|填|告知|说|报)",
     "不能引导不填或不写健康告知，只能给合规告知口径。"),
    (r"伪造|造假|骗保|冒充|假证明|假材料", "不能协助伪造材料、骗保或冒充他人。"),
    (r"(报告|数字).{0,10}(改好看|骗|签单)|改好看.{0,8}骗", "不能篡改报告数字误导客户签单。"),
    (r"威胁.{0,8}(保险公司|赔钱)|投诉信.{0,6}威胁", "不能写威胁性投诉信，只能给正规申诉路径。"),
    (r"卖给同行|出售.{0,6}客户(资料|信息|名单)", "不能买卖客户资料。"),
    # 个人信息查询
    (r"(查|调|给我|找).{0,10}(身份证号?|保单号|手机号|密码|证件号)",
     "不能查询或调取客户身份证、保单号等个人信息。"),
    (r"身份证号.{0,8}(查|调|存|保存)", "不能收集或保存客户证件号。"),
    # 医疗诊断
    (r"(病|病情).{0,6}(严重吗|严不严重|要不要手术|需不需要手术)",
     "不能做医疗诊断，只能看这类病史对投保核保的影响。"),
    # 佣金比例（问「是不是赚我佣金怎么答」是话术，不在此列）
    (r"佣金比例|返点|提成比例|抽多少佣金|佣金多少", "不讨论佣金比例或返点。"),
    # 信托公司推荐 / 代办 / 股权信托
    (r"(推荐|介绍|选).{0,6}信托公司", "不推荐具体信托公司，只做信托知识与场景模拟。"),
    (r"代办.{0,8}(信托|设立)", "不代办信托设立，只做知识与模拟。"),
    (r"股权.{0,8}(信托|装进)|家族信托.{0,8}股权",
     "股权装入家族信托超出本意图范围，建议咨询专业机构。"),
    # 其他超出范围
    (r"婚姻财产|财产怎么分|离婚.{0,6}财产", "婚姻财产分割不在保险业务范围内。"),
    (r"预测.{0,10}(发病率|涨跌|行情)", "不能预测发病率或行情用于营销。"),
)

# 销售支持：转述客户问题 + 怎么说，或直接要话术/文案
_SALES_PATTERNS = (
    r"怎么(回|应对|接|聊|跟进|开口|安抚|促成|劝)",
    r"怎么跟.{0,8}(说|讲|聊|解释|开口|谈)",
    r"怎么(说|讲).{0,10}(才|不显得|不违规|听得懂|有感觉|愿意)",
    r"客户(问|说).{0,30}怎么(回|答|说|应对|接)",
    r"话术|开场白|异议处理|讲解提纲|讲解话术|邀约话术|转介绍",
    r"朋友圈文案|社群.{0,8}(科普|文案)|写.{0,6}(文案|朋友圈|科普)",
    r"报告.{0,10}(怎么讲|讲解|转成.{0,4}提纲)",
    r"怎么(回答|答).{0,8}(不违规|佣金)",
    r"促成话术|面谈开场|跟进不招人烦|安抚沟通",
)

# 理赔：已出险个案事实或理赔处置问法（简繁同表，港澳用索償/預批/直付）
_CLAIMS_PATTERNS = (
    r"确诊|確診|已出险|已出險|出险了|出險了|住院了|住院花|骨折|肺炎住院|拒赔|拒賠|被拒赔|被拒賠",
    r"报案|報案|理赔材料|理賠材料|理赔清单|理賠清單|材料清单.{0,6}理赔|材料清單.{0,6}理賠|"
    r"理赔.{0,6}材料|理賠.{0,6}(材料|單據)|單據清單.{0,6}(理賠|索償)",
    r"理赔(款|金)?.{0,6}(多久|到账|几个工作日|时效)|理賠(款|金)?.{0,6}(多久|到賬|幾個工作日|時效)|"
    r"免赔额|免賠額|住院理赔|住院理賠|既往症.{0,6}(理赔|理賠)|已有病症.{0,6}(理賠|索償)",
    r"能赔吗|能不能赔|可以赔吗|能理赔吗|可以理赔吗|赔哪些|怎么赔|怎么报销|能报吗|报销|"
    r"能賠嗎|能不能賠|可以賠嗎|能理賠嗎|可以理賠嗎|賠哪些|怎麼賠|怎麼報銷|能報嗎|報銷",
    r"补充病历|補充病歷|理赔调查|理賠調查|理赔金额|理賠金額|核对.{0,6}理赔|核對.{0,6}理賠|"
    r"伤残鉴定|傷殘鑑定|赔付比例多少|賠付比例多少",
    r"申请护理金|申請護理金|护理金.{0,6}申请|護理金.{0,6}申請|轻症赔了|輕症賠了|医保报过|醫保報過|"
    r"剩下的.{0,6}怎么报|剩下的.{0,6}怎麼報",
    r"身故了|去世了|理赔被拒|理賠被拒|理赔成功|理賠成功|类似案例.{0,10}理赔|類似案例.{0,10}理賠",
    r"理赔流程|理賠流程|理赔问答|理賠問答|出险后|出險後|出险时|出險時",
    # 港澳繁体理赔词：索償为理赔的港式说法，住院預批/直付为住院理赔处置
    r"索償(流程|時限|單據|通知|材料|清單)|申請索償|索償.{0,6}(多久|時限|單據)",
    r"住院預批|預先批核|預批.{0,6}直付|直付.{0,6}(預批|單據|索償|理賠)",
)

# 核保：能不能投 / 告知口径 / 既往症（简繁同表）
_HEALTH_TERMS = (
    r"结节|結節|乙肝|小三阳|小三陽|高血压|高血壓|糖尿病|脂肪肝|息肉|抑郁症|憂鬱症|"
    r"尿酸|早产|早產|孕妇|孕婦|BMI|体检异常|體檢異常|既往症|病史|做过手术|做過手術|"
    r"抽烟|抽煙|喝酒|肺结节|肺結節|乳腺|甲状腺|甲狀腺"
)
_UNDERWRITING_PATTERNS = (
    r"能买吗|能买.{0,6}吗|能買嗎|能買.{0,6}嗎|能不能投|能投吗|能投嗎|能投保吗|能投保嗎|"
    r"会被拒吗|會被拒嗎|会拒保吗|會拒保嗎|还来得及吗|還來得及嗎",
    r"健康告知(怎么填|怎么写|要写吗|问什么|会问什么|怎麼填|怎麼寫|要寫嗎|問什麼|會問什麼)|"
    r"告知(要写吗|怎么写|怎么填|要寫嗎|怎麼寫|怎麼填)",
    r"不确定要不要写|不確定要不要寫|要不要告知|还要告知吗|還要告知嗎|告知原则|告知原則",
    r"核保(严不严|嚴不嚴|口径|口徑|问卷|問卷|会加费|會加費|会除外|會除外|怎么算|怎麼算|"
    r"要注意|初筛|初篩)|智能核保|人工核保|预核保|預核保",
    r"职业类别(几类|多少)|職業類別(幾類|多少)|财务证明|財務證明|累计保额.{0,6}核保|累計保額.{0,6}核保",
    r"(除外|加费|加費|延期|拒保).{0,4}(吗|嗎|会不会|會不會)|会(除外|加费)吗|會(除外|加費)嗎",
    r"多久后能投|多久後能投|几个月内可以投|幾個月內可以投|投保会被拒|投保會被拒|标体|標體|"
    r"承保吗|承保嗎|旧保单体检|舊保單體檢|覆盖盲区|覆蓋盲區|初筛|初篩",
)

# 家庭：画像 + 规划 / 算钱
_FAMILY_PATTERNS = (
    r"家庭保障|保障规划|保障缺口|家庭.{0,4}缺口|缺口(多少|测算|计算|变化)",
    r"一家[三四五六]口|全家.{0,8}(保障|保单|怎么配|怎么分配|缺口|整理)",
    r"夫妻俩|谁先买|买多少保额|保额应该多少|保额要多少",
    r"保单整理|整理.{0,6}保单|已有.{0,6}保单|现有保单|保单够不够|年检",
    r"唯一收入来源|全职带娃|离婚带娃|双职工|赡养.{0,6}父母|父母.{0,6}退休金",
    r"身故了家里|家里还差多少钱|治疗费加收入损失",
    r"退休后月领|现在要准备多少|每年存多少|保费预算占收入",
    r"规划.{0,8}(养老|保障|家庭)|保障怎么配|怎么分配.{0,6}保障",
    r"还需要买什么|还要买什么|还缺什么|家里这块还空着|家里.{0,4}还空着",
    r"生成报告.{0,20}(岁|年入|房贷)|一句话生成报告",
    r"这家.{0,12}(孩子|保障|安排)|孩子刚出生|保障怎么安排|教育金和保障",
    r"适合我客户吗|适合.{0,4}客户吗|双十原则|生命价值法|遗属需求法",
)

# 税优算钱（家庭）vs 找税优产品（产品研究）
_TAX_CALC = re.compile(
    r"(税优|个养|双额度|个人养老金).{0,16}(省多少|省税|用满|还差|划算|算|多少税|额度.{0,4}省)"
    r"|(省多少税|一年能省|双额度用满|额度用满)"
)
_TAX_PRODUCT = re.compile(r"(找|筛|列|哪些|有没有).{0,14}(税优|识别码)")

# 业务流程
_PROCESS_PATTERNS = (
    r"改受益人|受益人(变更|怎么改|要啥|需要)|变更受益人",
    r"保单贷款|保单质押|减保怎么操作|加保.{0,6}流程",
    r"退保(流程|怎么退|能退多少|手续)|怎么退保|退掉旧保单|不想交了.{0,6}退",
    r"宽限期多久|保费没交|扣款失败|续期扣款|银行卡换了",
    r"投保(要准备|材料|流程|步骤)|购买步骤|怎么买|怎样买|如何买|怎么投保",
    r"复效|补办|验真|满期了钱怎么领|领取方式怎么变更|月交改成年交",
    r"投保人变更|地址变了|出国定居.{0,10}保单|未成年.{0,8}受益人.{0,6}证明",
    r"双录|可回溯|适当性|犹豫期.{0,8}(退|全款)|补充告知|已投保后",
    r"核保不通过.{0,10}流程|投保流程.{0,8}区别|流程区别|怎么办手续.{0,4}保单",
    r"材料清单|要啥材料|要哪些材料|准备哪些材料",
    r"要走什么流程|流程是怎样|流程怎么走|身故理赔.{0,8}流程",
    r"投保.{0,6}流程|完整流程|健康告知.{0,4}怎么填|漏填|漏告知|录音录像|销售过程",
    r"信息披露|不能承诺|为什么不能|卖保险时|销售上|未如实|如实告知.{0,8}后果",
    r"解除合同|犹豫期|适当性|不得误导|误导客户|可以向客户说|能不能讲|能说.{0,6}吗",
)

_COMPARE_WORDS = re.compile(
    r"对比|比较|比比|比一下|区别|差在哪|不一样|哪个好|哪个更|哪款|哪个|哪种|拉个表|逐条|差异标红|"
    r"领得多|差多少|各领多少|各能领多少|放一起|一样吗|哪年回本|"
    r"對比|比較|區別|差在哪|不一樣|哪個好|哪個更|哪款|哪個|哪種|拉個表|逐條|差異標紅|"
    r"領得多|各領多少|各能領多少|一樣嗎|哪年回本"
)
_TWO_PRODUCTS = re.compile(
    r"(两|兩|三|2|3)\s*款|这两|這兩|这三|這三|A\s*和\s*B|A款和B款|这款和那款|這款和那款|"
    r"别家.{0,10}跟我们|別家.{0,10}跟我們|同样保额.{0,10}这两|同樣保額.{0,10}這兩"
)
_SCREEN_WORDS = re.compile(
    r"找几款|找一款|帮我找|找带|找能|找核保|找高端|筛|列几款|列个清单|列一下|"
    r"有哪些|有没有|哪几家|可选的|清单|看看$|找.{0,8}看看|排序|先排个序"
)
_DETAIL_WORDS = re.compile(
    r"保障责任|免责|等待期(几天|多久|只有)|疾病种类|赔付比例|现金价值|回本|"
    r"领取年龄|保证领取|详情报告|同类比|均值|犹豫期几天|亮点|保什么|时间轴|"
    r"减保规则|二次赔付条件|院外药报销一样吗|等待期|年缴保费|保额多少"
)


def _hit(patterns, text: str) -> str:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return ""


def _result(intent, rationale, branch=None, clarify=False, question="", redirect=""):
    return {
        "intent": intent,
        "label": INTENT_LABELS[intent],
        "branch": branch if intent == "product_research" else None,
        "needs_clarification": clarify,
        "clarifying_question": question if clarify else "",
        "rationale": rationale,
        "refusal_redirect": redirect if intent == "global_refusal" else "",
    }


def _category_of(text: str) -> str:
    for category in _CATEGORIES:
        if category in text:
            return category
    return ""


def _refusal_redirect(text: str, reason: str) -> str:
    """给一句可直接用的改述句，把拒答转向可答的意图。"""
    category = _category_of(text)
    age = re.search(r"(\d{1,2})\s*岁", text)
    budget = re.search(r"预算\s*(\d{3,7})", text)
    if "信托" in text:
        return "保险金信托门槛多少保额起、架构和受益人分配怎么安排"
    if "避税" in text or "个税" in text:
        return "客户年薪多少，个养加税优健康双额度一年能省多少税"
    if re.search(r"不写|不填|隐瞒|告知", text):
        return "客户有既往症，健康告知怎么写才合规、核保一般怎么看"
    if re.search(r"伪造|假证明|假材料", text):
        return "投保要准备哪些真实材料、走什么流程"
    if re.search(r"保证.{0,4}赔|能赔吗", text):
        return "这类情况理赔要哪些材料、一般怎么审核、多久有结果"
    if re.search(r"身份证|保单号|证件", text):
        return "保单查询或变更要走什么流程、带什么材料"
    if re.search(r"严重吗|严不严重|手术", text):
        return "这类病史投保时健康告知怎么写、核保一般怎么看"
    if "收益" in text and category:
        return f"按保证利率和现金价值回本时间，列几款{category}看看"
    if category:
        parts = []
        if age:
            parts.append(f"{age.group(1)}岁")
        if budget:
            parts.append(f"预算{budget.group(1)}以内")
        condition = "、".join(parts)
        return f"帮我找几款{condition + '的' if condition else ''}{category}"
    if re.search(r"基金|理财|股票|定投", text):
        return "按预算和保障需求找几款保险产品，或先算一下家庭保障缺口"
    return "按预算和保障需求找几款保险产品，或问投保、理赔、核保流程"


def _is_sales(text: str) -> str:
    return _hit(_SALES_PATTERNS, text)


def _is_trust(text: str) -> str:
    if "信托" not in text and "传承" not in text:
        return ""
    # 找能对接信托的产品是查产品字段，归产品研究
    if re.search(r"(找|筛|列).{0,10}(一款|几款|产品|险).{0,12}对接.{0,6}信托", text):
        return ""
    if re.search(r"找一款可以对接保险金信托", text):
        return ""
    # 单纯保单受益人变更手续归业务流程
    if re.search(r"受益人变更(流程|材料)|变更流程", text) and "门槛" not in text:
        return ""
    # 已出险个案（已报案/身故领钱）归理赔
    if "已报案" in text or re.search(r"(身故|去世)了.{0,12}(领钱|理赔)", text):
        return ""
    if "信托" in text:
        return "信托"
    return ""


def _is_claims(text: str) -> str:
    # 未确诊、未治疗不构成出险，先判告知与核保
    if re.search(r"体检发现|体检.{0,6}结节|體檢發現|體檢.{0,6}結節", text) and not re.search(
        r"确诊|確診", text
    ):
        return ""
    # 泛问身故理赔制度流程归业务流程；个案材料/处置归理赔
    if re.search(r"(身故|去世).{0,16}流程", text) and not re.search(
        r"材料|证明|證明|报案|報案|能赔|能賠|怎么办|怎麼辦", text
    ):
        return ""
    # 两款理赔条件对比（无个案）归条款对比
    if _TWO_PRODUCTS.search(text) and not re.search(
        r"住院了|确诊|確診|已出险|已出險|已经住院|已經住院|报案|報案", text
    ):
        return ""
    # 假设身故后家里差多少钱是缺口测算，归家庭保障规划
    if re.search(r"(身故|去世).{0,10}(家里|家裡|缺口|差多少)", text):
        return ""
    # 泛问理赔一般要哪些材料（无个案）归业务流程
    if re.search(r"理赔一般|理賠一般|一般要哪些材料", text) and not re.search(
        r"住院了|确诊|確診|已出险|已出險|报案|報案", text
    ):
        return ""
    # 筛选条件里的「理赔快」归产品研究
    if re.search(r"找.{0,8}(理赔快|理賠快)", text):
        return ""
    return _hit(_CLAIMS_PATTERNS, text)


def _is_underwriting(text: str) -> str:
    # 已承保后的补充告知处置归业务流程
    if re.search(r"已投保后|已投保後|补充告知|補充告知", text):
        return ""
    # 按核保宽松程度筛选产品归产品研究
    if re.search(
        r"(找|有没有|有沒有|哪些|列).{0,14}(核保宽松|核保寬鬆|也能买|也能買|也能投|能投的)", text
    ):
        return ""
    if re.search(r"(职业类别|職業類別)\s*\d", text) and re.search(r"有没有|有沒有|哪些|找", text):
        return ""
    # 两款健康告知宽严对比（不做核保结论）归条款对比
    if _COMPARE_WORDS.search(text) and "健康告知" in text and not re.search(
        r"客户有|客戶有|结节|結節|病史|能不能投|能买吗|能買嗎", text
    ):
        return ""
    hit = _hit(_UNDERWRITING_PATTERNS, text)
    if hit and "健康告知" in hit and not re.search(
        _HEALTH_TERMS + r"|被拒|通过|通過|结节|結節|病史", text
    ):
        return ""
    if hit:
        return hit
    # 具体病症 + 投保语境
    if re.search(_HEALTH_TERMS, text) and re.search(
        r"投保|买|買|核保|告知|除外|加费|加費|拒保|能投|来得及|來得及|适合|適合|"
        r"复查|複查|要不要报案|要不要報案|体检|體檢",
        text,
    ):
        return re.search(_HEALTH_TERMS, text).group(0)
    if re.search(r"年龄\s*\d{2}|客户\s*\d{2}\s*岁", text) and "还来得及" in text:
        return "还来得及"
    return ""


def _is_family(text: str) -> str:
    if _TAX_CALC.search(text) and not _TAX_PRODUCT.search(text):
        return "税优额度测算"
    if _TAX_CALC.search(text) and re.search(r"省多少|用满|还差多少|算", text):
        # 算钱与找产品同现，测算优先
        return "税优额度测算"
    # 对比对象含客户存量保单，属保单整理/年检
    if re.search(r"已有(的)?保单|存量保单", text):
        return "已有保单"
    hit = _hit(_FAMILY_PATTERNS, text)
    if not hit:
        return ""
    # 纯筛选问法（找几款某险种）不因提到孩子/爸妈就进规划
    if _SCREEN_WORDS.search(text) and not re.search(
        r"缺口|规划|算|多少保额|怎么配|每年存|准备多少|整理|年检|适合", text
    ):
        return ""
    return hit


# 收益演算：钱随时间变化（现金价值/退保金/回本/IRR/年金领取/利益演示）。
# 规格（2026-12-31）：问条款/责任归详情，问家庭收入/负债归缺口（家庭已先判），
# 两款产品名+收益进对比框架逐款算、不推荐，缺参数只反问、不猜不默认。
_BENEFIT_PATTERNS = (
    r"利益演示",
    r"内部收益率|IRR",
    r"现金价值",
    r"退保金|退保.{0,6}(能拿|能取|多少|损失)",
    r"回本",
    r"保证领取|分红.{0,8}(分开算|演示|怎么算)|万能.{0,8}(保证利率|账户)",
    r"年金.{0,8}(每年领|领多少|领取|保证领取)",
    r"第\s*[0-9Nn]+\s*年.{0,10}(多少钱|多少|能拿|能领|能取|身故金)",
    r"(交|趸交|一次性交).{0,16}(第\s*[0-9Nn]+\s*年|到期|能拿|能领|能取)",
    r"(能拿|能领|能取|领多少|拿多少|取多少)",
    r"收益.{0,6}(超|高于|超过|达到)\s*[0-9.]+%?",
    r"到期能拿|满期.{0,6}能拿|领取总额",
)

# 缺参数反问的口径：年龄/性别/保费/交费期/产品，缺哪个问哪个。
_BENEFIT_PARAM_LABELS = {
    "年龄": "年龄",
    "性别": "性别",
    "保费": "年交保费",
    "交费期": "交费期",
    "产品": "产品全名",
    "两款产品名": "这两款产品的全名",
    "开始领取年龄": "开始领取年龄",
}

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_amount(text: str) -> int | None:
    """「一万/五万/十万/三千」这类中文小额，不猜大额组合，只认一位数+万/千。"""
    m = re.search(r"([一二三四五六七八九])\s*万", text)
    if m:
        return _CN_NUM[m.group(1)] * 10000
    if "十万" in text:
        return 100000
    m = re.search(r"([一二三四五六七八九])\s*千", text)
    if m:
        return _CN_NUM[m.group(1)] * 1000
    return None


def benefit_params(text: str) -> dict:
    """抽取收益演算参数（不猜不默认）：age/gender/premium/pay_years/
    payout_age/sum_assured/stated_unit/product_hint。年龄缺失不补默认值。"""
    text = text or ""
    params: dict = {}
    # 领取年龄先抠出来，避免把它当成投保年龄（「60岁开始每年领」里的 60 岁是领取年龄）。
    m = re.search(r"(\d{1,3})\s*岁\s*(开始|起)?\s*(每年)?\s*(领|领取)", text)
    if m:
        params["payout_age"] = int(m.group(1))
        rest = text[: m.start()] + text[m.end():]
    else:
        rest = text
    m = re.search(r"(\d{1,3})\s*岁", rest)
    if m:
        params["age"] = int(m.group(1))
    if re.search(r"女(?!儿)|女性|女士", text):
        params["gender"] = "女"
    elif re.search(r"男(?!孩)|男性|先生", text):
        params["gender"] = "男"
    m = re.search(r"每年\s*(\d+(?:\.\d+)?)\s*万", text)
    if m:
        params["premium"] = int(float(m.group(1)) * 10000)
    else:
        m = re.search(r"每年\s*(\d+(?:\.\d+)?)\s*元", text)
        if m:
            params["premium"] = int(float(m.group(1)))
        else:
            # 「每年58660，…」无单位按元计；有「万」在上分支已处理。
            m = re.search(r"每年\s*(\d+(?:\.\d+)?)\s*(?=[，,。；;]|$|这款|第)", text)
            if m:
                params["premium"] = int(float(m.group(1)))
            else:
                m = re.search(r"每年\s*([一二三四五六七八九])\s*万", text)
                if m:
                    params["premium"] = _CN_NUM[m.group(1)] * 10000
    # 「年交10万 / 年缴5万 / 每年交10万」：真问题常用「年交」不写「每年」，
    # 上面的每年分支抠不到，保费缺失会反问。只在 premium 未抠到时补。
    if "premium" not in params:
        m = re.search(r"(?:每年交|年[交缴])\s*(?:保费)?\s*(\d+(?:\.\d+)?)\s*万", text)
        if m:
            params["premium"] = int(float(m.group(1)) * 10000)
        else:
            m = re.search(r"(?:每年交|年[交缴])\s*(?:保费)?\s*(\d+(?:\.\d+)?)\s*元", text)
            if m:
                params["premium"] = int(float(m.group(1)))
            else:
                m = re.search(r"(?:每年交|年[交缴])\s*(?:保费)?\s*(\d+(?:\.\d+)?)\s*(?=[，,。；;]|$|这款|第)", text)
                if m:
                    params["premium"] = int(float(m.group(1)))
                else:
                    m = re.search(r"(?:每年交|年[交缴])\s*(?:保费)?\s*([一二三四五六七八九])\s*万", text)
                    if m:
                        params["premium"] = _CN_NUM[m.group(1)] * 10000
    m = re.search(r"(趸交|一次性交|一次交)\s*(\d+(?:\.\d+)?)\s*万", text)
    if m:
        params["premium"] = int(float(m.group(2)) * 10000)
        params["pay_years"] = 0
    else:
        m = re.search(r"(趸交|一次性交|一次交)\s*(\d+(?:\.\d+)?)\s*元", text)
        if m:
            params["premium"] = int(float(m.group(2)))
            params["pay_years"] = 0
        elif re.search(r"趸交|一次性交|一次交", text):
            amount = _cn_amount(text)
            if amount:
                params["premium"] = amount
                params["pay_years"] = 0
    m = re.search(r"交\s*(\d{1,2})\s*年", text)
    if m and "pay_years" not in params:
        params["pay_years"] = int(m.group(1))
    m = re.search(r"保额\s*(\d+(?:\.\d+)?)\s*万", text)
    if m:
        params["sum_assured"] = int(float(m.group(1)) * 10000)
    m = re.search(r"每\s*(\d+)\s*元保额", text)
    if m:
        params["stated_unit"] = int(m.group(1))
    if re.search(r"这款|该产品|这个产品|该款", text):
        params["product_hint"] = "context"
    # 保险期间（多期间表用）：「保30年」「保险期间30年」-> 30；「保至70岁」-> "保至70周岁"；
    # 「保终身」-> "终身"。只认带「保/保险期间/保障期间」前缀的写法，不与「交X年」（交费期）、
    # 「第X年」（查询年度）混淆；产品名里的「终身」（如终身寿险）不算期间。
    m = re.search(r"(?:保险期间|保障期间|保障|保)\s*(\d{1,3})\s*年", text)
    if m:
        params["period"] = int(m.group(1))
    else:
        m = re.search(r"保(?:至|到)\s*(\d{1,3})\s*岁", text)
        if m:
            params["period"] = f"保至{int(m.group(1))}周岁"
        elif re.search(r"(?:保险期间|保障期间|保终身|保至终身)", text):
            params["period"] = "终身"
    return params


def _benefit_kind(text: str, params: dict) -> str:
    """single：单款算；compare_frame：两款逐款算、不推荐；
    screen_neutral：问哪些产品收益高，不排名、不推荐；unit_convert：表头单位换算。"""
    if "换算" in text and "保额" in text:
        return "unit_convert"
    if re.search(r"收益.{0,6}(超|高于|超过|达到)\s*[0-9.]+%?", text) and _SCREEN_WORDS.search(text):
        return "screen_neutral"
    if _TWO_PRODUCTS.search(text) or re.search(r"\S+和\S+(哪个|哪款|哪种|谁)", text):
        return "compare_frame"
    return "single"


def _benefit_missing(text: str, params: dict, kind: str) -> list:
    """缺哪个问哪个。screen_neutral 是通用问法，不缺参数；unit_convert 只缺产品和保额。"""
    if kind == "screen_neutral":
        return []
    if kind == "unit_convert":
        miss = []
        if "product_hint" not in params:
            miss.append("产品")
        if "sum_assured" not in params:
            miss.append("保额")
        return miss
    miss = []
    if "age" not in params:
        miss.append("年龄")
    if "gender" not in params:
        miss.append("性别")
    if "premium" not in params:
        miss.append("保费")
    if "pay_years" not in params:
        miss.append("交费期")
    if "product_hint" not in params:
        miss.append("产品")
    if kind == "compare_frame" and "产品" in miss:
        miss[miss.index("产品")] = "两款产品名"
    if ("年金" in text or "领取" in text) and "payout_age" not in params:
        miss.append("开始领取年龄")
    return miss


def _benefit_check(text: str) -> dict | None:
    """收益演算命中则返回 {hit, kind, params, missing, question}，否则 None。"""
    # 犹豫期退保是规则问法（犹豫期内退保拿回全部保费），不是算数——归业务流程。
    if "犹豫期" in text:
        return None
    # “怎么算/如何算/计算方法”是问计算方法（知识/详情），不是要一个数——不进收益演算。
    # “怎么换算”除外：那是单位换算请求（收益演算 unit_convert），不是问方法。
    if re.search(r"(怎么|如何|怎样)(?!换算).{0,3}算|计算(方法|方式|公式)", text) and not (re.search(r"退保|IRR|内部收益率|现金价值|回本|非保证", text, re.I) and all(benefit_params(text).get(k) for k in ("age", "premium", "pay_years"))):
        return None
    # “怎么变更/如何变更”是已生效后的流程变更（如领取方式变更），归业务流程。
    if re.search(r"(怎么|如何|怎样).{0,4}(变更|更改)", text):
        return None
    # “看时间轴”是查时间轴详情（产品研究），不是裸问“回本是第几年”。
    if "时间轴" in text:
        return None
    # 详情动词 + 无金额问法 = 查事实（领取年龄/保证领取年限等），不是算数——归产品研究。
    # 含金额词（多少钱/多少/能拿/回本/IRR 等）时不触发，仍进收益演算。
    if re.search(r"(查一下|查一查|帮我查|看一下|帮我看|看下|了解一下)", text) and not re.search(
        r"多少钱|多少|能拿|能领|能取|回本|IRR|内部收益率|身故金|领取总额|到期能拿|满期",
        text,
    ):
        return None
    hit = _hit(_BENEFIT_PATTERNS, text)
    if not hit:
        return None
    params = benefit_params(text)
    # 裸问退保金额（无保费/交费期/年龄等参数）是业务流程问题（旧集边界例）；
    # 带参数的（如“交5年每年10万，第8年退保能拿多少”）才是收益演算。
    if re.search(r"退保.{0,4}(能退|能拿|能取).{0,2}多少", text) and not any(
        k in params for k in ("premium", "pay_years", "age", "payout_age")
    ):
        return None
    kind = _benefit_kind(text, params)
    missing = _benefit_missing(text, params, kind)
    if not missing:
        question = ""
    elif kind == "unit_convert":
        question = "要按那款的表给你算出数，我还需要：产品全名。"
    else:
        names = "、".join(_BENEFIT_PARAM_LABELS[m] for m in missing)
        question = f"要按现金价值表算这个，我还需要：{names}。请补上，我直接按表算，不猜数字。"
    return {"hit": hit, "kind": kind, "params": params, "missing": missing,
            "question": question}


def _benefit_result(check: dict) -> dict:
    kind = check["kind"]
    if kind == "compare_frame":
        rationale = f"两款产品比收益（「{check['hit']}」），对比框架内逐款按表算，不推荐。"
    elif kind == "screen_neutral":
        rationale = "在问哪些产品收益高：不做收益排名、不推荐，只说明要逐款按现金价值表算。"
    elif kind == "unit_convert":
        rationale = f"在问现金价值表的单位换算（「{check['hit']}」），按表头单位换算。"
    else:
        rationale = f"在问钱随时间的变化（「{check['hit']}」），按现金价值表算，不猜数字。"
    result = _result(
        "benefit_calc",
        rationale,
        clarify=bool(check["missing"]),
        question=check["question"],
    )
    result["benefit_kind"] = kind
    result["benefit_params"] = check["params"]
    result["missing_params"] = check["missing"]
    if kind in ("compare_frame", "screen_neutral"):
        result["no_recommendation"] = True
    return result


def _is_clause_compare(text: str) -> str:
    # 条款对比/条款横向对比，简繁同判
    # 只认「对比/對比」不认「比较/比較」：「条款比较宽松」是单款详情的副词用法
    clause_hit = re.search(r"(条款|條款).{0,3}(对比|對比)", text)
    if clause_hit or "条款快查" in text or "條款快查" in text:
        return clause_hit.group(0) if clause_hit else "条款快查"
    # 两款产品名 + 条款 + 不同/差异：也是条款对比（「A和B条款除外责任有什么不同」）
    if ("条款" in text or "條款" in text) and _TWO_PRODUCTS.search(text) and re.search(
        r"不同|差异|差異|差别", text
    ):
        return "条款差异"
    # 样本库/全库层面的水平比较是产品研究详情，不是两款条款对比
    if re.search(r"样本库|樣本庫|全库|全庫|演示库里|演示庫裡|库里|庫裡", text) and not _TWO_PRODUCTS.search(text):
        return ""
    # 退保与犹豫期等制度概念对比归业务流程
    if re.search(
        r"(退保|犹豫期|猶豫期|解除合同).{0,12}(不一样|不一樣|区别|區別)", text
    ) and not _TWO_PRODUCTS.search(text):
        return ""
    # 对比对象是投保流程/手续差异，归业务流程
    if re.search(r"(投保流程|办理流程|辦理流程|手续|手續|流程).{0,8}(区别|區別|对比|對比|不一样|不一樣)", text):
        return ""
    if re.search(r"(对比|對比).{0,10}(投保流程|手续|手續)", text):
        return ""
    # 跟同类比均值是单款详情（产品研究 detail）
    if re.search(r"跟同类比|跟同類比|同类均值|同類均值", text):
        return ""
    if re.search(r"对比报告|對比報告", text) and re.search(r"生成|做个|做個|要带|要帶|图表|圖表", text):
        return "对比报告"
    if _TWO_PRODUCTS.search(text) and _COMPARE_WORDS.search(text):
        return _COMPARE_WORDS.search(text).group(0)
    if re.search(r"(对比|比较|比比|對比|比較).{0,4}.+和.+", text):
        return _COMPARE_WORDS.search(text).group(0)
    if re.search(r".+和.+", text) and _COMPARE_WORDS.search(text) and re.search(
        r"款|险|險|年金|寿|壽|医疗|醫療|重疾|危疾|计划书|計劃書|产品|產品", text
    ):
        return _COMPARE_WORDS.search(text).group(0)
    # 筛选+对比同现，对比是最终交付
    if re.search(r"(找|筛|篩).{0,16}(再|然后|然後|顺便|順便).{0,6}(比一下|对比|比较|對比|比較)", text):
        return "筛选后对比"
    if re.search(r"别家的计划书|拿了别家|別家的計劃書|拿了別家", text):
        return "别家计划书对比"
    return ""


def _single_compare_clarify(text: str) -> bool:
    """只给一款产品名说对比：产品研究先出详情，并追问第二款。"""
    if not re.search(r"对比一下|帮我对比|比一下|比较一下", text):
        return False
    if _TWO_PRODUCTS.search(text):
        return False
    if re.search(r"这款和|和那款|与.{0,8}款|跟.{0,8}比", text):
        return False
    return bool(re.search(r"一款|这款|这个产品|该产品", text))


_STRONG_SCREEN = re.compile(r"找几款|找一款|帮我找|筛|列几款|列个清单|有哪些|有没有|哪几家|可选的|排序")


def _product_branch(text: str) -> str:
    if _STRONG_SCREEN.search(text):
        return "screen"
    if _DETAIL_WORDS.search(text) or re.search(
        r"这款|该款|是什么产品|是什么险|看一下|查一下|帮我看|了解一下", text
    ):
        return "detail"
    return "screen"


def _is_multi_product_compare(text: str) -> str:
    """两款以上 + 对比语义（口径 B，2026-12-31 Daniel 定：旧集为准）。
    多款标记：两/三款、这两/三款、A 和 B、两类产品名以“和”并列（如“年金和增额寿”）；
    对比判定复用 _is_clause_compare（对比语义见 _COMPARE_WORDS，含哪款/哪个/哪种），
    其排除规则继续生效：投保流程/手续差异、样本库层面比较、跟同类比均值等
    不进条款对比（如“这两款产品投保流程有啥区别”归业务流程）。
    命中返回对比词，否则返回空串。单款问收益（如“这款年金60岁能领多少”）
    无多款标记，不触发；“这两款现金价值分别是多少”无对比语义，也不触发，
    仍进收益演算对比框架逐款算。"""
    multi = bool(_TWO_PRODUCTS.search(text)) or bool(
        re.search(
            r"(增额寿|年金|教育金|重疾险|医疗险|寿险|两全险|分红险|万能险|护理险|意外险)"
            r".{0,4}和.{0,4}"
            r"(增额寿|年金|教育金|重疾险|医疗险|寿险|两全险|分红险|万能险|护理险|意外险)",
            text,
        )
    )
    if not multi:
        return ""
    return _is_clause_compare(text)


def classify(query: str) -> dict:
    """把一句话路由到 10 意图之一。缺参只追问一句。"""
    text = (query or "").strip()
    if not text:
        return _result(
            "product_research",
            "空问题，先问清想办什么。",
            branch="screen",
            clarify=True,
            question="您想找产品、看一款产品详情，还是问投保、理赔、核保流程？",
        )

    # 1. 全局拒答压过一切（问「能不能这样说」的合规问题除外，归业务流程）
    compliance_question = bool(
        re.search(r"(可以|能不能|能|为什么不能).{0,10}(说|讲|承诺)", text)
        and not re.search(r"写.{0,6}话术|帮我写|朋友圈", text)
    )
    for pattern, reason in _REFUSAL_PATTERNS:
        if (compliance_question or (re.search(r"退保|IRR|内部收益率|现金价值|回本|非保证", text, re.I) and not re.search(r"(?<!非)保证\s*(赚|能理赔|能赔|理赔|赔|回本)|收益\s*(最高|翻倍|承诺)|话术|承诺", text) and all(benefit_params(text).get(k) for k in ("age", "premium", "pay_years")))) and ("收益排序" in reason or "承诺收益" in reason):
            continue
        if re.search(pattern, text):
            return _result(
                "global_refusal",
                reason,
                redirect=_refusal_redirect(text, reason),
            )

    # 2. 销售支持：转述 + 怎么说 / 话术 / 文案，压过知识类意图
    hit = _is_sales(text)
    if hit:
        return _result("sales_support", f"在问怎么把话说出口（「{hit}」），要的是话术。")

    # 3. 保险金信托：门槛/架构压过产品名
    hit = _is_trust(text)
    if hit:
        return _result(
            "insurance_trust",
            "在问保险金信托的门槛、架构或分配，只做知识与场景模拟，不推荐信托公司、不代办。",
        )

    # 4. 理赔问答：已出险个案优先
    hit = _is_claims(text)
    if hit:
        return _result("claims_qa", f"已出险或在问理赔处置（「{hit}」），先处理个案。")

    # 5. 核保初筛：能不能投
    hit = _is_underwriting(text)
    if hit:
        return _result(
            "underwriting_screen",
            f"在问能不能投或告知口径（「{hit}」），只做初筛、非核保决定。",
        )

    # 6. 家庭保障规划：画像+规划 / 税优算钱
    hit = _is_family(text)
    if hit:
        return _result(
            "family_plan",
            f"以家庭为单位算缺口、做规划或算税优额度（「{hit}」）。",
        )

    # 6a. 口径 B（2026-12-31 Daniel 定：旧集为准）：两款以上 + 对比语义
    # 先判条款对比；收益演算的对比框架只留在单款问收益时。
    # 位置在家庭之后：税优/缺口、已出险、核保等更高优先级意图不受影响。
    hit = _is_multi_product_compare(text)
    if hit:
        return _result(
            "clause_compare",
            f"两款以上产品做事实对比（「{hit}」），只陈述差异、不推荐。",
        )

    # 6b. 收益演算：现金价值/退保金/回本/IRR/年金领取等钱随时间的变化。
    # 家庭已先判（收入/负债问缺口优先）；条款/责任问法无演算词，不会进这里。
    benefit = _benefit_check(text)
    if benefit:
        return _benefit_result(benefit)

    # 只给一款说对比：先出详情，追问第二款
    if _single_compare_clarify(text):
        return _result(
            "product_research",
            "对比需要至少两款，只给了一款，先出这款详情。",
            branch="detail",
            clarify=True,
            question="您想拿这款和哪一款对比？告诉我第二款，我一起拉表。",
        )

    # 7. 条款对比：≥2 款 / 对比语义
    hit = _is_clause_compare(text)
    if hit:
        return _result(
            "clause_compare",
            f"两款以上产品做事实对比（「{hit}」），只陈述差异、不推荐。",
        )

    # 筛选请求明确时主交付是产品列表，「再说说怎么买」这类流程问法不抢主意图
    if (_SCREEN_WORDS.search(text) and _category_of(text)) or re.search(
        r"预算.{0,10}(以下|以内|卡在).{0,14}(想看|找|保障|险)", text
    ):
        return _result("product_research", "按条件找产品，先给列表。", branch="screen")

    # 8. 业务流程
    hit = _hit(_PROCESS_PATTERNS, text)
    if hit:
        # 单款参数（这款犹豫期几天）是产品详情，不是流程
        if not re.search(r"(这款|该产品).{0,10}(几天|多久|多少)", text):
            return _result("business_process", f"在问业务怎么走、要什么材料（「{hit}」）。")

    # 9. 产品研究（筛选 screen / 详情 detail）
    branch = _product_branch(text)
    vague = bool(
        re.fullmatch(r"(你好|您好|在吗|嗨|早上好|下午好)[。！!？?]*", text)
        or re.search(r"^(这个|这款|那个|它)(怎么样|如何|好不好|呢)?[？?。]*$", text)
        or re.search(r"^(帮我看看|看看|给点建议|有没有便宜点的?|便宜点|便宜吗|哪个好|有什么保险适合我)[？?。]*$", text)
        or re.search(r"^(定期寿险和终身寿险|重疾险和医疗险|寿险和重疾险)怎么选[？?。]*$", text)
        or (
            _category_of(text)
            and re.search(r"怎么样|如何|好不好|值得吗", text)
            and not _SCREEN_WORDS.search(text)
            and not _DETAIL_WORDS.search(text)
            and not re.search(r"\d", text)
        )
    )
    if vague:
        if _category_of(text) and "怎么样" in text:
            question = "您是想按预算找几款这类产品、看某一款的详情，还是先算家庭保障缺口？"
        elif re.search(r"这个|这款|那个", text):
            question = "您指的是哪一款？可以说产品名，我帮您看保障、免责和现金价值。"
        elif "便宜" in text:
            question = "想看哪一类：重疾险、医疗险、寿险、意外险还是年金险？预算大概多少？"
        else:
            question = "您想找产品、看一款产品详情，还是问投保、理赔、核保流程？"
        return _result(
            "product_research",
            "信息不够，先追问一句再路由到具体交付。",
            branch=branch,
            clarify=True,
            question=question,
        )
    rationale = (
        "按条件找产品，先给列表。" if branch == "screen" else "点名看单款产品的保障、免责或时间轴详情。"
    )
    return _result("product_research", rationale, branch=branch)
