param(
    [string]$Database='D:\ScalpRadar-Home-Data\signals.sqlite3',
    [string]$Detail,
    [string]$OutputRoot='D:\ScalpRadar-Lab-Results',
    [string[]]$LegacyZip=@(),
    [int]$Samples=12
)
$ErrorActionPreference='Stop'
$python=(Get-Command python -CommandType Application | Select-Object -First 1).Source
$root=Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $Database -PathType Leaf)) { throw "Missing database $Database" }
if (-not $Detail) {
    $folders=@((Join-Path (Split-Path -Parent $Database) 'exports'),(Join-Path (Split-Path -Parent (Split-Path -Parent $Database)) 'exports'),(Join-Path $HOME 'Downloads'),(Join-Path $root 'exports'))
    $detailFile=Get-ChildItem -LiteralPath $folders -Filter 'scalp-radar-DETAIL-*.zip' -File -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if (-not $detailFile) { throw 'Use -Detail with an existing DETAIL.zip' }
    $Detail=$detailFile.FullName
}
$Detail=(Resolve-Path -LiteralPath $Detail).Path
$dest=Join-Path $OutputRoot ("home-"+(Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $dest | Out-Null
Write-Host "Input $Detail"
Write-Host "Reports $dest"
Add-Type -AssemblyName System.IO.Compression.FileSystem
foreach ($legacy in $LegacyZip) {
    $archive=[IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $legacy).Path)
    try {
        foreach ($entry in $archive.Entries) {
            if ($entry.Name -match '\.(py|bat|json|ps1)$') {
                $stream=$entry.Open()
                $sha=[Security.Cryptography.SHA256]::Create()
                try {
                    $hash=[BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','')
                    [pscustomobject]@{zip=[IO.Path]::GetFileName($legacy);name=$entry.FullName;sha256=$hash} | ConvertTo-Json -Compress | Add-Content -LiteralPath (Join-Path $dest 'legacy.jsonl')
                } finally { $stream.Dispose(); $sha.Dispose() }
            }
        }
    } finally { $archive.Dispose() }
}
$job=Start-Job -ArgumentList $root,$Detail,$dest,$python -ScriptBlock {
    param($root,$Detail,$dest,$python)
    Set-Location -LiteralPath $root
    $ErrorActionPreference='Stop'
    & $python research/lab_grid.py $Detail --output-dir $dest
    if ($LASTEXITCODE -ne 0) { throw 'Grid replay failed' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $z=[IO.Compression.ZipFile]::OpenRead($Detail)
    try { $hasCapture=$null -ne $z.GetEntry('detail/research_r8.sqlite') } finally { $z.Dispose() }
    if ($hasCapture) {
        & $python research/r8_panel.py $Detail --output (Join-Path $dest 'panel.json')
        if ($LASTEXITCODE -ne 0) { throw 'R8 panel failed' }
    } else { Write-Output 'R8_CAPTURE_UNAVAILABLE' }
}
for ($i=0; $i -lt $Samples; $i++) {
    $record=& $python (Join-Path $root 'research/home_audit.py') $Database
    if ($LASTEXITCODE -ne 0) { throw 'Observer failed' }
    $cpu=Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'" -ErrorAction SilentlyContinue
    $ram=Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
    $disk=Get-CimInstance Win32_PerfFormattedData_PerfDisk_LogicalDisk -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq ([IO.Path]::GetPathRoot($Database)).TrimEnd('\') }
    [pscustomobject]@{sample=$i;scanner=($record | ConvertFrom-Json);cpuPct=$cpu.PercentProcessorTime;freeRamKB=$ram.FreePhysicalMemory;diskQueue=$disk.CurrentDiskQueueLength;diskBytesSec=$disk.DiskBytesPersec;replay=$job.State.ToString()} | ConvertTo-Json -Depth 5 -Compress | Tee-Object -FilePath (Join-Path $dest 'benchmark.jsonl') -Append
    if ($i+1 -lt $Samples) { Start-Sleep -Seconds 5 }
}
Receive-Job -Job $job -Wait -AutoRemoveJob
