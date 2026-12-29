# 注册 / 更新「量化模拟盘-每日信号」计划任务（每天 00:00 跑 每日信号.ps1）
# 用法：在 量化模拟 目录下  pwsh -File 注册每日任务.ps1
#       或右键本文件 →「使用 PowerShell 运行」
# 说明：任务以当前用户身份运行（InteractiveToken，不需要管理员），
#       电脑关机/注销时错过的那次会在下次登录后补跑（StartWhenAvailable）。
$ErrorActionPreference = 'Stop'

$name   = '量化模拟盘-每日信号'
$script = Join-Path $PSScriptRoot '每日信号.ps1'
$exe    = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$desc   = '见微 每日 00:00：刷新 5 只标的行情 → 入库 量化.db → 纸面推进 → 画图 → 全市场快照（全市场.py）'

if (-not (Test-Path $script)) { throw "找不到 $script" }
if (-not (Test-Path $exe))    { throw "找不到 $exe" }

$sid   = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$start = (Get-Date).Date.AddDays(1)          # 从明天 00:00 起
$bound = $start.ToString('yyyy-MM-dd') + 'T00:00:00'

$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>$desc</Description>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>$sid</UserId>
      <LogonType>InteractiveToken</LogonType>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>true</WakeToRun>
    <IdleSettings>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
  </Settings>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>$bound</StartBoundary>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>$exe</Command>
      <Arguments>-NoProfile -ExecutionPolicy Bypass -File "$script"</Arguments>
      <WorkingDirectory>$PSScriptRoot</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@

# schtasks /XML 要求 UTF-16 LE + BOM
$tmp = Join-Path $env:TEMP ('jw_task_' + [guid]::NewGuid().ToString('N') + '.xml')
[System.IO.File]::WriteAllText($tmp, $xml, [System.Text.Encoding]::Unicode)
try {
    & schtasks.exe /Create /TN $name /XML $tmp /F
    if ($LASTEXITCODE -ne 0) { throw "schtasks 注册失败（exit=$LASTEXITCODE）" }
    Write-Host ''
    Write-Host '已注册，当前设置：' -ForegroundColor Green
    & schtasks.exe /Query /TN $name /FO LIST
} finally {
    Remove-Item $tmp -ErrorAction SilentlyContinue
}
