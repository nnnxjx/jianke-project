param(
    [Parameter(Mandatory = $true)]
    [string]$ExePath,
    [string]$IconPath
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($PSScriptRoot)) {
    $scriptRoot = (Get-Location).Path
} else {
    $scriptRoot = $PSScriptRoot
}
if ([string]::IsNullOrWhiteSpace($IconPath)) {
    $IconPath = Join-Path $scriptRoot "..\src-tauri\icons\icon.ico"
    if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
        $IconPath = Join-Path $scriptRoot "icons\icon.ico"
    }
}
$exe = [System.IO.Path]::GetFullPath($ExePath)
$ico = [System.IO.Path]::GetFullPath($IconPath)
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "RELEASE_EXE_NOT_FOUND:$exe" }
if (-not (Test-Path -LiteralPath $ico -PathType Leaf)) { throw "ICON_FILE_NOT_FOUND:$ico" }

Add-Type -TypeDefinition @"
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class PeIconResources {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr BeginUpdateResourceW(string fileName, bool deleteExistingResources);

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool UpdateResourceW(IntPtr update, IntPtr type, IntPtr name, ushort language, byte[] data, uint dataSize);

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool EndUpdateResourceW(IntPtr update, bool discard);

    static IntPtr ResourceId(ushort id) { return new IntPtr(id); }

    public static void ReplaceIcon(string executable, byte[] ico) {
        if (ico == null || ico.Length < 6) throw new ArgumentException("ICO_INVALID");
        ushort reserved = BitConverter.ToUInt16(ico, 0);
        ushort type = BitConverter.ToUInt16(ico, 2);
        ushort count = BitConverter.ToUInt16(ico, 4);
        if (reserved != 0 || type != 1 || count == 0 || ico.Length < 6 + count * 16) throw new ArgumentException("ICO_INVALID");

        IntPtr update = BeginUpdateResourceW(executable, false);
        if (update == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "BEGIN_UPDATE_RESOURCE_FAILED");
        bool committed = false;
        try {
            byte[] group = new byte[6 + count * 14];
            Buffer.BlockCopy(ico, 0, group, 0, 6);
            ushort iconId = 1;
            for (int i = 0; i < count; i++) {
                int directoryEntry = 6 + i * 16;
                int groupEntry = 6 + i * 14;
                ushort planes = BitConverter.ToUInt16(ico, directoryEntry + 4);
                ushort bits = BitConverter.ToUInt16(ico, directoryEntry + 6);
                uint imageSize = BitConverter.ToUInt32(ico, directoryEntry + 8);
                uint imageOffset = BitConverter.ToUInt32(ico, directoryEntry + 12);
                if (imageOffset > ico.Length || imageSize > ico.Length - imageOffset) throw new ArgumentException("ICO_FRAME_INVALID");

                byte[] image = new byte[imageSize];
                Buffer.BlockCopy(ico, (int)imageOffset, image, 0, (int)imageSize);
                if (!UpdateResourceW(update, ResourceId(3), ResourceId(iconId), 0, image, (uint)image.Length))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "UPDATE_ICON_FRAME_FAILED");

                group[groupEntry] = ico[directoryEntry];
                group[groupEntry + 1] = ico[directoryEntry + 1];
                group[groupEntry + 2] = ico[directoryEntry + 2];
                group[groupEntry + 3] = ico[directoryEntry + 3];
                Buffer.BlockCopy(BitConverter.GetBytes(planes), 0, group, groupEntry + 4, 2);
                Buffer.BlockCopy(BitConverter.GetBytes(bits), 0, group, groupEntry + 6, 2);
                Buffer.BlockCopy(BitConverter.GetBytes(imageSize), 0, group, groupEntry + 8, 4);
                Buffer.BlockCopy(BitConverter.GetBytes(iconId), 0, group, groupEntry + 12, 2);
                iconId++;
            }
            if (!UpdateResourceW(update, ResourceId(14), ResourceId(32512), 0, group, (uint)group.Length))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "UPDATE_GROUP_ICON_FAILED");
            committed = true;
        } finally {
            if (!EndUpdateResourceW(update, !committed)) throw new Win32Exception(Marshal.GetLastWin32Error(), "END_UPDATE_RESOURCE_FAILED");
        }
    }
}
"@

[PeIconResources]::ReplaceIcon($exe, [System.IO.File]::ReadAllBytes($ico))
Write-Output "Embedded $ico into $exe"
