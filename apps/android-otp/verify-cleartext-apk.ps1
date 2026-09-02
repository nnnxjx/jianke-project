param(
    [string]$ApkPath = "$PSScriptRoot\app\build\outputs\apk\debug\app-debug.apk",
    [string]$Endpoint = "http://172.17.22.29"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path "$PSScriptRoot\..\..").Path
$aapt2 = Join-Path $repoRoot ".build-tools\android-sdk\build-tools\35.0.0\aapt2.exe"

if (-not (Test-Path -LiteralPath $ApkPath)) {
    throw "APK not found: $ApkPath"
}
if (-not (Test-Path -LiteralPath $aapt2)) {
    throw "aapt2 not found: $aapt2"
}
if ($Endpoint -notmatch "^http://") {
    throw "This check requires an HTTP endpoint: $Endpoint"
}

$manifest = (& $aapt2 dump xmltree --file AndroidManifest.xml $ApkPath | Out-String)
if ($LASTEXITCODE -ne 0) {
    throw "Unable to read the packaged AndroidManifest.xml"
}
if ($manifest -notmatch "targetSdkVersion.*=35") {
    throw "Expected targetSdkVersion 35 in packaged APK"
}
if ($manifest -notmatch "usesCleartextTraffic.*=true") {
    Write-Error "FAIL: packaged APK blocks HTTP because application usesCleartextTraffic=true is absent"
    exit 1
}

Write-Output "PASS: packaged APK permits HTTP traffic to $Endpoint (targetSdkVersion=35, usesCleartextTraffic=true)"
