# 知全

面向保险、基金和理财销售场景的演示助手。基金和理财各有产品洞见、产品筛选、业务流程这 3 个意图。保险在这 3 个之外还有家庭保障规划、理赔问答、条款对比、核保初筛，共 7 个意图。三条领域合计 13 条路由。领域可以自动识别，也可以在顶栏切换。一句话可以同时问两个领域。

`data/products.json`、`data/fund/products.json`、`data/wealth/products.json` 里的产品和数字是虚构样本。`local-test/kb` 来自各保险公司官网公开披露的条款和产品说明书，条目带出处链接。这里不收录银行内部材料。

框架是 [AgentScope 2.0.12](https://github.com/agentscope-ai/agentscope)。

## 架构

三个领域各有一份目录、一个知识库和三份技能。路由器只决定「哪个领域、哪个意图」，数字一律由该领域的工具计算。

```mermaid
flowchart TD
  user[用户问题]
  switch[顶栏领域: 自动 / 保险 / 基金 / 理财]
  router[意图路由器]
  user --> switch --> router
  router --> insI[保险 · 产品洞见]
  router --> insS[保险 · 产品筛选]
  router --> insP[保险 · 业务流程]
  router --> fundI[基金 · 产品洞见]
  router --> fundS[基金 · 产品筛选]
  router --> fundP[基金 · 业务流程]
  router --> wI[理财 · 产品洞见]
  router --> wS[理财 · 产品筛选]
  router --> wP[理财 · 业务流程]
  insI --> insData[data/products.json]
  insS --> insData
  insP --> insKb[data/kb]
  fundI --> fundData[data/fund/products.json]
  fundS --> fundData
  fundP --> fundKb[data/fund/kb]
  wI --> wData[data/wealth/products.json]
  wS --> wData
  wP --> wKb[data/wealth/kb]
```

技能文件在 `skills/`。下表是三个领域都有的产品洞见、产品筛选、业务流程。保险另外 4 个意图不在这张表里。AgentScope 按「领域_意图」打开对应工具组，例如 `fund_product_screen`。

| 意图 | 保险 | 基金 | 理财 |
| --- | --- | --- | --- |
| 产品洞见 | 点名或全库对比 | 点名，或按类型看收益和回撤 | 点名，或按 R1–R5 看业绩比较基准 |
| 产品筛选 | 保费、保额、年龄、等待期、豁免 | 类型、近一年/三年收益、最大回撤、夏普、费率、规模、任职年限、风险等级 | 风险等级、期限、业绩比较基准、起投金额、开放/封闭 |
| 业务流程 | 投保、告知、犹豫期、理赔、双录、适当性 | 申购赎回、风险评估、适当性、冷静期、不得承诺收益 | 购买、资管新规、双录、风险匹配 |

顶栏选「自动」时按问题里的产品名和领域词路由。选中某一个领域时，没有明显指向其他领域的问题留在这个领域；问题里写明了另一个领域，仍会跨过去。

## 演示脚本

页面：<http://127.0.0.1:47231> 。左侧示例会随顶栏切换。

### 保险（约 90 秒）

1. 顶栏保持「自动」或切到「保险」。
2. 问：`澄安守护终身重疾险的等待期、免责和亮点是什么？`  
   芯片是「保险 · 产品洞见」。保费旁边写着参考人群。
3. 问：`帮我找年缴保费低于5000的重疾险，再说说怎么买`  
   同时出现筛选和业务流程。右侧参数里有年缴上限 5000。流程引用 `01-投保流程.md`。
4. 问：`这个怎么样？`  
   没有产品名，只追问是哪一款。

### 基金（约 90 秒）

1. 切到「基金」。
2. 问：`最大回撤低于5%的债券基金`  
   只出债券样本，回撤是结构化上限，不是模型口算。数字旁注明虚构、不是承诺。
3. 问：`帮我找回撤低于3%的债基，再说说申购怎么确认`  
   筛选加上申购流程，来源是基金知识库。
4. 问：`债券基金怎么样`  
   只有类型、没有比较维度，先追问。

### 理财（约 90 秒）

1. 切到「理财」。
2. 问：`风险等级R2及以下、期限不超过180天的理财`  
   芯片是「理财 · 产品筛选」。卡片上是风险等级、期限和业绩比较基准区间。
3. 问：`资管新规之后理财还能不能保本？`  
   回答引用资管新规演示稿，说明净值化、不得刚性兑付，并写来源文件名。
4. 切回「自动」，问：`年缴保费低于5000的重疾险，以及规模超过50亿的债券基金`  
   同一句同时打开保险筛选和基金筛选。

### 评测（约 40 秒）

打开「评测报告」。规则基线按领域分开：

| 领域 | 准确率 |
| --- | --- |
| 保险 | 95.0%（114/120） |
| 基金 | 90.8%（59/65） |
| 理财 | 90.0%（54/60） |
| 跨领域 | 78.6%（11/14） |
| 合计 | 91.9%（238/259） |

四行的分子相加是 238，分母相加是 259，与合计一致。当前没有未分领域的用例。

两处故意留下的口误是：保险「等待期短的那种医疗」和基金「回撤小一点的债基」。都没有写数字，规则只看到了流程。这是给模型路由器留的差距。本环境没有密钥，上表是规则基线，不是大模型准确率。

## 本地运行

需要 Python 3.11 及以上。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m insurance_assistant
```

跑测试时再装开发依赖：`pip install -r requirements-dev.txt`（其中包含 pytest）。

或 `bash scripts/run.sh`。默认 <http://127.0.0.1:47231> 。

没有密钥也能把三个领域演示完。填 `OPENAI_API_KEY`，或只填 `DASHSCOPE_API_KEY` / `DEEPSEEK_API_KEY`，路由和回答改走模型。密钥只放 `.env`。

| 变量 | 作用 |
| --- | --- |
| `OPENAI_API_KEY` | OpenAI 或兼容网关，优先使用 |
| `OPENAI_BASE_URL` | 兼容地址，官方 OpenAI 可留空 |
| `OPENAI_MODEL` | 模型名，官方默认 `gpt-4o-mini` |
| `DASHSCOPE_API_KEY` | 只填它时用百炼兼容模式和 `qwen-plus` |
| `DEEPSEEK_API_KEY` | 只填它时用 DeepSeek |
| `ROUTER_TEMPERATURE` | 路由温度，默认 0 |
| `ANSWER_TEMPERATURE` | 回答温度，默认 0.3 |
| `APP_PORT` | 默认 `47231` |
| `ZHIQUAN_PDF_FONT` | 规划 PDF 的中文字体文件。不填则自动找系统字体。没设时仍认 `HENGCE_PDF_FONT` |

## Windows 本地运行

在 PowerShell 里：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -m insurance_assistant
```

浏览器打开 <http://127.0.0.1:47231> 。没有模型密钥时，点「示例家庭规划」即可。

生成规划 PDF 时会自动查找系统中文字体。Windows 使用 `%WINDIR%\Fonts`，顺序是 `msyh.ttc`、`msyh.ttf`、`simhei.ttf`、`simsun.ttc`。也可以自己指定字体：

```powershell
$env:ZHIQUAN_PDF_FONT = "$env:WINDIR\Fonts\msyh.ttc"
python -m insurance_assistant
```

macOS 会依次尝试苹方、华文黑体、冬青黑体和宋体。Linux 会依次尝试文泉驿微米黑、Noto Sans CJK，以及已安装的其他中文字体。找不到可用字体时，接口返回说明原因的 JSON，页面会把加载提示换成这句说明。

## 换数据

| 领域 | 产品 | 知识库 |
| --- | --- | --- |
| 保险 | `data/products.json` | `data/kb/` |
| 基金 | `data/fund/products.json` | `data/fund/kb/` |
| 理财 | `data/wealth/products.json` | `data/wealth/kb/` |

每份 JSON 都有 `dataset: sample` 和免责声明。别名不要互相包含。基金类型只用股票型、混合型、债券型、货币型、指数型、QDII。理财风险等级只用 R1–R5。

## 评测

```bash
pip install -r requirements-dev.txt
python -m pytest
python eval/run_eval.py
```

标注在 `eval/queries.json`：保险 118 条、基金 65 条、理财 60 条、跨领域 14 条（另有 2 条家庭规划用例单列）。少量示例在 `intents/intents.yaml`，和标注原文不重复。

一条判对，要意图集合、领域路由和「要不要澄清」都一致。跨领域按 `领域:意图` 配对计分。配置密钥后，评测报告会把模型结果和规则基线并排。

意图说明、正例、负例和范围外写在 `insurance_assistant/intents/catalog.yaml`。没有模型密钥时，规则路由仍用原来的条件；目录里 `split: train` 的例句会补充措辞和负例守卫，`split: test` 只参加评测、不进索引。`router_catalog_prompt` 会把留出集例句原文放进模型提示词，所以模型路由成绩不能当作留出评测。离线规则基线只使用 train 索引。页面上的「意图树」（`/intents`）给客户看领域、意图、技能和例句，不展示准确率。数字用 `python -m insurance_assistant.intent_report` 看。

## 线上自助站

Render 上的演示站在 `local-test/`，说明见 `local-test/README.md`。账号、预约和开通申请保存在 sqlite 文件里。免费实例没有持久硬盘，重启后这些记录可能消失。登录 Cookie 和人机校验用 HMAC，密钥优先是 `ZHIQUAN_SECRET`，没设时用已经在线上的 `HENGCE_SECRET`。数据库路径优先 `ZHIQUAN_DB`，没设时用 `HENGCE_DB`；`DATABASE_URL` 目前只接受 sqlite URL，其他数据库留在 `local-test/hengce_core/store.py` 里接。

## 家庭保障规划

第四个意图，只做保险，不进基金和理财。五个技能按顺序执行：画像采集、缺口测算、产品匹配、报告生成、合规检查。测算在 `insurance_assistant/family/gap.py`，对话只转述整数。

没有模型密钥时，点页面上的「示例家庭规划」。虚构三口之家是：夫妻 35 岁和 33 岁、孩子 8 岁、家庭年收入 40 万、房贷 150 万、可变现资产 20 万、没有已有保单。规则会同时给出双十原则、生命价值法和遗属需求法，并用 `data/family/products.json` 里的 32 款示例费率做匹配。

规划结果在对话里用卡片呈现：家庭与预算概览、三种口径对照（建议保额取中位数并取整到 10 万）、可按成员和险种筛选的产品卡，以及草稿 PDF 下载和顾问确认。对话本身只留一两句导语。

报告是 8 到 12 页 PDF。顾问确认前每页水印是「草稿，不得发给客户」。确认接口 `POST /api/plan/{id}/confirm` 只去掉水印，不改金额。文件写明：给持牌中介顾问使用，不构成投保建议，不收保费，不算佣金；若要替换已有保单，请勿先退保。

扩充后规则基线为 238/259（原始 153 条子集仍是 151 条判对）。家庭保障规划的路由用例在 `tests/test_family_router.py`，没有并进那 153 条，避免把基线口径改掉。评测表里的保险 120 条含这套扩充后的保险用例，四行分母相加等于 259。

条款对比和核保初筛也是单独的规则意图。点「示例条款对比」会并列三款虚构重疾并标出不一样的行。点「示例核保初筛」会给出甲状腺结节、脂肪肝等常见口径，以及旧保单缺了哪一类。底部写明不构成承保承诺，也不能让客户隐瞒告知。旧评测里的「比较两款保费」和「核保不通过之后」仍走原来的意图。

理赔问答是单独的规则意图。问「理赔流程」「既往症」「免赔额」，或香港繁体的「理賠」「預批」「等候期」，会出步骤条、材料卡和合规提示，不判断能不能获赔。页面上的「示例理赔问答」「等待期示例」在两种语言里各有一句演示问题。旧评测里的「出险后理赔要准备什么」仍走业务流程，避免把基线改掉。

顶部可以切到「香港繁體 (HKD / USD)」。香港模式使用另一套虚构产品（`data/family/hk_products.json`）和港元口径的缺口参数，示例家庭是夫妻 36 岁 / 34 岁、子女 6 岁、家庭年收入 HK$1,200,000、按揭 HK$4,500,000、流动资产 HK$800,000。港元与美元按写死的示例汇率 1 USD = 7.8 HKD 换算。多元货币储蓄的现金价值表由固定公式生成，并写明不是官方保单利益说明书，也不保证回报。

## 声明

演示目录里的产品不是在售产品，也不是报价。线上知识库 `local-test/kb` 摘自保险公司官网公开披露的条款和说明书，带出处链接，查询结果不是投保建议。理财样本不受存款保险保障。知识库摘录不是法律意见。正式销售以合同、风险揭示书和持牌机构的合规要求为准。

## 正式部署

线上容器以仓库根目录的 `Dockerfile` 为准：基础镜像 `python:3.12-slim`，工作目录 `/srv/local-test`，只复制 `local-test/`，启动命令是 `python server.py`。这是 `local-test/server.py` 里的标准库 HTTP 服务。本机演示用的 `python -m insurance_assistant` 不在这个镜像里。

Render 注入 `PORT` 时，进程监听 `0.0.0.0:$PORT`。没注入 `PORT` 时只监听 `127.0.0.1`。健康检查是 `GET /api/meta`。`render.yaml` 打开了 `autoDeploy`，合并到 main 后会重新部署。

| 平台 | 操作 |
|---|---|
| **Render** | Dashboard → New → Blueprint → 连接本仓库，读取 `render.yaml`。填 `OPENAI_API_KEY`。模型名可以写 `OPENAI_MODEL` 或 `LLM_MODEL`，`server.py` 两个都读，`LLM_MODEL` 优先。`ZHIQUAN_SECRET` 可以自己填；没填时仍使用 Blueprint 里 `generateValue` 生成的 `HENGCE_SECRET`。 |
| Railway、Koyeb、Fly.io | 使用同一份 `Dockerfile`。平台注入 `PORT`。 |

免费档闲置后会休眠，冷启动时 `/api/meta` 会多等一会儿。没有模型密钥时，条款问答改为直接展示检索到的原文段落，服务仍然能启动。
