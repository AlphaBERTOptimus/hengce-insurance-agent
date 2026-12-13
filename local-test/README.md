# 知全 · 本地演示站「条款资料库」

线上由仓库根目录 Dockerfile 启动：工作目录 `/srv/local-test`，命令 `python server.py`。
Render 注入 `PORT` 时监听 `0.0.0.0:$PORT`，健康检查是 `GET /api/meta`。
本机不设 `PORT` 时仍只监听 `127.0.0.1`，端口默认 8765（`ZHIQUAN_PORT` 可改，没设时仍认 `HENGCE_PORT`）。

## 家庭缺口演示 `/gap`

介绍页是 `/gap`，工作台是 `/gap/workbench`。不登录。案例存在浏览器本地；计算和 PDF 由这台进程现算，不写进 sqlite，也不进访问事件。免费实例没有持久磁盘，不要把确认记录当成账号权限。本工具不标价，也不写进资料库套餐。规则见仓库 `docs/gap-workbench-rules.md`，操作见 `docs/gap-workbench-guide.md`。既有 `/api/advisor-gap` 不走这套口径。

## 启动
```
python3 server.py                       # 本机 http://127.0.0.1:8765
PORT=8000 python3 server.py             # 与容器一致：http://0.0.0.0:8000
python3 tools/set_plan.py --email 某账号 --plan pro --months 1   # 还没接支付，先用命令开通专业版
```
环境变量优先用 `ZHIQUAN_` 开头：`ZHIQUAN_HOST`、`ZHIQUAN_PORT`（仅本机）、`ZHIQUAN_CATALOG`、`ZHIQUAN_DB`、`ZHIQUAN_SECRET`、`ZHIQUAN_LLM=off`、`ZHIQUAN_ADMIN_EMAILS`、`ZHIQUAN_PRO_EMAILS`。同名的 `HENGCE_` 变量仍然有效，只有新名字没设时才用。另外还有 `PORT`（有则监听 0.0.0.0）、`DATABASE_URL`、`ZHIPU_API_KEY`（或 `OPENAI_API_KEY`）。
`ZHIQUAN_PRO_EMAILS`（或仍在用的 `HENGCE_PRO_EMAILS`）是逗号分隔的邮箱，忽略大小写和空格。名单里的邮箱在注册或登录后自动成为专业版。不设置时，注册和登录不会因此开通专业版。
用户库默认在 `data/zhiquan.db`。如果旁边已经有 `data/hengce.db` 而新文件还不存在，会继续用原来的文件。本地配置在 `config.local.ini`，这两项不进仓库。知识库 `kb/`（含 `catalog.db`）在这个私密仓库里，线上问答要用。

## 数据放在哪
这是演示环境。账号、预约和开通申请写在一个 sqlite 文件里，路径由下面的规则决定（见 `hengce_core/store.py`）：

1. 设了 `ZHIQUAN_DB` 就用这个文件；没设时再用 `HENGCE_DB`。以后如果挂上持久磁盘，把路径指到磁盘上即可。
2. 两个都没设、但 `DATABASE_URL` 是 `sqlite:` URL 时，用 URL 里的文件。
3. 其他 `DATABASE_URL`（例如 Postgres）现在不会连接，启动时在 stderr 说明。要接的话改 `hengce_core/store.py` 这一处。

Render 免费 Web 服务没有持久磁盘，进程一重启，上面的 sqlite 文件会消失，注册、预约和开通申请一起没了。页面上写了这句话，隐私政策里也有。不要在这里填证件号、银行卡或详细财务信息。

登录 Cookie（`hc_sess`）和人机校验不是进程内存里的表。Cookie 是 HMAC，内容是用户编号、口令代数和到期时间，不放密码。校验题编号是「到期时间.随机数.HMAC」，答案不在编号里。密钥优先是 `ZHIQUAN_SECRET`，没设时用 `HENGCE_SECRET`。Render 上请设一个长随机串：环境变量会留下，磁盘不会。两个都没设的时候，密钥写在 sqlite 旁边的 `zhiquan.secret`；如果那里还只有原来的 `hengce.secret`，会继续用它。磁盘清空后签名也失效。

同一进程里一道校验题只能用一次。进程重启后，只要密钥没变而且题目还没过期（5 分钟），已经显示在页面上的题目仍能提交；那张图的地址会 404，因为图片字节只缓存在内存里。改密码或退出登录会增加口令代数，旧 Cookie 随之失效。账号行本身仍然在 sqlite 里，磁盘没了就得重新注册。

## 登录、找回和发信
没配发信时不做邮箱验证，注册成功后直接登录。配了下面的发信变量之后，新注册必须先打开邮件里的验证链接才能登录。频率限制都在这一台进程的内存或 sqlite 里，不依赖外部服务：

- 登录失败：同一邮箱 15 分钟内 5 次，或同一 IP 15 分钟内 30 次，返回 429，提示 15 分钟后再试。成功登录会清掉这个邮箱的失败计数。
- 注册成功：同一 IP、同一访客 24 小时内最多 5 次，记在 sqlite，返回 429。另外同一 IP 每小时最多 20 次注册尝试（含未成功的）。
- 人机校验发题：同一 IP 10 分钟内 40 次，返回 429。可用 `ZHIQUAN_CAPTCHA_PER_10MIN` 改成正整数，0 或空则用默认。没设时仍认 `HENGCE_CAPTCHA_PER_10MIN`。
- 找回密码：同一 IP、同一邮箱各 15 分钟内 5 次，返回 429。可用 `ZHIQUAN_FORGOT_PER_15MIN` 调整，没设时仍认 `HENGCE_FORGOT_PER_15MIN`。
- 预约：同一 IP 每小时 10 次。

发信配了才启用。两种方式，Resend 优先：

- `RESEND_API_KEY` 和 `ZHIQUAN_MAIL_FROM` 都有值时，用 Resend。没设发件名时仍认 `HENGCE_MAIL_FROM`。可选 `ZHIQUAN_MAIL_API_URL`、`ZHIQUAN_PUBLIC_URL`（验证和重置链接的站点地址，默认 `https://hengce-assistant.onrender.com`）。旧的 `HENGCE_MAIL_API_URL` 和 `HENGCE_PUBLIC_URL` 在新名字没设时继续生效。
- 否则若有 `SMTP_HOST`，再用 `SMTP_FROM` 或上面的发件名。可选 `SMTP_PORT`（默认 587）、`SMTP_USER`、`SMTP_PASSWORD`、`SMTP_TLS`（默认开启，设为 `0` 则不 STARTTLS）。

没配发信时：注册后可以直接登录，页面不写“已发送验证邮件”；找回密码页写明演示环境暂未开通邮件找回，请重新注册，或通过页面底部的预约方式联系管理员，提交也不会显示成发信成功。配了发信时：新注册要先打开邮件里的 `/verify?token=` 才能登录；找回密码会把重置链接发到邮箱。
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
