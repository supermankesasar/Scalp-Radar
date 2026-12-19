param(
    [switch]$Apply,
    [ValidateRange(0,3650)][int]$MinimumAgeDays = 7,
    [string]$Destination = 'D:\ScalpRadar-LocalArchive'
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$Root = [IO.Path]::GetFullPath($Root).TrimEnd('\')
$Destination = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
if ($Destination -eq $Root -or $Destination.StartsWith($Root+'\',[StringComparison]::OrdinalIgnoreCase) -or
    $Root.StartsWith($Destination+'\',[StringComparison]::OrdinalIgnoreCase)) {
    throw 'Archive target must be a separate directory, not repository or its ancestor.'
}
if ($Destination -match '(?i)\\(?:data|backup|backups|ScalpRadar)(?:\\|$)') {
    throw 'Choose a distinct archive directory, not a database or backup path.'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$cutoff = (Get-Date).AddDays(-$MinimumAgeDays)
$candidates = @()
foreach ($dir in @($Root, (Join-Path $Root 'exports'))) {
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) {continue}
    $folder = Get-Item -LiteralPath $dir
    if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) {continue}
    $label = if ($dir -eq $Root) {'root'} else {'exports'}
    foreach ($file in Get-ChildItem -LiteralPath $dir -File) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {continue}
        if ($file.LastWriteTime -gt $cutoff -or $file.Name -notmatch '^(scalp-radar-(DETAIL|LITE)-.*|audit-.*)\.zip$') {continue}
        # Do not move complete DB backups or ambiguous/unreadable archives.
        try {
            $zip = [IO.Compression.ZipFile]::OpenRead($file.FullName)
            try {
                $unsafe = @($zip.Entries | Where-Object { $_.FullName -match '(?i)(\.sqlite(?:3)?(?:-|\.|$)|\.db(?:-|\.|$)|database-location\.json|(^|/)backup[s]?(/|$))' }).Count -gt 0
            } finally { $zip.Dispose() }
        } catch {Write-Warning "Skipping unreadable ZIP: $($file.Name)";continue}
        if ($unsafe) {Write-Warning "Skipping DB/backup archive: $($file.Name)";continue}
        $target = Join-Path (Join-Path $Destination $label) $file.Name
        $srcFull = [IO.Path]::GetFullPath($file.FullName)
        $dstFull = [IO.Path]::GetFullPath($target)
        if (-not $srcFull.StartsWith($Root+'\',[StringComparison]::OrdinalIgnoreCase) -or
            -not $dstFull.StartsWith($Destination+'\',[StringComparison]::OrdinalIgnoreCase)) {
            throw 'Unexpected path; refusing move.'
        }
        $candidates += [pscustomobject]@{ Source=$srcFull; Target=$dstFull; MB=[math]::Round($file.Length/1MB,2) }
    }
}
$candidates | Format-Table -AutoSize
Write-Host 'These hybrid-trials directories are NOT moved; inspect separately.'
$trials = Join-Path $Root 'hybrid-trials'
if (Test-Path -LiteralPath $trials -PathType Container) {
    Get-ChildItem -LiteralPath $trials -Directory | Select-Object Name,LastWriteTime | Format-Table -AutoSize
}
if (-not $Apply) {Write-Host 'Preview only. Run again with -Apply after review.';return}
foreach ($item in $candidates) {
    $parent = Split-Path -Parent $item.Target
    if (Test-Path -LiteralPath $item.Target) {Write-Warning "Destination exists; skipped $($item.Source)";continue}
    # Reject redirected destinations, including ancestors that already exist.
    for ($part = $parent; $part; $part = Split-Path -Parent $part) {
        if ((Test-Path -LiteralPath $part) -and ((Get-Item -LiteralPath $part).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Redirected destination: $part"
        }
    }
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    Move-Item -LiteralPath $item.Source -Destination $item.Target
}
Write-Host 'Done. No files deleted. SQLite, backups, config and hybrid-trials untouched.'
