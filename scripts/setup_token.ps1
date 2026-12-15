# 交互式设置 GH_TOKEN 环境变量（token 输入时不显示，不写入任何文件）
# 用法：在本目录打开 PowerShell，运行  powershell -ExecutionPolicy Bypass -File scripts\setup_token.ps1
$ErrorActionPreference = "Stop"
$secure = Read-Host "请粘贴 GitHub PAT（ghp_ 开头，输入时不显示）" -AsSecureString
$token = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
)
if (-not $token.StartsWith("ghp_")) {
    Write-Host "[WARN] 值不是以 ghp_ 开头，请确认是否复制正确。"
}
setx GH_TOKEN $token | Out-Null
Write-Host "[OK] GH_TOKEN 已设置为用户环境变量。"
Write-Host "注意：setx 对新进程生效，请重启已打开的终端 / WorkBuddy 后再触发。"
