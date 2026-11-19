param(
    [string]$Version = "v1.1.26"
)
$ErrorActionPreference = "Stop"
$architecture = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
$target = switch ($architecture) {
    "X64" { "x86_64-pc-windows-msvc" }
    "Arm64" { "aarch64-pc-windows-msvc" }
    default { throw "不支持的系统架构: $architecture" }
}
if ($Version -notmatch '^v\d+\.\d+\.\d+$') { throw "Version 须为 vX.Y.Z" }
$destination = Join-Path $PSScriptRoot ".runtime\moli"
$archive = Join-Path $PSScriptRoot ".runtime\moli-$Version.zip"
New-Item -ItemType Directory -Force -Path $destination | Out-Null
$url = "https://github.com/lexmount/moli/releases/download/$Version/moli-$target.zip"
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force
$binaries = @(Get-ChildItem -LiteralPath $destination -Filter moli.exe -Recurse)
if ($binaries.Count -ne 1) { throw "安装目录应只有一个 moli.exe" }
& $binaries[0].FullName --version
if ($LASTEXITCODE -ne 0) { throw "Moli 版本检查失败" }
Write-Host "设置运行环境: `$env:MOLI_BINARY='$($binaries[0].FullName)'"
