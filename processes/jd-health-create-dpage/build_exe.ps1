$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$env:UV_PROJECT_ENVIRONMENT = Join-Path $root ".venv-build"

Push-Location $root
try {
    uv sync --locked --no-dev --extra build
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed: $LASTEXITCODE" }

    uv run --locked --no-dev --extra build pyinstaller --noconfirm --clean `
        --distpath (Join-Path $root "dist") --workpath (Join-Path $root ".pyinstaller-work") `
        (Join-Path $root "jd-health-create-dpage.spec")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }

    Write-Host "EXE: $(Join-Path $root 'dist\jd-health-create-dpage-0.1.0.exe')"
} finally {
    Pop-Location
}
