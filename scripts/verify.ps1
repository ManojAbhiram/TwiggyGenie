# Run checks against disposable state. Uses the same entry point as CI.
param([switch]$Full, [switch]$Inspector, [string]$PostgresBin)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $options = @()
    if ($Full -or $Inspector -or $PostgresBin) { $options += '--full' }
    if ($Inspector) { $options += '--inspector' }
    if ($PostgresBin) { $options += @('--postgres-bin', $PostgresBin) }
    .\.venv\Scripts\python.exe scripts/verify.py @options
    if ($LASTEXITCODE) { throw 'Verification failed. See the failing command above.' }
} finally {
    Pop-Location
}
