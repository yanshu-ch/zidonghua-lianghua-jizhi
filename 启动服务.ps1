# 见微投资台服务：8899 没在监听就后台启动 服务.py
$ErrorActionPreference = "SilentlyContinue"
$base = "."
$py = Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
$alive = $false
try {
  $c = New-Object System.Net.Sockets.TcpClient
  $c.Connect("127.0.0.1", 8899)
  $alive = $c.Connected
  $c.Close()
} catch { $alive = $false }
if (-not $alive) {
  Start-Process -FilePath $py -ArgumentList @("$base\服务.py", "8899") -WorkingDirectory $base -WindowStyle Hidden
  Start-Sleep -Milliseconds 1500
}
exit 0
