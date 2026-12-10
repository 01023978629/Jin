# Windows 작업 스케줄러에 Claudex Loop 실행을 등록합니다.
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -At 07:30
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Mode inspect -Plan docs\PLAN.md -Agent codex
#   powershell -ExecutionPolicy Bypass -File .\scripts\register_task.ps1 -Unregister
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

    [switch]$Unregister
)

$ErrorActionPreference = 'Stop'

if (-not $Repo) {
    $Repo = Split-Path -Parent $PSScriptRoot
}
$Repo = (Resolve-Path $Repo).Path
$scriptPath = Join-Path $Repo 'scripts\run_loop.py'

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
