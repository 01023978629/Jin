# Jin 백그라운드 실행 중지
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1 -Unregister
#   powershell -ExecutionPolicy Bypass -File .\scripts\stop_all.ps1 -All
#
# -Unregister : 매일 파이프라인 작업 스케줄러 항목도 함께 삭제
# -All        : PID 파일이 없어도 run_dashboard.py 프로세스를 찾아 중지

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$TaskName = 'woocheol-pipeline',
    [switch]$Unregister,
    [switch]$All
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root 'data\dashboard.pid'
$stopped = 0

if (Test-Path $pidFile) {
    $saved = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($saved -and (Get-Process -Id $saved -ErrorAction SilentlyContinue)) {
        if ($PSCmdlet.ShouldProcess("PID $saved", '대시보드 중지')) {
            Stop-Process -Id $saved -Force
            Write-Host "대시보드를 중지했습니다 (PID $saved)"
            $stopped++
        }
    } else {
        Write-Host "PID 파일이 가리키는 프로세스가 없습니다 (PID $saved)"
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

if ($All) {
    $others = Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -and $_.CommandLine -like '*run_dashboard.py*' }
    foreach ($process in $others) {
        if ($PSCmdlet.ShouldProcess("PID $($process.ProcessId)", '대시보드 중지')) {
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "대시보드를 중지했습니다 (PID $($process.ProcessId))"
            $stopped++
        }
    }
}

if ($stopped -eq 0) {
    Write-Host "실행 중인 대시보드를 찾지 못했습니다."
}

if ($Unregister) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Write-Host "등록된 작업이 없습니다: $TaskName"
    } elseif ($PSCmdlet.ShouldProcess($TaskName, '예약 작업 삭제')) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "예약 작업을 삭제했습니다: $TaskName"
    }
}
