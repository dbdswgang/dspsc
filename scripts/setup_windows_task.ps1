# Register Windows Scheduled Task: run short video generation daily at 08:00 (Beijing)
# Usage (run PowerShell as Administrator):
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows_task.ps1
# Generates a wrapper bat with detected Python/ffmpeg absolute paths, so the task
# won't fail on the Microsoft Store python stub or ffmpeg not being in PATH.
$ErrorActionPreference = "Stop"
$taskName = "XuanxueShortVideoDaily"
$root = Split-Path -Parent $PSScriptRoot
$bat = Join-Path $root "scripts\run_daily.bat"
$wrapper = Join-Path $root "scripts\_scheduled_run.bat"

if (-not (Test-Path $bat)) { throw "Entry script not found: $bat" }

function Test-PyPath($p) {
    if (-not $p -or -not (Test-Path $p)) { return $false }
    $out = & $p -c "import sys; print(sys.version.split()[0])" 2>$null
    return (($LASTEXITCODE -eq 0) -and ([bool]$out))
}

# --- 1. Detect a usable Python (version output required; excludes Store stub) ---
$py = $null
$pyEnv = [Environment]::GetEnvironmentVariable("PYTHON_BIN", "Process")
if (Test-PyPath $pyEnv) { $py = $pyEnv }
if (-not $py) {
    $wb = Get-ChildItem "C:\Users\Administrator\.workbuddy\binaries\python\versions\*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if ($wb -and (Test-PyPath $wb.FullName)) { $py = $wb.FullName }
}
if (-not $py) {
    foreach ($c in @("python3.11", "python3", "python")) {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd -and (Test-PyPath $cmd.Source)) { $py = $cmd.Source; break }
    }
}
if (-not $py) { throw "No usable Python found. Set PYTHON_BIN to a real python.exe first." }

# --- 2. Detect ffmpeg / ffprobe absolute paths ---
function Find-Bin($name) {
    $key = $name.ToUpper() + "_BIN"
    $v = [Environment]::GetEnvironmentVariable($key, "Process")
    if ($v -and (Test-Path $v)) { return $v }
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $g = Get-ChildItem "C:\Users\Administrator\AppData\Local\Microsoft\WinGet\Packages\*\ffmpeg*\bin\$name.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($g) { return $g.FullName }
    return $null
}
$ffmpeg = Find-Bin "ffmpeg"
$ffprobe = Find-Bin "ffprobe"

# --- 3. Generate wrapper bat with detected paths, then call the main entry ---
$lines = @(
    "@echo off",
    "set PYTHON_BIN=$py",
    "set TTS_ENGINE=edge",
    "set TTS_VOICE=zh-CN-YunyangNeural"
)
if ($ffmpeg) { $lines += "set FFMPEG_BIN=$ffmpeg" }
if ($ffprobe) { $lines += "set FFPROBE_BIN=$ffprobe" }
$lines += "call `"%~dp0run_daily.bat`""
$lines += "exit /b %ERRORLEVEL%"
$lines | Set-Content -Path $wrapper -Encoding ASCII -Force

# --- 4. Register the scheduled task ---
$action = New-ScheduledTaskAction -Execute $wrapper
$trigger = New-ScheduledTaskTrigger -Daily -At "08:00"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Description "Short video generation (generate + human review only, NO auto publish)" | Out-Null
Write-Host "Registered task: $taskName, daily 08:00"
Write-Host "Python: $py"
Write-Host "ffmpeg: $ffmpeg"
Write-Host "ffprobe: $ffprobe"
Write-Host "Wrapper: $wrapper"
