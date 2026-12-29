# Jianwei 7x24 watchdog: keeps 8899 service AND the Cloudflare quick tunnel alive.
# Records the current public URL to 输出\公网地址.txt every time the tunnel restarts.
# Single instance via mutex Local\JianweiDuty.
$ErrorActionPreference = 'SilentlyContinue'
$base   = '.'
$outDir = Join-Path $base '输出'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$log    = Join-Path $outDir '值守守护.log'
$tunLog = Join-Path $outDir '隧道.log'
$urlFile= Join-Path $outDir '公网地址.txt'
$py = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$cf = './tools\cloudflared.exe'
$EnableTunnel = $false  # ICP filing period: tunnel off; set $true to re-enable

$mutex = New-Object System.Threading.Mutex($false, 'Local\JianweiDuty')
$got = $false
try { $got = $mutex.WaitOne(0) } catch { $got = $false }
if (-not $got) { exit 0 }

function Write-Log($msg) {
  $line = '[' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '] ' + $msg
  Add-Content -Path $log -Value $line -Encoding UTF8
}

function Test-Port {
  try {
    $c = New-Object System.Net.Sockets.TcpClient
    $c.Connect('127.0.0.1', 8899)
    $ok = $c.Connected
    $c.Close()
    return $ok
  } catch { return $false }
}

function Read-TunnelUrl {
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 2
    $txt = Get-Content -Path $tunLog -Raw -ErrorAction SilentlyContinue
    if ($txt) {
      $m = [regex]::Match($txt, 'https://[a-z0-9-]+\.trycloudflare\.com')
      if ($m.Success) { return $m.Value }
    }
  }
  return $null
}

Write-Log 'watchdog start (60s loop; service 8899 only, tunnel disabled during ICP filing)'
while ($true) {
  if (-not (Test-Port)) {
    Start-Process -FilePath $py -ArgumentList @("$base\服务.py", '8899', '127.0.0.1') -WorkingDirectory $base -WindowStyle Hidden -RedirectStandardError (Join-Path $outDir '服务启动错误.log')
    Write-Log '8899 not listening -> launched 服务.py'
    Start-Sleep -Seconds 8
    if (Test-Port) { Write-Log 'service recovered' } else { Write-Log 'service still down, retry next round' }
  }

  # ---- 备案期：公网隧道已关闭（$EnableTunnel = $false），只保本机 8899 可用 ----
  if ($EnableTunnel) {
    $tun = Get-Process -Name cloudflared -ErrorAction SilentlyContinue
    if (-not $tun) {
      Remove-Item -Path $tunLog -Force -ErrorAction SilentlyContinue
      Start-Process -FilePath $cf -ArgumentList @('tunnel', '--protocol', 'http2', '--url', 'http://127.0.0.1:8899', '--no-autoupdate') -RedirectStandardError $tunLog -RedirectStandardOutput ($tunLog + '.out') -WindowStyle Hidden
      Write-Log 'cloudflared not running -> started quick tunnel'
      $url = Read-TunnelUrl
      if ($url) {
        $body = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + "`r`n" + $url + "`r`n"
        [System.IO.File]::WriteAllText($urlFile, $body, (New-Object System.Text.UTF8Encoding($true)))
        Write-Log ('tunnel url -> ' + $url)
      } else {
        Write-Log 'tunnel started but url not captured yet'
      }
    }
  }
  Start-Sleep -Seconds 60
}
