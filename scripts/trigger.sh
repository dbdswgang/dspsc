#!/usr/bin/env bash
# 触发云端出片（Linux/Mac）—— 供豆包 CLI 连接器 / 本地手动调用
# 先设置环境变量 GH_TOKEN=<GitHub PAT>，可选第一个参数为选题
set -uo pipefail
cd "$(dirname "$0")/.."
exec python3 scripts/trigger.py "$@"
