# 量化看盘：一个窗口看全部（调仓建议 / 多周期涨跌 / 实时K线 / 分时）
param([switch]$NoWindow)
$ErrorActionPreference = 'Continue'

$root   = Split-Path -Parent $MyInvocation.MyCommand.Path
$outDir = Join-Path $root '输出'
$py     = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$script = Join-Path $root '盯盘.py'
$html   = Join-Path $outDir '盯盘.html'
$pidFile = Join-Path $outDir '看盘.pid'

# 0) 单实例：按 pid 文件杀掉上一轮启动器，避免重复刷新
if (Test-Path $pidFile) {
    $oldPid = 0
    [int]::TryParse((Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1), [ref]$oldPid) | Out-Null
    if ($oldPid -gt 0 -and $oldPid -ne $PID) {
        try { Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue } catch {}
    }
}
Set-Content -Path $pidFile -Value $PID -Encoding ASCII

# 1) 清掉上一轮的 python 循环
Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*盯盘.py*' } |
    ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } catch {} }

# 2) 先生成一次，保证页面打开时就有数据
& $py $script 2>$null | Out-Null

# 3) 开窗口：默认 app 模式；-NoWindow 时只跑后台刷新，由外部用浏览器打开网页
if (-not $NoWindow) {
    $fileUri = ([System.Uri]$html).AbsoluteUri
    $browsers = @(
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
    ) | Where-Object { Test-Path $_ }

    if ($browsers.Count -gt 0) {
        Start-Process -FilePath $browsers[0] -ArgumentList @("--app=$fileUri", "--window-size=1360,940")
    } else {
        Start-Process $html
    }
}

# 4) 每 60 秒重算一次（页面自己也会 meta refresh）
while ($true) {
    try { & $py $script 2>$null | Out-Null } catch {}
    Start-Sleep -Seconds 60
}
