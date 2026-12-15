@echo off
REM 双击运行：调用 PowerShell 脚本交互式设置 GH_TOKEN（token 不回显、不写文件）
powershell -ExecutionPolicy Bypass -File "%~dp0setup_token.ps1"
pause
