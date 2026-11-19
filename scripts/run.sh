#!/usr/bin/env bash
# 一条命令启动衡策保险助手。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -m pip install -q -r requirements.txt
exec python3 -m insurance_assistant
