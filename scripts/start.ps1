# One command for the local monolith. Run from any directory with PowerShell.
param([int]$Port = 8077, [switch]$Rebuild)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        py -3.13 -m venv .venv
        if ($LASTEXITCODE) { throw 'Python 3.13 is required.' }
        $Rebuild = $true
    }
    if ($Rebuild) {
        if (!(Test-Path -LiteralPath '.venv\Scripts\pip.exe')) {
            .\.venv\Scripts\python.exe -m ensurepip
            if ($LASTEXITCODE) { throw 'pip bootstrap failed.' }
        }
        .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
        if ($LASTEXITCODE) { throw 'Dependency installation failed.' }
    }
    if ($Rebuild -or !(Test-Path -LiteralPath 'frontend\dist\index.html')) {
        npm.cmd --prefix frontend ci
        if ($LASTEXITCODE) { throw 'Frontend installation failed.' }
        npm.cmd --prefix frontend run build
        if ($LASTEXITCODE) { throw 'Frontend compilation failed.' }
    }
    if ((Test-Path -LiteralPath '.local\pg\PG_VERSION') -and (Test-Path -LiteralPath '.env') -and
        (Select-String -Path '.env' -Pattern '127\.0\.0\.1:55438/' -Quiet)) {
        & 'C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe' -D .local/pg status *> $null
        if ($LASTEXITCODE -ne 0) {
            & 'C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe' -D .local/pg -o '-p 55438 -h 127.0.0.1' -l .local/pg.log -w start
            if ($LASTEXITCODE) { throw 'The local PostgreSQL instance could not start.' }
        }
    }
    Set-Location -LiteralPath backend
    $env:PORT = "$Port"
    ..\.venv\Scripts\python.exe -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'Migration failed.' }
    ..\.venv\Scripts\python.exe -m app.seed
    if ($LASTEXITCODE) { throw 'Catalogue import failed.' }
    ..\.venv\Scripts\python.exe -m app
    if ($LASTEXITCODE) { throw 'Server startup failed. Check the port and database configuration.' }
} finally {
    Pop-Location
}
