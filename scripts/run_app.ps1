# PaperProof 0.4 —— 启动网页应用（安全运行环境启动器）
#
# 用法：
#   .\scripts\run_app.ps1
#   .\scripts\run_app.ps1 -Port 8501
#   .\scripts\run_app.ps1 -DbPath data\runtime\paperproof_0_1.db -StorageDir data\runtime\storage
#   .\scripts\run_app.ps1 -AcceptEnvironment   # 显式确认使用父 shell 继承的 PAPERPROOF_* 值
#
# 安全约束（Phase 5）：
# 1. 默认使用独立运行库与独立存储根（data\runtime\paperproof_0_1.db 与 data\runtime\storage），
#    不回落正式库 data\paperproof.db，也不回落正式 storage\。
# 2. 父 shell 中继承来的 PAPERPROOF_DB_PATH / PAPERPROOF_STORAGE_DIR / 正式数据确认开关
#    不会被静默采用：必须用 -DbPath / -StorageDir 显式覆盖，或加 -AcceptEnvironment 确认。
# 3. 仅在确需操作正式数据时使用 -AllowRealData（等价于显式设置
#    PAPERPROOF_ALLOW_REAL_DB=1 与 PAPERPROOF_ALLOW_REAL_STORAGE=1）；这不是常规操作，
#    应用页面与日志会持续警示。

param(
    [int]$Port = 8501,
    [string]$DbPath = "",
    [string]$StorageDir = "",
    [switch]$AcceptEnvironment,
    [switch]$AllowRealData
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

$envDb = $env:PAPERPROOF_DB_PATH
$envStorage = $env:PAPERPROOF_STORAGE_DIR
$envAckDb = $env:PAPERPROOF_ALLOW_REAL_DB
$envAckStorage = $env:PAPERPROOF_ALLOW_REAL_STORAGE

$unconfirmed = @()
if (-not [string]::IsNullOrWhiteSpace($envDb) -and [string]::IsNullOrWhiteSpace($DbPath) -and -not $AcceptEnvironment) {
    $unconfirmed += "PAPERPROOF_DB_PATH=$envDb"
}
if (-not [string]::IsNullOrWhiteSpace($envStorage) -and [string]::IsNullOrWhiteSpace($StorageDir) -and -not $AcceptEnvironment) {
    $unconfirmed += "PAPERPROOF_STORAGE_DIR=$envStorage"
}
if (-not [string]::IsNullOrWhiteSpace($envAckDb) -and -not $AcceptEnvironment -and -not $AllowRealData) {
    $unconfirmed += "PAPERPROOF_ALLOW_REAL_DB=$envAckDb"
}
if (-not [string]::IsNullOrWhiteSpace($envAckStorage) -and -not $AcceptEnvironment -and -not $AllowRealData) {
    $unconfirmed += "PAPERPROOF_ALLOW_REAL_STORAGE=$envAckStorage"
}
if ($unconfirmed.Count -gt 0) {
    Write-Output "[REFUSED] 检测到从父 shell 继承的 PAPERPROOF 环境变量，未启动应用："
    foreach ($item in $unconfirmed) {
        Write-Output "  - $item"
    }
    Write-Output "请改用 -DbPath / -StorageDir 显式指定独立运行库与独立存储根，"
    Write-Output "或添加 -AcceptEnvironment 显式确认使用上述继承值。"
    Write-Output "若确需操作正式数据，请显式添加 -AllowRealData（不是常规操作）。"
    exit 2
}

if ([string]::IsNullOrWhiteSpace($DbPath)) {
    if (-not [string]::IsNullOrWhiteSpace($envDb)) {
        $DbPath = $envDb
    } else {
        $DbPath = Join-Path $root "data\runtime\paperproof_0_1.db"
    }
}
if ([string]::IsNullOrWhiteSpace($StorageDir)) {
    if (-not [string]::IsNullOrWhiteSpace($envStorage)) {
        $StorageDir = $envStorage
    } else {
        $StorageDir = Join-Path $root "data\runtime\storage"
    }
}

$env:PAPERPROOF_DB_PATH = $DbPath
$env:PAPERPROOF_STORAGE_DIR = $StorageDir

if ($AllowRealData) {
    $env:PAPERPROOF_ALLOW_REAL_DB = "1"
    $env:PAPERPROOF_ALLOW_REAL_STORAGE = "1"
    Write-Output "[WARN] 已显式确认操作正式数据（-AllowRealData）：这不是常规演示模式。"
}

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "未找到虚拟环境解释器：$python"
}

Write-Output "运行库：$env:PAPERPROOF_DB_PATH"
Write-Output "存储根：$env:PAPERPROOF_STORAGE_DIR"
if ($env:PAPERPROOF_ALLOW_REAL_DB -eq "1" -or $env:PAPERPROOF_ALLOW_REAL_STORAGE -eq "1") {
    Write-Output "[WARN] 正式数据确认开关已启用：PAPERPROOF_ALLOW_REAL_DB=$($env:PAPERPROOF_ALLOW_REAL_DB)，PAPERPROOF_ALLOW_REAL_STORAGE=$($env:PAPERPROOF_ALLOW_REAL_STORAGE)"
}
Write-Output "访问地址：http://localhost:$Port"
& $python -m streamlit run (Join-Path $root "app.py") --server.port $Port --server.headless true
exit $LASTEXITCODE
