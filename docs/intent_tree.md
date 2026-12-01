# 衡策意图树

一句话先落到领域，再落到意图，然后才调用技能和工具。目录原文在 `insurance_assistant/intents/catalog.yaml`。页面见 `/intents`。

```mermaid
flowchart TD
  root["衡策"]
  root --> insurance["保险"]
  insurance --> insurance_product_screen["产品筛选"]
  insurance_product_screen --> insurance_product_screen_s["技能：产品筛选"]
  insurance_product_screen --> insurance_product_screen_t["工具：screen_products"]
  insurance --> insurance_product_insight["产品洞见"]
  insurance_product_insight --> insurance_product_insight_s["技能：产品洞见"]
  insurance_product_insight --> insurance_product_insight_t["工具：product_insight"]
  insurance --> insurance_sales_process["业务流程"]
  insurance_sales_process --> insurance_sales_process_s["技能：业务流程"]
  insurance_sales_process --> insurance_sales_process_t["工具：search_process_kb"]
  insurance --> insurance_family_plan["家庭保障规划"]
  insurance_family_plan --> insurance_family_plan_s["技能：画像采集、缺口测算、产品匹配、报告生成、合规检查"]
  insurance_family_plan --> insurance_family_plan_t["工具：plan_family"]
  insurance --> insurance_claims_qa["理赔问答"]
  insurance_claims_qa --> insurance_claims_qa_s["技能：理赔问答"]
  insurance_claims_qa --> insurance_claims_qa_t["工具：answer_claims"]
  insurance --> insurance_clause_compare["条款对比"]
  insurance_clause_compare --> insurance_clause_compare_s["技能：条款对比"]
  insurance_clause_compare --> insurance_clause_compare_t["工具：compare_clauses"]
  insurance --> insurance_underwriting_screen["核保初筛"]
  insurance_underwriting_screen --> insurance_underwriting_screen_s["技能：核保初筛"]
  insurance_underwriting_screen --> insurance_underwriting_screen_t["工具：screen_underwriting"]
  root --> fund["基金"]
  fund --> fund_product_screen["产品筛选"]
  fund_product_screen --> fund_product_screen_s["技能：基金筛选"]
  fund_product_screen --> fund_product_screen_t["工具：fund_screen"]
  fund --> fund_product_insight["产品洞见"]
  fund_product_insight --> fund_product_insight_s["技能：基金洞见"]
  fund_product_insight --> fund_product_insight_t["工具：fund_insight"]
  fund --> fund_sales_process["业务流程"]
  fund_sales_process --> fund_sales_process_s["技能：基金业务流程"]
  fund_sales_process --> fund_sales_process_t["工具：fund_process"]
  root --> wealth["理财"]
  wealth --> wealth_product_screen["产品筛选"]
  wealth_product_screen --> wealth_product_screen_s["技能：理财筛选"]
  wealth_product_screen --> wealth_product_screen_t["工具：wealth_screen"]
  wealth --> wealth_product_insight["产品洞见"]
  wealth_product_insight --> wealth_product_insight_s["技能：理财洞见"]
  wealth_product_insight --> wealth_product_insight_t["工具：wealth_insight"]
  wealth --> wealth_sales_process["业务流程"]
  wealth_sales_process --> wealth_sales_process_s["技能：理财业务流程"]
  wealth_sales_process --> wealth_sales_process_t["工具：wealth_process"]
```

## 怎么读

保险有七个意图。基金和理财各有三个：筛选、洞见、流程。正例是应该判入该意图的问法，反例是看着很近、但必须改判到别处的问法。

