# PaperProof 0.4 —— 初始化独立运行库（不触碰正式库 data/paperproof.db 与正式 storage\）
#
# 用法（-DbPath 必须显式指定；缺失即拒绝）：
#   .\scripts\init_db.ps1 -DbPath data\runtime\paperproof_0_1.db
#   .\scripts\init_db.ps1 -DbPath data\runtime\paperproof_0_1.db -StorageDir data\runtime\storage
#   .\scripts\init_db.ps1 -AcceptEnvironment   # 显式确认使用继承的 PAPERPROOF_DB_PATH
#
# 安全约束（Phase 5）：
# 1. 没有默认数据库路径：初始化/迁移不是常规操作，缺失 -DbPath 直接拒绝。
# 2. 不会静默采用父 shell 继承的 PAPERPROOF_* 值；需 -AcceptEnvironment 或显式参数覆盖。
# 3. 默认存储根为独立目录 data\runtime\storage（不是正式 storage\）；不会在脚本内
#    提前创建任何目录，目录创建由 Python 侧全部安全判定通过后再执行。
# 4. 仅确需操作正式数据时使用 -AllowRealData（显式设置两个正式数据确认开关）；
#    测试进程仍无条件拒绝正式库与正式存储。

param(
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
    Write-Output "[REFUSED] 检测到从父 shell 继承的 PAPERPROOF 环境变量，未执行初始化："
    foreach ($item in $unconfirmed) {
        Write-Output "  - $item"
    }
    Write-Output "请显式传入 -DbPath / -StorageDir，或添加 -AcceptEnvironment 确认使用继承值。"
    exit 2
}

if ([string]::IsNullOrWhiteSpace($DbPath)) {
    if (-not [string]::IsNullOrWhiteSpace($envDb) -and $AcceptEnvironment) {
        $DbPath = $envDb
    } else {
        Write-Output "[REFUSED] 必须显式指定 -DbPath <数据库路径>：init_db 不再有默认数据库路径。"
        Write-Output "初始化/迁移不是常规操作；旧默认路径可能指向正式库 data\paperproof.db，已移除。"
        Write-Output "常规开发示例：.\scripts\init_db.ps1 -DbPath data\runtime\paperproof_0_1.db"
        Write-Output "仅确需操作正式数据时，才使用 -AllowRealData（不是常规操作）。"
        exit 2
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
    Write-Output "[WARN] 已显式确认操作正式数据（-AllowRealData）：这不是常规操作。"
}

# 不在此处创建任何目录；安全判定与目录创建统一交给 scripts\init_db.py。
Write-Output "[INFO] 初始化/迁移不是常规操作；目标数据库：$DbPath"
Write-Output "[INFO] 存储根：$StorageDir"

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "未找到虚拟环境解释器：$python"
}

& $python (Join-Path $root "scripts\init_db.py") --db $DbPath
exit $LASTEXITCODE
