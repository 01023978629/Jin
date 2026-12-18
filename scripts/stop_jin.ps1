[CmdletBinding(SupportsShouldProcess)]
param([ValidateRange(1,65535)][int]$Port = 8765)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$server = Join-Path $root 'server.py'
. (Join-Path $PSScriptRoot 'keeper_hold.ps1')
$keeperLock = $null
try {
    if (!$WhatIfPreference) { $keeperLock = Enter-JinKeeperLock }
    $owners = @(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($owners.Count -eq 0) {
        if ($WhatIfPreference) {
            [ordered]@{ok=$true; port=$Port; oldPid=$null; message='WhatIf: would hold Jin.'} | ConvertTo-Json -Compress
            return
        }
        if ($PSCmdlet.ShouldProcess("Jin on port $Port", 'Hold')) {
            $holdStream = New-JinHold 'stop'
            $holdStream.Dispose()
        }
        Write-Output "Jin on port $Port is already stopped."
        exit 0
    }
    if ($owners.Count -ne 1) { throw "Port $Port has an unexpected listener configuration." }

    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 3
    if ($health.server -ne 'jin-local-backend' -or $health.port -ne $Port -or !$health.ok) {
        throw "Port $Port did not identify itself as the Jin hub."
    }
    if ($health.syncing -or $health.scheduler.running -or $health.worker.current -or $health.queue.active) {
        throw 'Jin is processing work. Wait for it to finish or cancel it through Jin.'
    }
    $listenerId = $owners[0].OwningProcess
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$listenerId"
    if (!$process -or $process.Name -notin @('python.exe', 'pythonw.exe') -or
        $process.CommandLine -notlike "*$server*") {
        throw "The process listening on $Port does not match this Jin checkout."
    }
    $current = @(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($current.Count -ne 1 -or $current[0].OwningProcess -ne $listenerId) {
        throw 'The listener changed during verification.'
    }
    if ($WhatIfPreference) {
        [ordered]@{ok=$true; port=$Port; oldPid=$listenerId; message='WhatIf: would stop Jin.'} | ConvertTo-Json -Compress
        return
    }
    if ($PSCmdlet.ShouldProcess("Jin on port $Port (PID $listenerId)", 'Stop')) {
        $holdStream = New-JinHold 'stop'
        try {
            Stop-Process -Id $listenerId
            Wait-Process -Id $listenerId -Timeout 5 -ErrorAction SilentlyContinue
            if (Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
                throw "Port $Port is still in use."
            }
        } finally { $holdStream.Dispose() }
        Write-Output "Stopped Jin on port $Port."
    }
} finally {
    if ($keeperLock) { $keeperLock.Dispose() }
}
