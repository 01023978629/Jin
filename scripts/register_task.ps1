# Jin 24h AI hub - Windows Task Scheduler helper (register / status / remove)
#
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Status
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Unregister
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Port 8765 -Python C:\Python312\python.exe
#
# 무엇을 하나
#   로그인할 때 server.py 가 저절로 뜨도록 "JinServer" 작업을 등록합니다.
#   24시 큐 워커 + 자동 스케줄러는 server.py 안에서 돌기 때문에,
#   이 작업 하나만 살아 있으면 대표님 PC 가 켜져 있는 동안 24시 엔진이 계속 돕니다.
#   -Unregister 는 등록을 지우고, -Status 는 마지막/다음 실행 시각을 보여 줍니다.
#   관리자 권한은 필요 없습니다(현재 사용자, 로그온 시 실행, 제한된 권한).
#   서버는 기본 127.0.0.1 에만 열립니다.

[CmdletBinding(SupportsShouldProcess)]
param(
  [switch]$Keeper,
  [switch]$Unregister,
  [switch]$Status,
  [ValidateRange(1,65535)][int]$Port = 8765,
  [string]$TaskName = "JinServer",
  [string]$Python = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root      = Split-Path -Parent $ScriptDir
$Server    = Join-Path $Root "server.py"

function Find-PythonExe {
  param([string]$Given)
  $probe = 'import sys; assert sys.version_info >= (3, 8); print(sys.executable)'
  $candidates = @()
  if ($Given) {
    $candidates += @{ Exe = $Given; Args = @() }
  } else {
    $candidates += @{ Exe = (Join-Path $Root '.venv\Scripts\python.exe'); Args = @() }
    $candidates += @{ Exe = 'py'; Args = @('-3') }
    $candidates += @{ Exe = 'python'; Args = @() }
    $localPython = Join-Path $env:LOCALAPPDATA 'Python'
    foreach ($dir in (Get-ChildItem -LiteralPath $localPython -Directory -Filter 'pythoncore-*' -ErrorAction SilentlyContinue)) {
      $candidates += @{ Exe = (Join-Path $dir.FullName 'python.exe'); Args = @() }
    }
  }
  foreach ($candidate in $candidates) {
    $exe = $candidate.Exe
    $flags = $candidate.Args
    try {
      $resolved = @() | & $exe @flags -c $probe 2>$null
      if ($LASTEXITCODE -eq 0 -and $resolved -is [string] -and (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        return (Resolve-Path -LiteralPath $resolved).Path
      }
    } catch {
      continue
    }
  }
  throw "python was not found. Install Python 3.8+ or pass -Python <path to python.exe>."
}

if ($Keeper) { $TaskName = "JinKeeper" }

if ($Status) {
  $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if (-not $task) {
    Write-Host "${TaskName}: not registered"
    exit 1
  }
  $info = Get-ScheduledTaskInfo -TaskName $TaskName
  Write-Host ("${TaskName}: registered | state={0} | last={1} | next={2} | result={3}" -f `
    $task.State, $info.LastRunTime, $info.NextRunTime, $info.LastTaskResult)
  exit 0
}

if ($Unregister) {
  if (!$PSCmdlet.ShouldProcess($TaskName, "Unregister")) { return }
  $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if (-not $task) {
    Write-Host "${TaskName}: not registered (nothing to remove)"
    exit 0
  }
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Write-Host "${TaskName}: removed from Task Scheduler"
  exit 0
}

if (-not (Test-Path -LiteralPath $Server)) { throw "server.py not found: $Server" }

$pyExe  = Find-PythonExe -Given $Python
if ($Keeper) {
  $keeperScript = Join-Path $ScriptDir "keeper.py"
  $pythonw = Join-Path (Split-Path -Parent $pyExe) "pythonw.exe"
  if (!(Test-Path -LiteralPath $pythonw) -or !(Test-Path -LiteralPath $keeperScript)) {
    throw "Missing pythonw.exe or keeper.py"
  }
  $arguments = '-X utf8 -B "{0}" --root "{1}" --port {2}' -f $keeperScript, $Root, $Port
  if (!$PSCmdlet.ShouldProcess($TaskName, "Register every 10 minutes, current user Interactive Limited IgnoreNew: $pythonw $arguments")) { return }
  $action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $Root
  $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew
  $principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
  Write-Host "JinKeeper: registered"
  return
}

if (!$PSCmdlet.ShouldProcess($TaskName, "Register Jin server at logon")) { return }
$action = New-ScheduledTaskAction -Execute $pyExe -Argument ('"{0}" --port {1}' -f $Server, $Port) -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
  -StartWhenAvailable -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$old = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($old) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
  -Principal $principal -Description ("Jin 24h AI hub local server (127.0.0.1:{0})" -f $Port) | Out-Null

Write-Host ("${TaskName}: registered | python={0} | server={1} | port={2}" -f $pyExe, $Server, $Port)
Write-Host "Start now : Start-ScheduledTask -TaskName JinServer"
Write-Host "Check     : powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Status"
Write-Host "Remove    : powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Unregister"
