param(
    [string]$InputFile = "$PSScriptRoot\input.local.json"
)

$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot ".env.local"
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]*)=(.*)$') {
            [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
        }
    }
}

uv run --locked --project $PSScriptRoot python "$PSScriptRoot\src\main.py" --input $InputFile
exit $LASTEXITCODE
