@echo off
REM 触发云端出片（Windows）—— 供豆包 CLI 连接器 / 本地手动调用
REM 先设置环境变量 GH_TOKEN=<GitHub PAT>，可选第一个参数为选题
cd /d "%~dp0.."

if "%~1"=="" (
    python scripts\trigger.py
) else (
    python scripts\trigger.py "%~1"
)
exit /b %ERRORLEVEL%
