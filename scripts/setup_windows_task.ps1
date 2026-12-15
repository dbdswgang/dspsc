# 注册 Windows 任务计划：每天北京时间 08:00 自动生成成片
# 用法（以管理员身份运行 PowerShell）：
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows_task.ps1
$ErrorActionPreference = "Stop"
$taskName = "玄学科普短视频每日生成"
$root = Split-Path -Parent $PSScriptRoot
$bat = Join-Path $root "scripts\run_daily.bat"

if (-not (Test-Path $bat)) { throw "找不到入口脚本：$bat" }

$action = New-ScheduledTaskAction -Execute $bat
$trigger = New-ScheduledTaskTrigger -Daily -At "08:00"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Description "玄学科普短视频自动生成（仅生成+人工审核，不含自动发布）" | Out-Null
Write-Host "已注册任务计划：$taskName，每天 08:00 运行"
