param(
    [string]$SourceDirectory = (Join-Path $PSScriptRoot "..\assets\branding"),
    [string]$Output = (Join-Path $PSScriptRoot "..\src-tauri\icons\icon.ico"),
    [string]$PngOutput = (Join-Path $PSScriptRoot "..\src\ui\assets\rpa-agent-icon.png"),
    [string]$WebPublicDirectory = (Join-Path $PSScriptRoot "..\..\web\public")
)

$ErrorActionPreference = 'Stop'
$copies = @(
    @{ Source = 'computer-automation.ico'; Target = $Output },
    @{ Source = 'computer-automation.png'; Target = $PngOutput },
    @{ Source = 'computer-automation.svg'; Target = (Join-Path $WebPublicDirectory 'rpa-icon.svg') },
    @{ Source = 'computer-automation.ico'; Target = (Join-Path $WebPublicDirectory 'rpa-icon.ico') }
)
# Check every input before updating any destination. Preserve the supplied alpha channels.
foreach ($copy in $copies) {
    $path = Join-Path $SourceDirectory $copy.Source
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "ICON_SOURCE_NOT_FOUND:$path" }
}
foreach ($copy in $copies) {
    $target = [System.IO.Path]::GetFullPath($copy.Target)
    [System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($target)) | Out-Null
    [System.IO.File]::Copy((Join-Path $SourceDirectory $copy.Source), $target, $true)
    Write-Output "ICON_SYNCED:$target"
}
