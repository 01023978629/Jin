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

# Hold the file open through shutdown so a concurrent healthy probe cannot delete it.
$holdPath = Join-Path $root 'data\keeper-hold.local.json'
function New-JinHold([string]$Reason) {
    $json = @{reason=$Reason; at=[DateTimeOffset]::UtcNow.ToString('o')} | ConvertTo-Json -Compress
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
