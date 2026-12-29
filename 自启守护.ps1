# 见微 · 开机自启守护
# 由 Startup\见微自启.lnk 隐藏启动；负责保持 8899 服务与固定公网隧道在线。
# 固定地址由 localtunnel 子域提供；若子域被占，日志里会提示，改 $sub 即可。
$ErrorActionPreference = 'SilentlyContinue'
$base = '.'
$outDir = Join-Path $base '输出'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$log = Join-Path $outDir '自启守护.log'
$tunnelOut = Join-Path $outDir '固定隧道.log'
$tunnelErr = Join-Path $outDir '固定隧道错误.log'
$pidFile = Join-Path $outDir '固定隧道.pid'
$healthJs = Join-Path $base '健康检查.js'
$sub = 'your-subdomain'
$fixedUrl = "https://$sub.loca.lt"
$py = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$node = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe'
$lt = './node_modules\localtunnel\bin\lt.js'

$mutex = New-Object System.Threading.Mutex($false, 'Local\JianweiSiteWatchdog')
$got = $false
try { $got = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $got = $true }
if (-not $got) { exit 0 }

function Write-Log([string]$msg) {
  try {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $log -Value $line -Encoding UTF8
    $f = Get-Item $log -ErrorAction SilentlyContinue
    if ($f -and $f.Length -gt 2MB) {
      Move-Item $log ($log + '.1') -Force
      New-Item -ItemType File -Path $log -Force | Out-Null
    }
  } catch {}
}

function Test-Port([int]$port) {
  $c = New-Object System.Net.Sockets.TcpClient
  try { return $c.ConnectAsync('127.0.0.1', $port).Wait(1200) } catch { return $false } finally { $c.Close() }
}

function Get-TunnelPid {
  if (Test-Path $pidFile) {
    $raw = (Get-Content $pidFile -Raw -ErrorAction SilentlyContinue).Trim()
    $n = 0
    if ([int]::TryParse($raw, [ref]$n)) { return $n }
  }
  return 0
}

function Test-Process([int]$procId) {
  if ($procId -le 0) { return $false }
  return [bool](Get-Process -Id $procId -ErrorAction SilentlyContinue)
}

function Find-ExistingTunnel {
  try {
    $procs = Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction Stop
    foreach ($p in $procs) {
      if ($p.CommandLine -and $p.CommandLine -like "*$lt*" -and $p.CommandLine -like "*--subdomain*$sub*") {
        return [int]$p.ProcessId
      }
    }
  } catch {}
  return 0
}

function Start-ServiceApp {
  Write-Log '8899 未监听，启动 服务.py'
  Start-Process -FilePath $py -ArgumentList @("$base\服务.py", '8899') -WorkingDirectory $base -WindowStyle Hidden | Out-Null
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 750
    if (Test-Port 8899) { Write-Log '服务已监听 8899'; return $true }
  }
  Write-Log '服务启动超时：8899 仍未监听'
  return $false
}

function Start-Tunnel {
  $existing = Find-ExistingTunnel
  if ($existing -gt 0) {
    Set-Content -Path $pidFile -Value $existing -Encoding ASCII
    Write-Log "已接管现有隧道进程 PID=$existing"
    return $true
  }
  try {
    $stale = Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction Stop | Where-Object {
      $_.CommandLine -and $_.CommandLine -like "*$lt*" -and $_.CommandLine -like "*--port*8899*"
    }
    foreach ($s in $stale) {
      Stop-Process -Id $s.ProcessId -Force -ErrorAction SilentlyContinue
      Write-Log "清理残留隧道进程 PID=$($s.ProcessId)"
    }
  } catch {}
  Remove-Item $tunnelOut,$tunnelErr -Force -ErrorAction SilentlyContinue
  $p = Start-Process -FilePath $node -ArgumentList @($lt, '--port', '8899', '--local-host', '127.0.0.1', '--subdomain', $sub) -RedirectStandardOutput $tunnelOut -RedirectStandardError $tunnelErr -WindowStyle Hidden -PassThru
  if (-not $p) { Write-Log '启动隧道失败：Start-Process 无返回'; return $false }
  Set-Content -Path $pidFile -Value $p.Id -Encoding ASCII
  for ($i = 0; $i -lt 24; $i++) {
    Start-Sleep -Milliseconds 750
    $txt = ''
    if (Test-Path $tunnelOut) { $txt = Get-Content $tunnelOut -Raw -ErrorAction SilentlyContinue }
    if ($txt -and $txt -match [regex]::Escape($fixedUrl)) {
      Write-Log "固定隧道已上线 $fixedUrl (PID=$($p.Id))"
      return $true
    }
    if ($p.HasExited) { break }
  }
  $err = ''
  if (Test-Path $tunnelErr) { $err = (Get-Content $tunnelErr -Raw -ErrorAction SilentlyContinue) }
  Write-Log "固定隧道未拿到 $fixedUrl；stderr=$err"
  Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  return $false
}

function Test-PublicHealth {
  if (-not (Test-Path $healthJs)) { return $true }
  if (-not (Test-Path $node)) { return $true }
  & $node $healthJs *> $null
  return ($LASTEXITCODE -eq 0)
}

Write-Log "守护启动 sub=$sub url=$fixedUrl"
$loop = 0
while ($true) {
  $svcOk = Test-Port 8899
  if (-not $svcOk) { $svcOk = Start-ServiceApp }
  $tp = Get-TunnelPid
  if (-not (Test-Process $tp)) {
    if ($tp -gt 0) { Write-Log "隧道进程 $tp 已退出" }
    for ($k = 0; $k -lt 3; $k++) {
      if (Start-Tunnel) { break }
      Start-Sleep -Seconds 8
    }
  } elseif ($loop -gt 0 -and ($loop % 10) -eq 0 -and $svcOk) {
    if (-not (Test-PublicHealth)) {
      Write-Log "公网健康检查失败，重启隧道 PID=$tp"
      Stop-Process -Id $tp -Force -ErrorAction SilentlyContinue
      Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }
  }
  $loop++
  Start-Sleep -Seconds 30
}
