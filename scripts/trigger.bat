@echo off
REM 触发云端出片（Windows）—— 供豆包 CLI 连接器 / 本地手动调用
REM 先设置环境变量 GH_TOKEN=<GitHub PAT>，可选第一个参数为选题
cd /d "%~dp0.."
set "PY="

if defined PYTHON_BIN (
    "%PYTHON_BIN%" -c "import sys; print(sys.version_info[0])" >nul 2>nul && set "PY=%PYTHON_BIN%"
)

for %%C in (python3.11 python3 python) do (
    if not defined PY (
        for /f "delims=" %%V in ('%%C -c "import sys; print(sys.version_info[0])" 2^>nul') do (
            if not defined PY set "PY=%%C"
        )
    )
)

if not defined PY (
    echo [ERROR] No usable Python found. Set PYTHON_BIN to the full path of a python.exe.
    exit /b 1
)

"%PY%" scripts\trigger.py %*
exit /b %ERRORLEVEL%
