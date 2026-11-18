param(
    [string]$InputPath = "$PSScriptRoot\input.example.json",
    [string]$OutputPath = "$PSScriptRoot\result.json",
    [switch]$LoginOnly
)

$ErrorActionPreference = "Stop"
$entrypoint = Join-Path $PSScriptRoot "src\main.py"
$arguments = @("--input", $InputPath, "--output", $OutputPath)
if ($LoginOnly) {
    $arguments += "--login-only"
}
$oldUvEnv = $env:UV_PROJECT_ENVIRONMENT
$env:UV_PROJECT_ENVIRONMENT = (Join-Path $PSScriptRoot ".venv")
try {
    uv run --locked --project $PSScriptRoot python $entrypoint @arguments
    $exitCode = $LASTEXITCODE
} finally {
    if ($null -eq $oldUvEnv) { Remove-Item Env:UV_PROJECT_ENVIRONMENT -ErrorAction SilentlyContinue }
    else { $env:UV_PROJECT_ENVIRONMENT = $oldUvEnv }
}
exit $exitCode
