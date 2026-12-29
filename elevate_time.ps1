$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot '输出\elevate_time_result.txt'
try {
    $t = Get-ScheduledTask -TaskName '量化模拟盘-每日信号'
    $tr = $t.Triggers[0]
    $tr.StartBoundary = '2026-11-26T00:00:00'
    Set-ScheduledTask -TaskName '量化模拟盘-每日信号' -Trigger $tr | Out-Null
    'OK' | Out-File -FilePath $out -Encoding UTF8
} catch {
    "FAIL: $($_.Exception.Message)" | Out-File -FilePath $out -Encoding UTF8
}
try {
    $n = (Get-ScheduledTask -TaskName '量化模拟盘-每日信号').Triggers[0].StartBoundary
    "StartBoundary=$n" | Out-File -FilePath $out -Append -Encoding UTF8
} catch {}
