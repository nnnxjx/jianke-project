param(
    [string]$InputPath = "$PSScriptRoot\input.example.json"
)

$ErrorActionPreference = "Stop"
$oldEnvironment = @{}
$localEnvPath = Join-Path $PSScriptRoot ".env.local"
if (Test-Path $localEnvPath) {
    foreach ($line in Get-Content $localEnvPath) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#") -or $trimmed -notmatch "^([^=]+)=(.*)$") {
            continue
        }
        $name = $Matches[1].Trim()
        $value = $Matches[2].Trim().Trim('"').Trim("'")
        if (-not (Test-Path "Env:$name")) {
            $oldEnvironment[$name] = $null
            Set-Item "Env:$name" $value
        }
    }
}

$oldUvEnv = $env:UV_PROJECT_ENVIRONMENT
$oldInputFile = $env:RPA_INPUT_FILE
$env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot ".venv"
$env:RPA_INPUT_FILE = (Resolve-Path $InputPath).Path
try {
    uv run --locked --project $PSScriptRoot python (Join-Path $PSScriptRoot "src\main.py")
    $exitCode = $LASTEXITCODE
} finally {
    if ($null -eq $oldUvEnv) {
        Remove-Item Env:UV_PROJECT_ENVIRONMENT -ErrorAction SilentlyContinue
    } else {
        $env:UV_PROJECT_ENVIRONMENT = $oldUvEnv
    }
    if ($null -eq $oldInputFile) {
        Remove-Item Env:RPA_INPUT_FILE -ErrorAction SilentlyContinue
    } else {
        $env:RPA_INPUT_FILE = $oldInputFile
    }
    foreach ($name in $oldEnvironment.Keys) {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
}
exit $exitCode
