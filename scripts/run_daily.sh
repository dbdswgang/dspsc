#!/usr/bin/env bash
# 本地(Linux/Mac)/GitHub Actions 通用入口
# 自动检测可用 Python: PYTHON_BIN > python3.11 > python3 > python
# 用版本输出验证，排除无效/占位解释器
set -uo pipefail
cd "$(dirname "$0")/.."

PY=""
if [ -n "${PYTHON_BIN:-}" ] && "$PYTHON_BIN" -c "import sys; print(sys.version_info[0])" >/dev/null 2>&1; then
    PY="$PYTHON_BIN"
fi
if [ -z "$PY" ]; then
    for c in python3.11 python3 python; do
        if command -v "$c" >/dev/null 2>&1; then
            out="$($c -c "import sys; print(sys.version_info[0])" 2>/dev/null || true)"
            if [ -n "$out" ]; then
                PY="$c"
                break
            fi
        fi
    done
fi

if [ -z "$PY" ]; then
    echo "[ERROR] No usable Python found. Set PYTHON_BIN or install Python 3.11."
    exit 1
fi

echo "Using interpreter: $PY"
"$PY" -c "import sys; print('Python ' + sys.version.split()[0])"
echo
exec "$PY" run_daily.py
