@echo off
REM 本地手动 / 任务计划通用入口
cd /d "%~dp0.."
python3.11 run_daily.py
exit /b %ERRORLEVEL%
