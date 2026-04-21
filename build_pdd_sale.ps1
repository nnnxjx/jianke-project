$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPath = Join-Path $Root '.venv-pdd-sale-build'
$RequirementsPath = Join-Path $Root 'requirements-pdd-sale-build.txt'
$SpecPath = Join-Path $Root 'pdd_sale.spec'
$DistPath = Join-Path $Root 'dist'
$WorkPath = Join-Path $Root 'build'

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required to build pdd_sale. Install uv and re-run build_pdd_sale.ps1."
}

if (-not (Test-Path $RequirementsPath -PathType Leaf)) {
    throw "Build requirements file not found: $RequirementsPath"
}

if (-not (Test-Path $SpecPath -PathType Leaf)) {
    throw "PyInstaller spec file not found: $SpecPath"
}

if (-not (Test-Path $VenvPath -PathType Container)) {
    uv venv $VenvPath
}

$PythonPath = Join-Path $VenvPath 'Scripts\python.exe'

if (-not (Test-Path $PythonPath)) {
    throw "Expected virtualenv interpreter not found: $PythonPath"
}

uv pip install --python $PythonPath --upgrade -r $RequirementsPath

Push-Location $Root
try {
    & $PythonPath -m PyInstaller --clean --distpath $DistPath --workpath $WorkPath $SpecPath
}
finally {
    Pop-Location
}
