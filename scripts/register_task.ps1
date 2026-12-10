# Windows 작업 스케줄러에 Claudex Loop 실행을 등록합니다.
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -At 07:30
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Mode inspect -Plan docs\PLAN.md -Agent codex
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Relay -At 08:00
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Relay -Stop
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Unregister
#
# -Relay 는 24시간 3AI 릴레이(scripts\run_24h.py)를 등록합니다.
#   · PC 를 켜면(AtStartup) 바로 시작하고, 매일 -At 시각에 한 번 더 맞춥니다.
#   · 멈추거나 죽으면 5분 뒤 다시 뜹니다(-RestartMinutes, -RestartCount).
#   · 실행 시간 제한 없음(24시간 도는 일이라서).
#
# 등록 전에 `python scripts\run_loop.py doctor` 로 CLI 로그인을 확인하세요.

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$TaskName = 'woocheol-loop-review',

    [ValidateSet('review', 'build', 'inspect')]
    [string]$Mode = 'review',

    [string]$Plan = 'PLAN.md',

    [Alias('Host')]
    [ValidateSet('claude', 'codex')]
    [string]$Agent = 'claude',

    [string]$At = '07:30',

    [string]$Repo,

    [string]$Python,

    [switch]$Relay,

    [int]$RelayInterval = 30,

    [int]$RestartMinutes = 5,

    [switch]$Stop,

    [switch]$Unregister
)

$ErrorActionPreference = 'Stop'

if (-not $Repo) {
    $Repo = Split-Path -Parent $PSScriptRoot
}
$Repo = (Resolve-Path $Repo).Path
$scriptPath = Join-Path $Repo 'scripts\run_loop.py'
$stopFile = Join-Path $Repo 'data\relay.stop'

if ($Stop) {
    # 24시간 릴레이는 다음 사이클에서 스스로 멈춥니다 (강제 종료하지 않음).
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $stopFile) | Out-Null
    Set-Content -Path $stopFile -Value (Get-Date -Format o) -Encoding utf8
    Write-Host "릴레이 멈춤 표시: $stopFile (다음 사이클에서 끝납니다)"
    return
}

if ($Relay) {
    $relayScript = Join-Path $Repo 'scripts\run_24h.py'
    if (-not (Test-Path $relayScript)) {
        throw "run_24h.py 를 찾을 수 없습니다: $relayScript"
    }
    if (-not $Python) {
        $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
        if (-not $pythonCommand) {
            throw 'python 을 PATH 에서 찾지 못했습니다. -Python 으로 python.exe 전체 경로를 지정하세요.'
        }
        $Python = $pythonCommand.Source
    }
    $dbPath = Join-Path $Repo 'data\loop_runs.db'
    $arguments = '"{0}" run --cycles 0 --interval {1} --db "{2}"' -f $relayScript, $RelayInterval, $dbPath
    $action = New-ScheduledTaskAction -Execute $Python -Argument $arguments -WorkingDirectory $Repo
    $triggers = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -Daily -At $At)
    )
    $settings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes $RestartMinutes) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    $name = if ($TaskName -eq 'woocheol-loop-review') { 'woocheol-relay-24h' } else { $TaskName }
    Write-Host "작업 이름 : $name"
    Write-Host "실행      : `"$Python`" $arguments"
    Write-Host "시작      : PC 켤 때 + 매일 $At · 죽으면 $RestartMinutes 분 뒤 다시"
    if ($PSCmdlet.ShouldProcess($name, '24시간 릴레이 등록')) {
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers `
            -Settings $settings -Force `
            -Description 'Jin 24h 3AI relay (claude -> codex1 -> codex2)' | Out-Null
        $info = Get-ScheduledTaskInfo -TaskName $name
        Write-Host ""
        Write-Host ("등록 완료 · 다음 실행: {0}" -f $info.NextRunTime)
        Write-Host "멈춤: powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Relay -Stop"
        Write-Host "해제: powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -TaskName $name -Unregister"
    }
    return
}

if ($Unregister) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $existing) {
        Write-Host "등록된 작업이 없습니다: $TaskName"
        return
    }
    if ($PSCmdlet.ShouldProcess($TaskName, '예약 작업 삭제')) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "삭제했습니다: $TaskName"
    }
    return
}

if (-not (Test-Path $scriptPath)) {
    throw "run_loop.py 를 찾을 수 없습니다: $scriptPath"
}
if (-not $Python) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw 'python 을 PATH 에서 찾지 못했습니다. -Python 으로 python.exe 전체 경로를 지정하세요.'
    }
    $Python = $pythonCommand.Source
}
if (-not (Test-Path $Python)) {
    throw "python 실행 파일이 없습니다: $Python"
}

$arguments = '"{0}" {1} --host {2} --plan "{3}"' -f $scriptPath, $Mode, $Agent, $Plan
$action = New-ScheduledTaskAction -Execute $Python -Argument $arguments -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$description = "woocheol Claudex Loop ($Mode, host=$Agent, plan=$Plan)"

Write-Host "작업 이름 : $TaskName"
Write-Host "실행      : `"$Python`" $arguments"
Write-Host "작업 폴더 : $Repo"
Write-Host "시작 시각 : 매일 $At"

if ($PSCmdlet.ShouldProcess($TaskName, '예약 작업 등록')) {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Description $description -Force | Out-Null
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host ""
    Write-Host ("등록 완료 · 다음 실행: {0}" -f $info.NextRunTime)
    Write-Host "해제: powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Unregister"
}
