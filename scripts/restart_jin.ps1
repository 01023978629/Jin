[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidateRange(1,65535)][int]$Port = 8765,
    [ValidateRange(0,1440)][int]$WaitMinutes = 10,
    # Only the installer needs launch details in memory for a failed startup.
    [switch]$CaptureLaunch
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$server = Join-Path $root 'server.py'
$timer = [Diagnostics.Stopwatch]::StartNew()
$result = [ordered]@{ok=$false; oldPid=$null; newPid=$null; startedAt=$null; waitedSec=0; message=''}

function Get-JinListener {
    $owners = @(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($owners.Count -ne 1) { throw "Expected exactly one listener on port $Port." }
    return $owners[0].OwningProcess
}

function Get-JinHealth {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 3
    if ($h.server -ne 'jin-local-backend' -or $h.port -ne $Port -or !$h.ok -or !$h.startedAt) {
        throw 'Unexpected Jin health response.'
    }
    return $h
}

$keeperLock = $null
try {
    . (Join-Path $PSScriptRoot 'keeper_hold.ps1')
    $result.oldPid = Get-JinListener
    while ($true) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($result.oldPid)"
        if (!$proc -or $proc.Name -notin @('python.exe','pythonw.exe') -or !$proc.ExecutablePath -or
            $proc.CommandLine -notmatch '^\s*(?:"[^"]+"|\S+)\s+(.+)$') {
            throw 'Cannot identify the Python process.'
        }
        $arguments = $Matches[1]
        $pathPattern = [regex]::Escape($server)
        if ($arguments -notmatch "^(?:(?:-[XW]\s+\S+|-[a-zA-Z]+|--?)\s+)*(?:`"$pathPattern`"|$pathPattern)(?:\s|$)") {
            throw 'Listener does not match this checkout.'
        }
        $health = Get-JinHealth
        $before = [DateTimeOffset]::Parse($health.startedAt)
        if ((Get-JinListener) -ne $result.oldPid) { throw 'Listener changed.' }
        if (!($health.syncing -or $health.scheduler.running -or $health.worker.current -or $health.queue.active)) { break }
        $remaining = 60 * $WaitMinutes - $timer.Elapsed.TotalSeconds
        if ($remaining -le 0) { throw 'Jin is busy.' }
        Start-Sleep -Milliseconds ([int](1000 * [Math]::Min(30.0, $remaining)))
    }
    if ($WhatIfPreference) {
        $result.message = 'WhatIf: would restart Jin.'
        $result.startedAt = $health.startedAt
    } elseif ($PSCmdlet.ShouldProcess("Jin on port $Port", 'Restart')) {
        $keeperLock = Enter-JinKeeperLock
        if ((Get-JinListener) -ne $result.oldPid) { throw 'Listener changed.' }
        $health = Get-JinHealth
        if ([DateTimeOffset]::Parse($health.startedAt) -ne $before -or $health.syncing -or
            $health.scheduler.running -or $health.worker.current -or $health.queue.active) {
            throw 'Jin changed or is busy.'
        }
        $token = [guid]::NewGuid().ToString()
        $holdStream = New-JinHold 'restart' $token
        try {
            Stop-Process -Id $result.oldPid
            Wait-Process -Id $result.oldPid -Timeout 5 -ErrorAction SilentlyContinue
            if (Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
                throw 'Port still in use.'
            }
        } finally { $holdStream.Dispose() }
        if ($CaptureLaunch) {
            $result.launch = @{exe=$proc.ExecutablePath; command=$proc.CommandLine}
        }
        $start = [Diagnostics.ProcessStartInfo]::new($proc.ExecutablePath, $arguments)
        $start.WorkingDirectory = $root
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $start.RedirectStandardInput = $true
        $child = [Diagnostics.Process]::Start($start)
        $child.StandardInput.Close()
        $result.newPid = $child.Id
        $startup = [Diagnostics.Stopwatch]::StartNew()
        while ($startup.Elapsed.TotalSeconds -lt 60) {
            if ($child.HasExited) { throw 'New Jin process exited.' }
            try { $after = Get-JinHealth } catch { Start-Sleep -Milliseconds 500; continue }
            if ((Get-JinListener) -ne $child.Id) { throw 'Unexpected new listener.' }
            if ([DateTimeOffset]::Parse($after.startedAt) -gt $before) {
                $result.startedAt = $after.startedAt
                break
            }
            Start-Sleep -Milliseconds 500
        }
        if (!$result.startedAt) { throw 'Startup timed out.' }
        Complete-JinRestart $token
        $result.Remove('launch')
        $result.message = 'Restarted Jin.'
    } else { throw 'Cancelled.' }
    $result.ok = $true
} catch {
    $result.message = $_.Exception.Message
    if ($child -and !$child.HasExited) { $result.Remove('launch') }
} finally {
    if ($keeperLock) { $keeperLock.Dispose() }
}
$result.waitedSec = [int]$timer.Elapsed.TotalSeconds
$result | ConvertTo-Json -Compress
if (!$result.ok) { exit 1 }
