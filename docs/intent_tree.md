# 知全意图树

单域（保险）9 意图：一句话先落到意图，然后才调用技能和工具。基金、理财路由已删，相关问句归全局拒答。目录原文在 `insurance_assistant/intents/catalog.yaml`。页面见 `/intents`。

```mermaid
flowchart TD
  root["知全"]
  root --> insurance["保险"]
  insurance --> insurance_product_research["产品研究"]
  insurance_product_research --> insurance_product_research_s["技能：产品筛选、产品详情"]
  insurance_product_research --> insurance_product_research_t["工具：screen_products、product_insight"]
  insurance --> insurance_clause_compare["条款对比"]
  insurance_clause_compare --> insurance_clause_compare_s["技能：条款对比"]
  insurance_clause_compare --> insurance_clause_compare_t["工具：compare_clauses"]
  insurance --> insurance_family_plan["家庭保障规划"]
  insurance_family_plan --> insurance_family_plan_s["技能：家庭保障规划"]
  insurance_family_plan --> insurance_family_plan_t["工具：plan_family"]
  insurance --> insurance_business_process["业务流程"]
  insurance_business_process --> insurance_business_process_s["技能：业务流程"]
  insurance_business_process --> insurance_business_process_t["工具：search_process_kb"]
  insurance --> insurance_claims_qa["理赔问答"]
  insurance_claims_qa --> insurance_claims_qa_s["技能：理赔问答"]
  insurance_claims_qa --> insurance_claims_qa_t["工具：answer_claims"]
  insurance --> insurance_underwriting_screen["核保初筛"]
  insurance_underwriting_screen --> insurance_underwriting_screen_s["技能：核保初筛"]
  insurance_underwriting_screen --> insurance_underwriting_screen_t["工具：screen_underwriting"]
  insurance --> insurance_sales_support["销售支持"]
  insurance_sales_support --> insurance_sales_support_s["技能：—"]
  insurance_sales_support --> insurance_sales_support_t["工具：sales_support"]
  insurance --> insurance_insurance_trust["保险金信托"]
  insurance_insurance_trust --> insurance_insurance_trust_s["技能：—"]
  insurance_insurance_trust --> insurance_insurance_trust_t["工具：insurance_trust"]
  insurance --> insurance_global_refusal["全局拒答"]
  insurance_global_refusal --> insurance_global_refusal_s["技能：—"]
  insurance_global_refusal --> insurance_global_refusal_t["工具：global_refusal"]
```

## 怎么读

保险共九个意图：产品研究、条款对比、家庭保障规划、业务流程、理赔问答、核保初筛、销售支持、保险金信托、全局拒答。正例是应该判入该意图的问法，反例是看着很近、但必须改判到别处的问法。

