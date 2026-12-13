[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$server = Join-Path $root 'server.py'
$owners = @(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($owners.Count -eq 0) {
    Write-Output 'Jin on port 8765 is already stopped.'
    exit 0
}
if ($owners.Count -ne 1) { throw 'Port 8765 has an unexpected listener configuration.' }

$health = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 3
if ($health.server -ne 'jin-local-backend' -or $health.port -ne 8765 -or !$health.ok) {
    throw 'Port 8765 did not identify itself as the Jin hub.'
}
if ($health.syncing -or $health.scheduler.running -or $health.worker.current -or $health.queue.active) {
    throw 'Jin is processing work. Wait for it to finish or cancel it through Jin.'
}
$listenerId = $owners[0].OwningProcess
$process = Get-CimInstance Win32_Process -Filter "ProcessId=$listenerId"
if (!$process -or $process.Name -notin @('python.exe', 'pythonw.exe') -or
    $process.CommandLine -notlike "*$server*") {
    throw 'The process listening on 8765 does not match this Jin checkout.'
}
$current = @(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
if ($current.Count -ne 1 -or $current[0].OwningProcess -ne $listenerId) {
    throw 'The listener changed during verification.'
}
if ($PSCmdlet.ShouldProcess("Jin on port 8765 (PID $listenerId)", 'Stop')) {
    Stop-Process -Id $listenerId
    Wait-Process -Id $listenerId -Timeout 5 -ErrorAction SilentlyContinue
    if (Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Port 8765 is still in use.'
    }
    Write-Output 'Stopped Jin on port 8765.'
}
