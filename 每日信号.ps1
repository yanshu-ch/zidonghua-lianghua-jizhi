# 每日收盘后：更新数据库行情 -> 重算信号快照 -> 推进纸面账户 -> 导出信号与全市场日报
$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$env:PYTHONIOENCODING = 'utf-8'

$pyCandidates = @(
    'python',
    'F:\dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe',
    'F:\Python313\python.exe'
)
$py = $pyCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $py) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source }
}
if (-not $py) { throw '找不到可用的 Python 解释器' }

$log = Join-Path $PSScriptRoot '输出\信号日志.txt'
$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
"`n===== $ts =====" | Out-File -FilePath $log -Append -Encoding UTF8
$failed = $false

function Run-Step {
    param([string]$Name, [string]$Script, [string[]]$StepArgs)
    "--- $Name ---" | Out-File -FilePath $log -Append -Encoding UTF8
    & $py (Join-Path $PSScriptRoot $Script) @StepArgs 2>&1 |
        Out-File -FilePath $log -Append -Encoding UTF8
    if ($LASTEXITCODE -ne 0) {
        "[失败] $Name，退出码 $LASTEXITCODE" | Out-File -FilePath $log -Append -Encoding UTF8
        $script:failed = $true
    }
}

Run-Step '更新A股日线' '自动值守.py' @('update', 'cn')
Run-Step '更新港股日线' '自动值守.py' @('update', 'hk')
Run-Step '更新美股日线' '自动值守.py' @('update', 'us')
Run-Step '重算策略快照' '自动值守.py' @('snapshots')

if (-not $failed) {
    Run-Step '纸面账户推进' '纸面.py' @('stepall')
    Run-Step '导出最新信号' '模拟盘.py' @('--latest', '--from-db')
}

"--- 刷新图表（可选）---" | Out-File -FilePath $log -Append -Encoding UTF8
& $py -c "import matplotlib" 2>$null
if ($LASTEXITCODE -eq 0) {
    Run-Step '刷新图表' '画图.py' @()
} else {
    '[跳过] 当前 Python 未安装 matplotlib' | Out-File -FilePath $log -Append -Encoding UTF8
}

Run-Step '全市场快照' '全市场.py' @()

if ($failed) {
    '[结束] 有步骤失败，请查看上方日志' | Out-File -FilePath $log -Append -Encoding UTF8
    exit 1
}
'[结束] 全部核心步骤完成' | Out-File -FilePath $log -Append -Encoding UTF8
