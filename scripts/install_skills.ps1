# Claudex Loop 스킬 설치 (Windows PowerShell)
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\install_skills.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\install_skills.ps1 -Target codex -Force
#
# vendor\claudex-loop\skills\ 의 스킬을 사용자 홈의 스킬 폴더로 복사합니다.
#   Claude Code : %USERPROFILE%\.claude\skills
#   Codex       : %USERPROFILE%\.agents\skills

[CmdletBinding()]
param(
    [ValidateSet('claude', 'codex', 'both')]
    [string]$Target = 'both',

    [string]$Source,

    [switch]$Force
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
if (-not $Source) {
    $Source = Join-Path $root 'vendor\claudex-loop\skills'
}

if (-not (Test-Path $Source)) {
    throw "스킬 원본 폴더가 없습니다: $Source"
}

$destinations = @()
if ($Target -eq 'claude' -or $Target -eq 'both') {
    $destinations += [pscustomobject]@{
        Name = 'Claude Code'
        Path = Join-Path $env:USERPROFILE '.claude\skills'
    }
}
if ($Target -eq 'codex' -or $Target -eq 'both') {
    $destinations += [pscustomobject]@{
        Name = 'Codex'
        Path = Join-Path $env:USERPROFILE '.agents\skills'
    }
}

$skills = Get-ChildItem -Directory -Path $Source
if (-not $skills) {
    throw "복사할 스킬이 없습니다: $Source"
}

Write-Host "원본: $Source"
Write-Host ("스킬: " + (($skills | ForEach-Object { $_.Name }) -join ', '))
Write-Host ""

$copied = 0
foreach ($destination in $destinations) {
    New-Item -ItemType Directory -Force -Path $destination.Path | Out-Null
    Write-Host ("[{0}] {1}" -f $destination.Name, $destination.Path)

    foreach ($skill in $skills) {
        $exists = $false
        $targetPath = Join-Path $destination.Path $skill.Name
        if (Test-Path $targetPath) {
            $exists = $true
            if (-not $Force) {
                Write-Host ("  = {0} (이미 있음, 덮어쓰려면 -Force)" -f $skill.Name)
                continue
            }
            Remove-Item -Recurse -Force -Path $targetPath
        }
        Copy-Item -Recurse -Force -Path $skill.FullName -Destination $targetPath
        $copied++
        $mark = if ($exists) { '~' } else { '+' }
        Write-Host ("  {0} {1}" -f $mark, $skill.Name)
    }
    Write-Host ""
}

Write-Host "설치 확인"
foreach ($destination in $destinations) {
    $found = @()
    foreach ($skill in $skills) {
        $check = Join-Path (Join-Path $destination.Path $skill.Name) 'SKILL.md'
        if (Test-Path $check) { $found += $skill.Name }
    }
    Write-Host ("  {0}: {1}개 ({2})" -f $destination.Name, $found.Count, ($found -join ', '))
}

Write-Host ""
if ($copied -eq 0) {
    Write-Host "새로 복사한 스킬이 없습니다. 이미 설치되어 있습니다."
}
Write-Host "이제 새 Claude Code / Codex 세션을 열고 스킬이 보이는지 확인하세요."
Write-Host '  Codex: $claudex-loop   ·   Claude Code: /claudex-loop'
Write-Host ""
Write-Host "다음 단계: python scripts\run_loop.py doctor"
