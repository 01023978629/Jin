# Jin 전체 실행 (대시보드 + 매일 파이프라인 + 24시간 릴레이)
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Open
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Register -At 07:30
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -Relay
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_all.ps1 -RegisterRelay -At 08:00
#
# 하는 일
#   1) 대시보드(http://127.0.0.1:8787)를 창 없이 백그라운드로 띄웁니다.
#   2) -Register 를 주면 매일 지정 시각에 파이프라인을 도는 작업 스케줄러 항목을 만듭니다.
#   3) -Relay 를 주면 24시간 3AI 릴레이(scripts\run_24h.py)를 백그라운드로 띄웁니다.
#   4) -RegisterRelay 를 주면 릴레이를 작업 스케줄러에 등록합니다(PC 켤 때 + 죽으면 다시).
# 중지: powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1

[CmdletBinding()]
param(
    [int]$Port = 8787,
    [string]$Pipeline = 'pipelines\site-qa-check.json',
    [string]$At = '07:30',
    [string]$TaskName = 'woocheol-pipeline',
    [string]$RelayTaskName = 'woocheol-relay-24h',
    [int]$RelayInterval = 30,
    [switch]$Register,
    [switch]$Relay,
    [switch]$RegisterRelay,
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

if ($Relay) {
    $relayScript = Join-Path $root 'scripts\run_24h.py'
    $relayPidFile = Join-Path $root 'data\relay.pid'
    if (-not (Test-Path $relayScript)) {
        throw "run_24h.py 를 찾을 수 없습니다: $relayScript"
    }
    $running = $null
    if (Test-Path $relayPidFile) {
        $running = (Get-Content $relayPidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    }
    if ($running -and (Get-Process -Id $running -ErrorAction SilentlyContinue)) {
        Write-Host "24시간 릴레이가 이미 실행 중입니다 (PID $running)"
    } else {
        $relayOut = Join-Path $logDir 'relay.out.log'
        $relayErr = Join-Path $logDir 'relay.err.log'
        $relayProc = Start-Process -FilePath $python `
            -ArgumentList @("`"$relayScript`"", 'run', '--cycles', '0', '--interval', $RelayInterval, '--db', "`"$dbPath`"", '--clear-stop') `
            -WorkingDirectory $root `
            -WindowStyle Hidden `
            -RedirectStandardOutput $relayOut `
            -RedirectStandardError $relayErr `
            -PassThru
        $relayProc.Id | Set-Content -Encoding ascii $relayPidFile
        Write-Host "24시간 릴레이 시작 (PID $($relayProc.Id)) · 로그: $relayOut"
    }
}

if ($RegisterRelay) {
    $relayScript = Join-Path $root 'scripts\run_24h.py'
    $arguments = '"{0}" run --cycles 0 --interval {1} --db "{2}"' -f $relayScript, $RelayInterval, $dbPath
    $action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
    $triggers = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -Daily -At $At)
    )
    $relaySettings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 5) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName $RelayTaskName -Action $action -Trigger $triggers `
        -Settings $relaySettings -Force `
        -Description 'Jin 24h 3AI relay (claude -> codex1 -> codex2)' | Out-Null
    $relayInfo = Get-ScheduledTaskInfo -TaskName $RelayTaskName
    Write-Host ("24시간 릴레이 등록: {0} · PC 켤 때 + 매일 {1} · 다음 실행 {2}" -f $RelayTaskName, $At, $relayInfo.NextRunTime)
}

Write-Host ""
Write-Host "다음 단계"
Write-Host "  python .\scripts\run_24h.py status               # 릴레이·큐 상태"
Write-Host "  python .\scripts\run_24h.py run --dry-run        # 다음에 할 일 미리보기"
Write-Host "  python .\scripts\run_pipeline.py usage          # 오늘 사용량 / 70% 상한"
Write-Host "  python .\scripts\run_pipeline.py list           # 파이프라인 목록"
Write-Host "  powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1"
