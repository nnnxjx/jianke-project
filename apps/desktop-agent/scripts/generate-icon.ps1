param(
    [string]$Output = (Join-Path $PSScriptRoot "..\src-tauri\icons\icon.ico"),
    [string]$PngOutput = (Join-Path $PSScriptRoot "..\src\ui\assets\rpa-agent-icon.png")
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

function Fill-RoundedRectangle($graphics, $brush, [int]$x, [int]$y, [int]$width, [int]$height, [int]$radius) {
    $path = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $diameter = $radius * 2
    $path.AddArc($x, $y, $diameter, $diameter, 180, 90)
    $path.AddArc(($x + $width - $diameter), $y, $diameter, $diameter, 270, 90)
    $path.AddArc(($x + $width - $diameter), ($y + $height - $diameter), $diameter, $diameter, 0, 90)
    $path.AddArc($x, ($y + $height - $diameter), $diameter, $diameter, 90, 90)
    $path.CloseFigure()
    $graphics.FillPath($brush, $path)
    $path.Dispose()
}
function New-DibIconFrame([System.Drawing.Bitmap]$source, [int]$size) {
    $scaled = [System.Drawing.Bitmap]::new($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $draw = [System.Drawing.Graphics]::FromImage($scaled)
    $draw.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $draw.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $draw.DrawImage($source, 0, 0, $size, $size)

    $xorStream = [System.IO.MemoryStream]::new()
    $xorWriter = [System.IO.BinaryWriter]::new($xorStream)
    for ($y = $size - 1; $y -ge 0; $y--) {
        for ($x = 0; $x -lt $size; $x++) {
            $pixel = $scaled.GetPixel($x, $y)
            $xorWriter.Write([Byte]$pixel.B)
            $xorWriter.Write([Byte]$pixel.G)
            $xorWriter.Write([Byte]$pixel.R)
            $xorWriter.Write([Byte]$pixel.A)
        }
    }
    $xorBytes = $xorStream.ToArray()
    $maskStride = [int]([Math]::Ceiling($size / 32.0) * 4)
    $maskBytes = [Byte[]]::new($maskStride * $size)

    $frameStream = [System.IO.MemoryStream]::new()
    $writer = [System.IO.BinaryWriter]::new($frameStream)
    $writer.Write([UInt32]40)
    $writer.Write([Int32]$size)
    $writer.Write([Int32]($size * 2))
    $writer.Write([UInt16]1)
    $writer.Write([UInt16]32)
    $writer.Write([UInt32]0)
    $writer.Write([UInt32]$xorBytes.Length)
    $writer.Write([Int32]0)
    $writer.Write([Int32]0)
    $writer.Write([UInt32]0)
    $writer.Write([UInt32]0)
    $writer.Write($xorBytes)
    $writer.Write($maskBytes)
    $frame = $frameStream.ToArray()
    $writer.Dispose()
    $frameStream.Dispose()
    $xorWriter.Dispose()
    $xorStream.Dispose()
    $draw.Dispose()
    $scaled.Dispose()
    return ,$frame
}

$bitmap = [System.Drawing.Bitmap]::new(256, 256, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.Clear([System.Drawing.Color]::FromArgb(23, 48, 57))

$white = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(248, 252, 251))
$teal = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(8, 126, 120))
$paleTeal = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(190, 226, 218))
$orange = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(241, 163, 69))
$line = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(8, 126, 120), 11)
$line.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
$line.EndCap = [System.Drawing.Drawing2D.LineCap]::Round

try {
    Fill-RoundedRectangle $graphics $white 38 38 180 180 28
    Fill-RoundedRectangle $graphics $teal 38 38 180 48 28
    $graphics.FillRectangle($teal, 38, 62, 180, 24)
    $graphics.FillEllipse($white, 57, 56, 11, 11)
    $graphics.FillEllipse($paleTeal, 76, 56, 11, 11)
    $graphics.FillEllipse($paleTeal, 95, 56, 11, 11)

    $graphics.DrawLine($line, 75, 130, 109, 130)
    $graphics.DrawLine($line, 109, 130, 109, 166)
    $graphics.DrawLine($line, 109, 166, 153, 166)
    $graphics.FillEllipse($teal, 60, 115, 30, 30)
    $graphics.FillEllipse($teal, 94, 115, 30, 30)
    $graphics.FillEllipse($orange, 138, 151, 30, 30)
    $graphics.FillEllipse($white, 70, 125, 10, 10)
    $graphics.FillEllipse($white, 104, 125, 10, 10)
    $graphics.FillEllipse($white, 148, 161, 10, 10)

    $pngPath = [System.IO.Path]::ChangeExtension([System.IO.Path]::GetTempFileName(), ".png")
    $bitmap.Save($pngPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $png = [System.IO.File]::ReadAllBytes($pngPath)
    $pngDirectory = [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($PngOutput))
    [System.IO.Directory]::CreateDirectory($pngDirectory) | Out-Null
    [System.IO.File]::WriteAllBytes($PngOutput, $png)
    $directory = [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($Output))
    [System.IO.Directory]::CreateDirectory($directory) | Out-Null
    $sizes = @(16, 32, 48, 256)
    $frames = foreach ($size in $sizes) { New-DibIconFrame $bitmap $size }
    $stream = [System.IO.File]::Create($Output)
    $writer = [System.IO.BinaryWriter]::new($stream)
    $writer.Write([UInt16]0)
    $writer.Write([UInt16]1)
    $writer.Write([UInt16]$sizes.Count)
    $offset = 6 + (16 * $sizes.Count)
    for ($index = 0; $index -lt $sizes.Count; $index++) {
        $size = $sizes[$index]
        $writer.Write([Byte]$(if ($size -eq 256) { 0 } else { $size }))
        $writer.Write([Byte]$(if ($size -eq 256) { 0 } else { $size }))
        $writer.Write([Byte]0)
        $writer.Write([Byte]0)
        $writer.Write([UInt16]1)
        $writer.Write([UInt16]32)
        $writer.Write([UInt32]$frames[$index].Length)
        $writer.Write([UInt32]$offset)
        $offset += $frames[$index].Length
    }
    foreach ($frame in $frames) { $writer.Write($frame) }
    $writer.Dispose()
    $stream.Dispose()
    Remove-Item -LiteralPath $pngPath -Force
    Get-Item -LiteralPath $Output | Select-Object FullName, Length
}
finally {
    $line.Dispose()
    $orange.Dispose()
    $paleTeal.Dispose()
    $teal.Dispose()
    $white.Dispose()
    $graphics.Dispose()
    $bitmap.Dispose()
}
