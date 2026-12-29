$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot '输出\elevate_result.txt'
try {
    $a = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType S4U
    Set-ScheduledTask -TaskName '量化模拟盘-每日信号' -Principal $a | Out-Null
    'OK' | Out-File -FilePath $out -Encoding UTF8
} catch {
    "FAIL: $($_.Exception.Message)" | Out-File -FilePath $out -Encoding UTF8
}
try {
    $t = Get-ScheduledTask -TaskName '量化模拟盘-每日信号'
    "LogonType=$($t.Principal.LogonType)" | Out-File -FilePath $out -Append -Encoding UTF8
} catch {}