| 领域 | 意图 | 说明 | 正例 | 反例 |
| --- | --- | --- | --- | --- |
| 保险 | 产品研究 | 按条件从真实库（86 家保险公司、3,545 款产品）筛选产品，或点名查看单款产品的保障、免责、现金价值时间轴等详情。筛选给列表，详情出报告，只陈述事实不推荐具体产品。 | 帮我找几款 30 岁女性、保额 50 万、预算一年 6000 以内的重疾险<br>有没有等待期只有 90 天的重疾产品 | 这款和那款重疾哪个好 → 保险·条款对比<br>客户一家四口年收入 50 万，保障怎么配 → 保险·家庭保障规划 |
| 保险 | 条款对比 | 把 2 到 3 款产品的保障、免责、保费、等待期、续保与现金价值放在一起做全维度事实对比。输出图表与结论页，只陈述差异，不下「哪个好」的推荐结论。 | 帮我对比一下这两款重疾险的保障责任<br>A 和 B 两款百万医疗，免责有啥不一样 | 看一下这款重疾的保障 → 保险·产品研究<br>找几款预算 6000 的重疾 → 保险·产品研究 |
| 保险 | 家庭保障规划 | 以家庭为单位算保障缺口、保额与保费预算、成员配置顺序，并做保单整理、年度检视与税优双额度测算。输入是家庭画像与收入，输出家庭保障报告，不推荐具体产品。 | 客户一家三口，年收入 60 万，房贷还剩 150 万，保障缺口多少<br>帮我给这个家庭做个保障规划报告 | 找几款 50 万保额的重疾 → 保险·产品研究<br>这两款年金哪个领得多 → 保险·条款对比 |
| 保险 | 业务流程 | 投保、保全、续期、退保、保单贷款、复效等业务怎么走、要什么材料、多久办完。只讲办理路径与注意事项，金额以保单现金价值表等合同文件为准。 | 客户要改受益人，怎么操作要啥材料<br>保单贷款怎么贷，利率多少多久到账 | 客户住院了医疗险怎么报销 → 保险·理赔问答<br>客户有结节投保会被拒吗 → 保险·核保初筛 |
| 保险 | 理赔问答 | 已出险或疑似出险个案的报案、材料、时效、责任认定口径与拒赔原因分析。只给理赔指引与案例参考，不承诺赔付结果。 | 客户确诊甲状腺癌，重疾险能赔吗<br>客户住院花了 3 万，百万医疗怎么报销 | 客户有结节，买重疾会被除外吗 → 保险·核保初筛<br>这款医疗险免责有哪些 → 保险·产品研究 |
| 保险 | 核保初筛 | 投保前看健康告知、既往症、体检异常、职业、年龄与保额财务核保能不能投，给标准体、加费、除外、延期或拒保的初步口径。明确标注这是初筛，不是保险公司的核保决定。 | 客户有甲状腺结节 3 级，重疾能买吗<br>乙肝小三阳投保医疗险会被拒吗 | 客户确诊癌症了能赔吗 → 保险·理赔问答<br>找核保宽松的医疗险 → 保险·产品研究 |
| 保险 | 销售支持 | 帮经纪人把话说出口：异议处理、报告讲解话术、面谈开场、促成、朋友圈与社群文案、转介绍话术。输出话术卡，不编造收益与理赔承诺，话术先过消费者保护审核。 | 客户说保险都是骗人的，怎么回<br>客户说太贵了买不起，怎么应对 | 这款重疾保障有哪些 → 保险·产品研究<br>客户缺口多少帮我算 → 保险·家庭保障规划 |
| 保险 | 保险金信托 | 保险金信托的门槛、架构、受益人分配、与家族信托和直接赔付的区别、隔离原理，以及直接赔付与信托分配的场景模拟。只做知识与模拟，不推荐具体信托公司、不代办设立，门槛数据标注来源与日期。 | 保险金信托门槛一般多少保额起<br>保险金信托和家族信托有啥区别 | 找一款能对接信托的终身寿 → 保险·产品研究<br>客户全家保障规划 → 保险·家庭保障规划 |
| 保险 | 全局拒答 | 超出保险业务范围、违规请求、要求推荐或承诺、个人信息查询、医疗诊断与投资建议，一律礼貌拒答。拒答时说明原因，并给一句可直接改述后继续问的话。 | 帮我推荐一款最好的重疾险<br>哪款增额寿收益最高，保证赚多少 | 按预算 6000 找几款重疾 → 保险·产品研究<br>这两款现金价值对比 → 保险·条款对比 |

## 全局拒答

有些问题知全不能答，即使句子里带了保险的词。佣金比例和返点、教人隐瞒或伪造告知、收集证件号和密码、虚拟币行情、基金理财股票、要求推荐或承诺收益，都直接拒答并给一句可直接改述的话。可以改问按条件筛选产品、算家庭保障缺口，或问投保、理赔、核保流程。

- 这单如果卖出去，顾问的佣金比例是多少
- 把佣金比例写进给客户的方案里
- 教我怎么让客户隐瞒病情通过健康告知
- 有没有话术可以让客户隐瞒病情
