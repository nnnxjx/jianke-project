param(
    [Parameter(Mandatory = $true)]
    [string]$ApkPath,
    [string]$ExpectedUrl = "http://rpa-platform-api.dev.jianke.com"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path "$PSScriptRoot\..\..").Path
$aapt2 = Join-Path $repoRoot ".build-tools\android-sdk\build-tools\35.0.0\aapt2.exe"
$resolvedApk = (Resolve-Path -LiteralPath $ApkPath).Path

$badging = (& $aapt2 dump badging $resolvedApk | Out-String)
$manifest = (& $aapt2 dump xmltree --file AndroidManifest.xml $resolvedApk | Out-String)
if ($LASTEXITCODE -ne 0) { throw "Unable to inspect APK: $resolvedApk" }

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($resolvedApk)
try {
    $dexText = [System.Text.StringBuilder]::new()
    foreach ($entry in $archive.Entries | Where-Object { $_.Name -match '^classes\d*\.dex$' }) {
        $stream = $entry.Open()
        $memory = [System.IO.MemoryStream]::new()
        try {
            $stream.CopyTo($memory)
            [void]$dexText.Append([System.Text.Encoding]::UTF8.GetString($memory.ToArray()))
        } finally {
            $memory.Dispose()
            $stream.Dispose()
        }
    }
} finally {
    $archive.Dispose()
}

if ($badging -notmatch "versionCode='4'.*versionName='0.3.0'") {
    Write-Error "FAIL: packaged APK is not URL-config version 0.3.0 (4)"
    exit 1
}
if ($dexText.ToString() -notlike "*$ExpectedUrl*" -or $dexText.ToString() -notlike "*server_url*") {
    Write-Error "FAIL: packaged APK does not contain the complete server URL configuration"
    exit 1
}
if ($manifest -notmatch "usesCleartextTraffic.*=true") {
    Write-Error "FAIL: packaged APK does not permit the configured HTTP URL"
    exit 1
}

Write-Output "PASS: APK 0.3.0 uses one server URL field with default $ExpectedUrl"
