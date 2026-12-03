# 衡策 · 本地测试版

- 启动：`python3 server.py` → http://127.0.0.1:8765 （只监听本机）
- 配置：`config.local.ini`（参考 config.example.ini）或环境变量 HENGCE_ADMIN_EMAILS / ZHIPU_API_KEY / HENGCE_LLM=off / HENGCE_DB / HENGCE_PORT
- 首页由 `tools/build_index.py` 从 /workspace/hengce-market-preview/index.html 生成到 web/index.html
- 验收：`bash tests/verify.sh`（服务需以 HENGCE_ADMIN_EMAILS=admin@test.local 启动）；截图：`.shotvenv/bin/python tools/shots.py shots`
- Windows 包：hengce-local-test-win.zip（含 30 款产品资料，不要公开）
- kb/、data/、config.local.ini 已在 .gitignore；本目录未初始化 git，未推送任何地方。
