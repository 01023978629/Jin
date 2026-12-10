# Jin 전체 실행 (대시보드 + 매일 파이프라인)
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Open
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Register -At 07:30
#
# 하는 일
#   1) 대시보드(http://127.0.0.1:8787)를 창 없이 백그라운드로 띄웁니다.
#   2) -Register 를 주면 매일 지정 시각에 파이프라인을 도는 작업 스케줄러 항목을 만듭니다.
# 중지: powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1

[CmdletBinding()]
param(
    [int]$Port = 8787,
    [string]$Pipeline = 'pipelines\site-qa-check.json',
    [string]$At = '07:30',
    [string]$TaskName = 'woocheol-pipeline',
    [switch]$Register,
    [switch]$Open,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) {
    throw 'python 을 PATH 에서 찾지 못했습니다.'
}

$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$pidFile = Join-Path $root 'data\dashboard.pid'
$dashboard = Join-Path $root 'scripts\run_dashboard.py'
$dbPath = Join-Path $root 'data\loop_runs.db'

# 이미 떠 있으면 새로 띄우지 않습니다.
if (Test-Path $pidFile) {
    $old = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) {
        Write-Host "대시보드가 이미 실행 중입니다 (PID $old) → http://127.0.0.1:$Port"
        if ($Open) { Start-Process "http://127.0.0.1:$Port" }
        return
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

$stdout = Join-Path $logDir 'dashboard.out.log'
$stderr = Join-Path $logDir 'dashboard.err.log'
$proc = Start-Process -FilePath $python `
    -ArgumentList @("`"$dashboard`"", '--port', $Port, '--db', "`"$dbPath`"") `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdout `
    -RedirectStandardError $stderr `
    -PassThru
$proc.Id | Set-Content -Encoding ascii $pidFile
Start-Sleep -Milliseconds 900

if (Get-Process -Id $proc.Id -ErrorAction SilentlyContinue) {
    Write-Host "대시보드 시작: http://127.0.0.1:$Port (PID $($proc.Id))"
    Write-Host "  로그: $stdout"
} else {
    Write-Host "대시보드가 바로 종료됐습니다. 로그를 확인하세요: $stderr"
    if (Test-Path $stderr) { Get-Content $stderr -Tail 20 }
    exit 1
}
if ($Open) { Start-Process "http://127.0.0.1:$Port" }

if ($Register) {
    $pipelinePath = Join-Path $root $Pipeline
    if (-not (Test-Path $pipelinePath)) {
        throw "파이프라인 파일이 없습니다: $pipelinePath"
    }
    $runScript = Join-Path $root 'scripts\run_pipeline.py'
    $arguments = '"{0}" run "{1}" --db "{2}"' -f $runScript, $pipelinePath, $dbPath
    $action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit (New-TimeSpan -Hours 4)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Force `
        -Description "Jin pipeline ($Pipeline) daily $At" | Out-Null
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host ("예약 작업 등록: {0} · 매일 {1} · 다음 실행 {2}" -f $TaskName, $At, $info.NextRunTime)
    Write-Host "  해제: powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1 -Unregister"
}

Write-Host ""
Write-Host "다음 단계"
Write-Host "  python .\scripts\run_pipeline.py usage          # 오늘 사용량 / 70% 상한"
Write-Host "  python .\scripts\run_pipeline.py list           # 파이프라인 목록"
Write-Host "  powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1"
