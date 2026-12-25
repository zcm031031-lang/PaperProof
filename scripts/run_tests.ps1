<#
受控测试启动器（Windows PowerShell）。

用法：
    .\scripts\run_tests.ps1
    .\scripts\run_tests.ps1 tests/test_db_access_policy.py -q
    .\scripts\run_tests.ps1 --collect-only -q

硬性规则：
1. 只使用项目内 .venv 的解释器，并在启动前校验版本为 3.11、路径确为该解释器。
2. 测试环境标记在解释器启动之前设置；退出时恢复调用方原有环境变量。
3. 环境标记只表示“本进程是测试进程”，不是数据库身份授权凭证；
   真实库访问仍由 database/db.py 的 A（进程模式）/ B（数据库身份）双重判定拒绝。
4. 不修改任何数据库配置（DB_PATH/REAL_DB_PATH 等），不绕过保护。
5. pytest 退出码原样透传。
#>

[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$PytestArgs
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$expected = '3.11'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Error "未找到项目虚拟环境解释器：$python"
    exit 3
}

# 测试环境标记必须在任何解释器启动之前设置；退出时恢复调用方原值。
$envNames = @('PAPERPROOF_TEST_MODE')
$saved = @{}
foreach ($name in $envNames) {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

$code = 0
try {
    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, '1', 'Process')
    }

    $version = & $python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "无法读取解释器版本：$python"
        exit 3
    }
    if ($version.Trim() -ne $expected) {
        Write-Error "解释器版本不符：期望 Python $expected，实际 $version（$python）"
        exit 3
    }

    $executable = & $python -c "import sys; print(sys.executable)"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $executable.Trim())) {
        Write-Error "无法确认解释器真实路径：$python"
        exit 3
    }
    $normalizedExpected = [System.IO.Path]::GetFullPath($python)
    $normalizedActual = [System.IO.Path]::GetFullPath($executable.Trim())
    if ($normalizedActual -ne $normalizedExpected) {
        Write-Error "解释器身份不符：期望 $normalizedExpected，实际 $normalizedActual"
        exit 3
    }

    if (-not $PytestArgs -or $PytestArgs.Count -eq 0) {
        $PytestArgs = @('tests')
    }

    & $python -m pytest @PytestArgs
    $code = $LASTEXITCODE
}
finally {
    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process')
    }
}

exit $code
