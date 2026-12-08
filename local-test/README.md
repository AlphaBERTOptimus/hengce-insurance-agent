# 衡策 · 专业版「全市场保险产品」

线上由仓库根目录 Dockerfile 启动：工作目录 `/srv/local-test`，命令 `python server.py`。
Render 注入 `PORT` 时监听 `0.0.0.0:$PORT`，健康检查是 `GET /api/meta`。
本机不设 `PORT` 时仍只监听 `127.0.0.1`，端口默认 8765（`HENGCE_PORT` 可改）。

## 启动
```
python3 server.py                       # 本机 http://127.0.0.1:8765
PORT=8000 python3 server.py             # 与容器一致：http://0.0.0.0:8000
python3 tools/set_plan.py --email 某账号 --plan pro --months 1   # 还没接支付，先用命令开通专业版
```
环境变量：`PORT`（有则监听 0.0.0.0）、`HENGCE_HOST`、`HENGCE_PORT`（仅本机）、`HENGCE_CATALOG`、`HENGCE_DB`、`DATABASE_URL`、`HENGCE_SECRET`、`HENGCE_LLM=off`、`HENGCE_ADMIN_EMAILS`、`ZHIPU_API_KEY`（或 `OPENAI_API_KEY`）。
用户库默认在 `data/hengce.db`，本地配置在 `config.local.ini`，这两项不进仓库。知识库 `kb/`（含 `catalog.db`）在这个私密仓库里，线上问答要用。

## 数据放在哪
这是演示环境。账号、预约和开通申请写在一个 sqlite 文件里，路径由下面的规则决定（见 `hengce_core/store.py`）：

1. 设了 `HENGCE_DB` 就用这个文件。以后如果挂上持久磁盘，把 `HENGCE_DB` 指到磁盘上的路径即可。
2. 没设 `HENGCE_DB`、但 `DATABASE_URL` 是 `sqlite:` URL 时，用 URL 里的文件。
3. 其他 `DATABASE_URL`（例如 Postgres）现在不会连接，启动时在 stderr 说明。要接的话改 `hengce_core/store.py` 这一处。

Render 免费 Web 服务没有持久磁盘，进程一重启，上面的 sqlite 文件会消失，注册、预约和开通申请一起没了。页面上写了这句话，隐私政策里也有。不要在这里填证件号、银行卡或详细财务信息。

登录 Cookie（`hc_sess`）和人机校验不是进程内存里的表。Cookie 是 HMAC，内容是用户编号、口令代数和到期时间，不放密码。校验题编号是「到期时间.随机数.HMAC」，答案不在编号里。密钥是 `HENGCE_SECRET`。Render 上请设一个长随机串：环境变量会留下，磁盘不会。没设的时候，密钥写在 sqlite 旁边的 `hengce.secret`，磁盘清空后签名也失效。

同一进程里一道校验题只能用一次。进程重启后，只要密钥没变而且题目还没过期（5 分钟），已经显示在页面上的题目仍能提交；那张图的地址会 404，因为图片字节只缓存在内存里。改密码或退出登录会增加口令代数，旧 Cookie 随之失效。账号行本身仍然在 sqlite 里，磁盘没了就得重新注册。
`python3 tools/import_free30.py` 可把现有 30 款重新导入 `kb/catalog.db`（仓库里已有建好的库，可重复执行）。

## 目录与知识库
- `kb/catalog.db`：SQLite。products（目录）/ documents（每款登记的文件）/ passages（切段正文 + 要点）。
- `kb/md/`：30 款说明书、条款切段副本；`kb/fields/`：30 份责任免除 / 给付比例要点副本；`kb/catalog_free30.csv`：30 款目录。
- 新增产品：`python3 tools/ingest.py --help`（单款或一家保司一个 CSV；只读本地 PDF / md / txt，不联网）。

## 档位
- 免费版：0 元，注册起 7 天，每天 30 次（问答 + 测算合计），只检索 free_tier=1 的 30 款，含保障缺口测算。
- 专业版：标价 2299 元 / 月或 22990 元 / 年，不提高。定价页按月是首次订阅 5 折，原价划线，折后 1149.5 元 / 月；按年是首次订阅 9 折，原价划线，折后 20691 元 / 年（折合 1724.25 元 / 月）。检索库里全部已入库产品，含测算，另有「责任免除 / 给付比例」要点入口和「产品对比」（选 2~3 款并排看这两项要点，接口 GET /api/pro/compare?ids=a,b[,c]，免费版 403，不计次）。每天 2000 次（问答和测算合计，2026-12-03 已确认）。

## 专业版工作台新增（2026-12-03，本地）
- 利益演示（GET /api/pro/benefit/products，POST /api/pro/benefit）：只用 kb/benefit/*.json，并且每一格现金价值都要能在已入库产品说明书正文里对上，对不上就不展示。目前只有 HC-F30-15 对外展示（说明书示例：40 周岁男、年交 10 年），其他条件返回「数据补充中」，不外推。HC-F30-07 的文件仍在，但第 65 年现金价值在已入库正文里对不上，工作台显示「数据补充中」，不展示数字。重新生成 / 校验：`python3 tools/extract_benefit.py [--check]`。
- 产品对比：保留责任免除 / 给付比例要点，另加利益指标行（有表才显示数字）。
- 数据六项（GET /api/pro/data）：产品排行、保险公司评分、分红实现率、万能险结算利率、偿付能力、地区保费，全部「尚未收录」，写明缺什么资料。
- 获客（本人本地数据）：计划书 + 分享链接（/s/<token>，只读、可停用、专业版到期即失效）、需求大厅、客户管理、业绩看板。不代发消息。
- 以上接口免费版 403、未登录 401。

## 测试
```
python3 tests/test_pro_market.py        # 目录 30 款、档位范围、要点命中、只监听本机、禁用词
python3 tests/test_pro_tools.py         # 利益演示 / 对比利益指标 / 数据 / 获客：专业版可进、免费版 403、无数据不出数字
bash tests/verify_site.sh http://127.0.0.1:8765   # 原测试站验收脚本（服务需以 HENGCE_ADMIN_EMAILS=admin@test.local 启动）
```
规划见 PLAN.md。
