param([string]$RepositoryRoot = (Join-Path $PSScriptRoot "..\..\.."))

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = [System.IO.Path]::GetFullPath($RepositoryRoot)
$source = Join-Path $root 'apps\desktop-agent\assets\branding'
$failures = [System.Collections.Generic.List[string]]::new()
$targets = @{
    'apps\desktop-agent\src-tauri\icons\icon.ico' = 'computer-automation.ico'
    'apps\desktop-agent\src\ui\assets\rpa-agent-icon.png' = 'computer-automation.png'
    'apps\web\public\rpa-icon.svg' = 'computer-automation.svg'
    'apps\web\public\rpa-icon.ico' = 'computer-automation.ico'
}
foreach ($target in $targets.Keys) {
    $path = Join-Path $root $target
    if (-not (Test-Path -LiteralPath $path) -or
        (Get-FileHash -LiteralPath $path).Hash -ne (Get-FileHash -LiteralPath (Join-Path $source $targets[$target])).Hash) {
        $failures.Add("ASSET_MISMATCH:$target")
    }
}
$bitmap = [System.Drawing.Bitmap]::new((Join-Path $source 'computer-automation.png'))
try {
    foreach ($point in @(@(0,0), @(($bitmap.Width - 1),0), @(0,($bitmap.Height - 1)), @(($bitmap.Width - 1),($bitmap.Height - 1)))) {
        if ($bitmap.GetPixel($point[0], $point[1]).A -ne 0) { $failures.Add('PNG_CORNER_NOT_TRANSPARENT') }
    }
} finally { $bitmap.Dispose() }

$ico = [System.IO.File]::ReadAllBytes((Join-Path $source 'computer-automation.ico'))
$count = [BitConverter]::ToUInt16($ico, 4)
if ([BitConverter]::ToUInt16($ico, 2) -ne 1 -or $count -lt 4) { throw 'ICO_INVALID' }
for ($i = 0; $i -lt $count; $i++) {
    $entry = 6 + 16 * $i
    $size = [BitConverter]::ToUInt32($ico, $entry + 8)
    $offset = [BitConverter]::ToUInt32($ico, $entry + 12)
    $stream = [System.IO.MemoryStream]::new($ico, [int]$offset, [int]$size)
    try {
        $frame = [System.Drawing.Bitmap]::new($stream)
        try {
            foreach ($point in @(@(0,0), @(($frame.Width - 1),0), @(0,($frame.Height - 1)), @(($frame.Width - 1),($frame.Height - 1)))) {
                # The supplied 16px resample has alpha=1 (1/255 opacity) at its corners.
                if ($frame.GetPixel($point[0], $point[1]).A -gt 1) { $failures.Add("ICO_CORNER_NOT_TRANSPARENT:$($frame.Width)") }
            }
            Write-Output "ICO_FRAME=$($frame.Width)x$($frame.Height); CORNER_ALPHA=$($frame.GetPixel(0,0).A)"
        } finally { $frame.Dispose() }
    } finally { $stream.Dispose() }
}
$web = Get-Content -LiteralPath (Join-Path $root 'apps\web\src\ChannelPage.tsx') -Raw
$html = Get-Content -LiteralPath (Join-Path $root 'apps\web\index.html') -Raw
$desktop = Get-Content -LiteralPath (Join-Path $root 'apps\desktop-agent\src\ui\App.tsx') -Raw
$config = Get-Content -LiteralPath (Join-Path $root 'apps\desktop-agent\src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json
if ($config.bundle.windows.nsis.installerIcon -ne 'icons/icon.ico' -or $config.bundle.windows.nsis.uninstallerIcon -ne 'icons/icon.ico') { $failures.Add('INSTALLER_ICON_CONFIG_MISSING') }
if ($web -notmatch 'src="/rpa-icon.svg"') { $failures.Add('WEB_BRAND_ICON_MISSING') }
if ($html -notmatch 'href="/rpa-icon.ico"' -or $html -notmatch 'href="/rpa-icon.svg"') { $failures.Add('WEB_FAVICON_MISSING') }
if ($desktop -notmatch "import agentIcon from './assets/rpa-agent-icon.png'" -or $desktop -notmatch 'src=\{agentIcon\}') { $failures.Add('DESKTOP_BRAND_ICON_MISSING') }
if ($failures.Count) {
    $failures | ForEach-Object { Write-Output $_ }
    exit 1
}
Write-Output 'ICON_ASSETS_MATCH; TRANSPARENT_CORNERS=PASS; BRAND_REFERENCES=PASS'
