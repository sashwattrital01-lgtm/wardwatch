param([ValidateRange(1,65535)][int]$Port=8000)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    uv sync --locked --python 3.11
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the locked Python environment.' }
    npm --prefix web ci
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the locked client.' }
    npm --prefix web run build
    if ($LASTEXITCODE -ne 0) { throw 'Client build failed.' }
    uv run --locked uvicorn serve:app --host 127.0.0.1 --port $Port
} finally {
    Pop-Location
}
