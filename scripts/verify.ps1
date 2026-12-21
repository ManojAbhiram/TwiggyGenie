$ErrorActionPreference = "Stop"
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    npm.cmd --prefix frontend test
    if ($LASTEXITCODE) { throw 'React tests failed.' }
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE) { throw 'React build failed.' }
    Set-Location -LiteralPath backend
    ..\.venv\Scripts\python.exe -m pytest -q
    if ($LASTEXITCODE) { throw 'Tests failed.' }
    ..\.venv\Scripts\python.exe -m app.evals.run --dry-run --arm both
    if ($LASTEXITCODE) { throw 'Evaluation preflight failed.' }
} finally {
    Pop-Location
}