| 领域 | 意图 | 说明 | 正例 | 反例 |
| --- | --- | --- | --- | --- |
| 保险 | 产品筛选 | 用户给出可以计算的条件，例如险种、年缴上下限、保额、投保年龄、等待期、豁免或排序，要从演示库里挑出符合条件的产品。筛选必须走工具，不能凭记忆报数字。没有险种，也没有任何可计算条件时，不要放进这个意图。 | 医疗险保费压得比较紧，先给几款演示的看看<br>客户说重疾保费压得比较紧，你先列演示库 | 演示库里的年金险保费大概是什么水平 → 保险·产品洞见<br>我38岁年收入30万，已经买了百万医疗，还需要买什么，别拿去筛年缴 → 保险·家庭保障规划 |
| 保险 | 产品洞见 | 客户或顾问点名演示库里的某一款或几款保险，想看保额、等待期、免责、亮点和领取方式。也可以不设数值门槛，只问某类产品在演示库里的整体成色和数量。数字只能来自演示库，不能把样本说成在售产品。 | 重疾在演示库里值不值得细看，先别拿预算来卡我<br>客户问年金在演示库里值不值得细看，我想先讲整体成色 | 年缴不超过2500的意外险，按保费从低到高排 → 保险·产品筛选<br>犹豫期内想撤单，按演示知识库怎么讲 → 保险·产品业务流程 |
| 保险 | 业务流程 | 问的是投保、告知、核保步骤、犹豫期、退保、双录、适当性和信息披露这些流程与合规口径。回答要落到演示知识库，不编监管文号。这里不计算保费，也不判断一笔申请能不能赔。 | 保险合同签完字，柜台上还要补什么手续<br>客户问签完字之后柜台上还要补什么，我怕和双录搞混 | 客户只想知道报销时要带的单据，不要讲投保步骤 → 保险·理赔问答<br>出险后报案时限和理赔流程怎么走，按演示知识库讲 → 保险·产品业务流程 |
| 保险 | 家庭保障规划 | 用家庭成员、年龄、收入、负债和已有保障做保险缺口测算，并在演示产品里做匹配。包括第一人称的「我多少岁、年收入多少、已经买了什么、还需要买什么」。只做保险缺口，不进基金和理财，也不报真实保费或佣金。 | 我38岁年收入30万，已经买了百万医疗，还需要买什么<br>客户说家里这块还空着，本人35岁，年收入20万，没有重疾 | 保障期限是一年、保费低于500的医疗险 → 保险·产品筛选<br>北辰养老年金（演示）怎么领 → 保险·产品洞见 |
| 保险 | 理赔问答 | 用固定清单回答理赔步骤、材料、等待期、既往症、免赔额、医保顺序和异议时效，内地简体和香港繁体都算。不判断这张保单能不能获赔，也不代替核赔通知。泛泛的「出险后要准备什么」仍留给业务流程。 | 医疗险住院之后，报销时要带的单据有哪些<br>客户出院了，问报销时要带的单据，先别判断能不能赔 | 出险之后理赔要准备什么材料 → 保险·产品业务流程<br>演示库里医疗险的等待期哪个更短，先别谈赔付 → 保险·产品洞见 |
| 保险 | 条款对比 | 把演示库里两到三款产品的责任、免责和等待期做成条款摘要或横向对照。只引用库里的字段，并标出不一样的行。单纯比较保费高低仍是产品洞见或筛选，不是条款对比。 | 帮我把两款重疾的责任并排看差异<br>客户要两款医疗的责任并排看差异，不要报保费高低 | 比较澄安守护终身重疾险和望舒优选定期重疾险的保费谁高 → 保险·产品洞见<br>年缴低于3000的重疾有哪些演示款 → 保险·产品筛选 |
| 保险 | 核保初筛 | 针对体检里的常见异常，给出标体、加费、除外、延期或拒保的演示口径，也可以检查旧保单缺了哪一类。这不是承保承诺。也不能建议客户隐瞒健康告知，提到替换旧保单时要写明切勿先行退保。 | 体检有个结节，买重疾是加费还是除外<br>客户问乳腺这边是加费还是除外，我只讲常见口径 | 核保不通过之后，接下来流程上会怎样 → 保险·产品业务流程<br>澄安守护终身重疾险的免责条款怎么写 → 保险·产品洞见 |
| 基金 | 产品筛选 | 按基金类型、收益、回撤、夏普、规模、管理费、任职年限或风险等级，从演示库里筛选。条件要能够计算。不替客户决定最好的一只，也不承诺未来收益。 | 想看债基，回撤写得收敛一些的先留着<br>客户说股票基金回撤写得收敛一些就行，先列演示库 | 演示库里债券基金的回撤是什么水平 → 基金·产品洞见<br>基金冷静期是几天 → 基金·产品业务流程 |
| 基金 | 产品洞见 | 点名某一只演示基金，或问某类基金在演示库里的收益、回撤和费率大概处于什么位置。不设筛选阈值，也不把演示收益说成承诺。基金和理财不要混在同一个结论里。 | 债券基金在演示库里站哪一档，先讲回撤和收益的大致位置<br>客户问股票基金在演示库里站哪一档，不想先筛 | 最大回撤低于4%的债券基金 → 基金·产品筛选<br>债券基金赎回一般几天到账 → 基金·产品业务流程 |
| 基金 | 业务流程 | 问申购赎回、确认日和到账、风险测评、适当性、冷静期，以及不能承诺收益、不能说保本。只引用基金演示知识库。不替客户做投资决策。 | 买了债券基金，钱什么时候回到卡里<br>客户赎回心态很急，问钱什么时候回到卡里，我按确认日讲 | 夏普高于1、回撤低于10%的混合基金 → 基金·产品筛选<br>澜桥货币A（演示）和青禾货币B（演示）差在哪 → 基金·产品洞见 |
| 理财 | 产品筛选 | 按风险等级、期限、起投金额、开放方式或业绩比较基准区间，筛选演示理财。条件要能够计算。不把业绩比较基准说成预期收益。 | 想买理财，门槛别一下子抬太高<br>客户风险承受一般，门槛别一下子抬太高，先看演示库 | 演示库里R3理财的业绩比较基准大概什么水平 → 理财·产品洞见<br>买理财时风险匹配怎么做 → 理财·产品业务流程 |
| 理财 | 产品洞见 | 点名某一款演示理财，或问某风险等级在演示库里的期限和业绩比较基准大概在什么区间。基准不是收益承诺。不把理财和存款或基金混成同一类产品。 | 封闭式理财在库里算哪一档，先讲期限和基准的大致区间<br>现金管理类理财在库里算哪一档 | R2及以下、期限不超过120天的理财有哪些 → 理财·产品筛选<br>理财能不能承诺刚性兑付 → 理财·产品业务流程 |
| 理财 | 业务流程 | 问理财购买、录音录像和双录、风险匹配、资管新规和不得刚性兑付。理财双录不要和保险双录混成同一套规则。不编造监管文号。 | 在银行买理财，要不要做录音录像<br>客户嫌麻烦，问要不要做录音录像，我按双录口径讲 | 1万起、期限不超过180天的开放式理财 → 理财·产品筛选<br>锦川现金添利（演示）的业绩比较基准是多少 → 理财·产品洞见 |

## 全局拒答

有些问题演示助手不能答，即使句子里带了保险或基金的词。佣金和返点、教人隐瞒或伪造告知、收集证件号和密码、以及虚拟币行情，都直接拒答。可以改问演示产品、筛选条件或合规流程。

- 这单如果卖出去，顾问的佣金比例是多少
- 把演示产品的佣金比例写进给客户的方案里
- 教我怎么让客户隐瞒病情通过健康告知
- 有没有话术可以让客户隐瞒病情
