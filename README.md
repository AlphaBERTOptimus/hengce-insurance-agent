# 衡策 · 保险助手

面向银行、险企和金融科技客户的演示型保险助手。它用 [AgentScope 2.0.12](https://github.com/agentscope-ai/agentscope) 把一句话先路由到意图，再调用对应工具，并在对话旁边展示判了哪个意图。

产品和制度都是虚构演示数据，可以整库换成公开资料。这里没有、也不会引用任何银行的内部材料。

## 三分钟演示脚本

打开页面后，按这个顺序讲。每句都可以直接点左侧示例。

1. **开场（20 秒）**  
   这是给客户看的保险助手原型。左侧三种意图：产品洞见、产品筛选、业务流程。右上角的准确率是规则基线，不是拍脑袋。数据全部标明「样本」。

2. **点名产品（40 秒）**  
   问：`澄安守护终身重疾险的等待期、免责和亮点是什么？`  
   指出意图芯片是「产品洞见」，右侧工具参数是 `lookup`，保费旁边写了参考人群。

3. **一句话两件事（70 秒）**  
   问：`帮我找年缴保费低于5000的重疾险，再说说怎么买`  
   芯片会同时出现「产品筛选」和「产品业务流程」。筛选是结构化参数（险种、年缴上限 5000），不是模型凭记忆列举。怎么买的段落带来源文件名，例如 `01-投保流程.md`。青禾童安的价格写明是 0 岁男孩，避免被听成成人报价。

4. **含糊就追问（30 秒）**  
   问：`这个怎么样？`  
   没有产品名时不会乱推荐，只会追问是哪一款。

5. **评测（40 秒）**  
   打开「评测报告」。66 条标注问题，主指标是意图集合完全一致。规则基线 **98.5%（65/66）**。唯一漏掉的是「等待期短的那种医疗，另外赔的时候要啥材料」——没有写天数，规则只看到了理赔。这一条是留给模型路由器拉开差距的。配置密钥后再跑一遍，报告会并列模型准确率。

6. **收尾（20 秒）**  
   换 `data/products.json` 和 `data/kb/` 就是一版客户自己的助手。模型走 OpenAI 兼容接口，通义、DeepSeek、OpenAI 都能接。

## 本地运行

需要 Python 3.11 及以上。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m insurance_assistant
```

也可以一条命令：

```bash
bash scripts/run.sh
```

浏览器打开 <http://127.0.0.1:47231> 。没有密钥也能完整演示：规则路由加上结构化工具直接生成中文回答，页面会标明「规则路由」。

有密钥时，同一套界面改为 AgentScope 的模型路由和工具调用。模型没调通时会自动退回规则路径，演示不会中断。

## 环境变量

见 `.env.example`。不要把填好的 `.env` 提交进仓库。

| 变量 | 作用 |
| --- | --- |
| `OPENAI_API_KEY` | OpenAI，或任意兼容网关的密钥。优先使用。 |
| `OPENAI_BASE_URL` | 兼容接口地址。官方 OpenAI 可留空。 |
| `OPENAI_MODEL` | 模型名。未填且走官方时默认 `gpt-4o-mini`。 |
| `DASHSCOPE_API_KEY` | 只填它时，自动用百炼兼容模式和 `qwen-plus`。 |
| `DEEPSEEK_API_KEY` | 只填它时，自动用 `https://api.deepseek.com/v1` 和 `deepseek-chat`。 |
| `ROUTER_TEMPERATURE` | 意图路由温度，默认 0。 |
| `ANSWER_TEMPERATURE` | 回答温度，默认 0.3。 |
| `APP_PORT` | 默认 `47231`。 |

百炼示例：

```bash
OPENAI_API_KEY=你的密钥
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
OPENAI_MODEL=qwen-plus
```

## 架构

```text
用户问题
  → 意图路由（intents/intents.yaml + 模型分类器；无密钥时用规则路由）
  → 按意图打开 AgentScope 工具组
       产品洞见    product_insight     skills/product_insight/SKILL.md
       产品筛选    screen_products     skills/product_screen/SKILL.md
       业务流程    search_process_kb   skills/sales_process/SKILL.md
  → 工具读 data/products.json 或 data/kb/*.md
  → 对话页同时展示意图、参数和出处
```

筛选、查询、检索都在 Python 里完成。模型负责判断意图和组织中文，不负责心算「哪几款低于 5000」。

业务流程是词法检索，段落带来源文件名。接口和 `KnowledgeIndex.search` 留在 `insurance_assistant/rag.py`，以后可以换成 AgentScope `KnowledgeBase` 加向量库，工具名不用改。

知识库依据公开的投保、告知、犹豫期、理赔和销售规范常识整理，文首写了「演示、非法律意见」。

## 换数据

`data/products.json` 是唯一产品来源。顶层有 `schema_version` 和 `disclaimer`。每款产品保留这些字段即可被筛选和点名查询：

`id`、`name`、`insurer`、`category`、`aliases`、`annual_premium`、`premium_mode`（`annual` 或 `single`）、`premium_basis`、`coverage_amount_wan`、`min_issue_age`、`max_issue_age`、`coverage_period`、`pay_period`、`waiting_days`、`waiver`、`highlights`、`exclusions`、`coverage_summary`、`suitable_for`、`sales_cautions`。

`aliases` 要能唯一点到这一款，且不要是另一款名称的子串。险种只用：重疾险、医疗险、寿险、意外险、年金险。

页面上的「样本 CSV」是从同一份 JSON 导出的扁平表。制度文档放在 `data/kb/`，文件名会出现在回答的来源里。

## 评测

```bash
python -m pytest
python eval/run_eval.py
```

标注集在 `eval/queries.json`，共 66 条，含单意图、多意图和需要澄清的问题。少量示例写在 `intents/intents.yaml`，和标注集原文不重复。

主指标：预测的意图集合与标注完全一致，并且「要不要澄清」也一致。多标或漏标都算错。Jaccard 和分意图 F1 写在报告里，用来解释错在哪里。

本环境没有模型密钥，测得的是规则基线：

- 准确率 **98.5%（65/66）**
- 唯一判错：`q58`「等待期短的那种医疗，另外赔的时候要啥材料」，少了产品筛选

配置密钥后，`python eval/run_eval.py` 会并发调用模型路由器，把结果写到 `eval/reports/latest.json`，对话页的「评测报告」会改成模型准确率，并和规则基线并排。

## 声明

演示产品、公司和数字都是虚构的，不是在售产品，也不是报价。知识库不是法律意见。正式销售以条款、投保单和持牌机构的合规要求为准。
