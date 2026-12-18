# NetTCPIP creates aliases on import. Keep its WhatIf chatter out of stdout
# and restore the caller's preference before any process or file operations.
if ($WhatIfPreference) {
    try {
        $WhatIfPreference = $false
        Import-Module NetTCPIP, CimCmdlets -WarningAction SilentlyContinue
    } finally {
        $WhatIfPreference = $true
    }
}

function Enter-JinKeeperLock {
    $path = Join-Path $root 'data\keeper.lock'
    $stream = [IO.File]::Open($path, 'OpenOrCreate', 'ReadWrite', 'ReadWrite')
    $timer = [Diagnostics.Stopwatch]::StartNew()
    try {
        while ($true) {
            try {
                $stream.Lock(0, 1)
                return $stream
            } catch [IO.IOException] {
                if ($timer.Elapsed.TotalSeconds -ge 90) { throw }
                Start-Sleep -Milliseconds 100
            }
        }
    } catch {
        $stream.Dispose()
        throw
    }
}

$holdPath = Join-Path $root 'data\keeper-hold.local.json'
function Complete-JinRestart([string]$Token) {
    if ([IO.File]::Exists($holdPath)) {
        $hold = [IO.File]::ReadAllText($holdPath) | ConvertFrom-Json
        if ($hold.reason -eq 'restart' -and $hold.token -eq $Token) {
            [IO.File]::Delete($holdPath)
        }
    }
}

function New-JinHold([string]$Reason, [string]$Token = "") {
    $json = @{reason=$Reason; token=$Token; at=[DateTimeOffset]::UtcNow.ToString('o')} | ConvertTo-Json -Compress
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    $stream = [IO.File]::Open($holdPath, 'Create', 'Write', 'None')
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
        return $stream
    } catch {
        $stream.Dispose()
        throw
    }
}
