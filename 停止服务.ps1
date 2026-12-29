$ErrorActionPreference = "SilentlyContinue"
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -like '*服务.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Write-Host "已停止同竹顺投资台服务"
exit 0
