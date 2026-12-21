param([switch]$Worker,[string]$Database,[string]$ScannerRoot,[string]$OutputRoot='D:\ScalpRadar-Office-Research',[string]$PreviewZip)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$script=$MyInvocation.MyCommand.Path
if (!(Test-Path 'D:\')) { throw 'D: tidak tersedia. Tidak akan menggunakan C:.' }
New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
if (([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($OutputRoot))) -ne 'D:\') { throw 'OutputRoot wajib berada di D:.' }
$env:TEMP=Join-Path $OutputRoot 'temp';$env:TMP=$env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
$cfgPath=Join-Path $OutputRoot 'office-settings.json'
if (!(Test-Path $cfgPath)) {
    @{intervalMinutes=180;regimes=$true;minFreeGB=12;horizons=@(5,15,30,60,120,240,480);entryDelays=@(0,1,3);targetsPct=@(.5,1,2,3,5,8,10,15,20);stopsPct=@(.5,1,1.5,3)} | ConvertTo-Json | Set-Content $cfgPath -Encoding UTF8
}
function Assert-DFile([string]$p) {
    if ([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($p)) -ne 'D:\') { throw "Database wajib di D: $p" }
}
function Get-Python {
    # PowerShell 5.1 treats redirected native stderr as an ErrorRecord.
    # A failed interpreter probe is expected and must not abort fallback.
    $ErrorActionPreference='Continue'
    $probe='import sys; assert sys.version_info >= (3,10); print(sys.executable)'
    $py=Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($py) {
        $out=& $py.Source -3 -c $probe 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) {
            $exe=[string]($out | Select-Object -Last 1)
            if (Test-Path -LiteralPath $exe -PathType Leaf) {return $exe}
        }
    }
    $paths=@(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
    foreach ($base in @("$env:LOCALAPPDATA\Programs\Python",$env:ProgramFiles,'D:\')) {
        if ($base -and (Test-Path -LiteralPath $base)) {
            $paths+=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python*' -ErrorAction SilentlyContinue | ForEach-Object {Join-Path $_.FullName 'python.exe'})
        }
    }
    foreach ($exe in ($paths | Where-Object {$_ -and $_ -notlike '*\Microsoft\WindowsApps\*'} | Select-Object -Unique)) {
        if (!(Test-Path -LiteralPath $exe -PathType Leaf)) {continue}
        $out=& $exe -c $probe 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) {return [string]($out | Select-Object -Last 1)}
    }
    throw 'Python 3.10+ tidak ditemukan. Install Python asli (bukan shortcut Microsoft Store), lalu jalankan ulang.'
}
if (!$Worker) {
    if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Scanner masih aktif. Tutup normal terlebih dahulu; tidak akan meluncurkan collector kedua.'
    }
    if (!$ScannerRoot) {
        if (!$PreviewZip) { $PreviewZip=Join-Path $root 'scanner-preview.zip' }
        $existing=Join-Path $OutputRoot 'scanner-79512ab\ScalpRadar-R8-Preview'
        if (Test-Path (Join-Path $existing 'START-WINDOWS.bat')) {
            $ScannerRoot=$existing
        } elseif (Test-Path $PreviewZip -PathType Leaf) {
            $dest=Join-Path $OutputRoot 'scanner-79512ab'
            if (Test-Path $dest) {throw 'Folder scanner sudah ada namun tidak lengkap; jangan overwrite'}
            Expand-Archive -LiteralPath $PreviewZip -DestinationPath $dest
            $ScannerRoot=Join-Path $dest 'ScalpRadar-R8-Preview'
        } else {
            $ScannerRoot=Read-Host 'Folder scanner existing (mis. D:\ScalpRadar-R8-Preview)'
        }
    }
    $ScannerRoot=(Resolve-Path -LiteralPath $ScannerRoot).Path
    foreach($n in @('START-WINDOWS.bat','export_lite.py','r8_shadow.py','radar_r12.py','migrate_database.py','database_location.py')) {
        if (!(Test-Path -LiteralPath (Join-Path $ScannerRoot $n) -PathType Leaf)) { throw "Scanner tidak lengkap: $n" }
    }
    if (!(Select-String -Path (Join-Path $ScannerRoot 'radar_r12.py') -SimpleMatch 'SCANNER_R8_CAPTURE' -Quiet)) {
        throw 'Build scanner tidak mendukung capture R8'
    }
    $python=Get-Python
    $default='D:\ScalpRadar-Office-Data\Active\signals.sqlite3'
    if (!$Database) {
        Write-Host 'Mendeteksi database Scalp Radar secara otomatis...' -ForegroundColor Cyan
        try {
            $ErrorActionPreference='Continue'
            $resolved = & $python (Join-Path $root 'research\office_database.py') $ScannerRoot
            $dbExit=$LASTEXITCODE
        } finally { $ErrorActionPreference='Stop' }
        if ($dbExit -ne 0 -or !$resolved) { throw 'Deteksi database berhenti; lihat pesan di atas. Tidak membuat database pengganti.' }
        $Database = [string]($resolved | Select-Object -Last 1)
    }
    Assert-DFile $Database
    if (!(Test-Path -LiteralPath $Database -PathType Leaf)) { throw 'Database tidak ditemukan; tidak membuat otomatis' }
    $Database=(Resolve-Path -LiteralPath $Database).Path
    $flags=@{SCANNER_DB=$Database;SCANNER_R12='1';SCANNER_R7_FORWARD='1';SCANNER_R8_CAPTURE='1';SCANNER_LIVE_UPDATE='0'}
    foreach ($key in $flags.Keys) {
        [Environment]::SetEnvironmentVariable($key,$flags[$key],'User')
        Set-Item "Env:$key" $flags[$key]
    }
    Push-Location $ScannerRoot
    try {
        & $python -c "import database_location as d,sys;d.save_location(sys.argv[1])" $Database
        if ($LASTEXITCODE) {throw 'Konfigurasi lokasi gagal'}
    } finally { Pop-Location }
    Write-Host "Database: $Database"
    Write-Host "Scanner: $ScannerRoot"
    # Use the same verified interpreter for scanner and worker, avoiding another PATH/Store lookup.
    $env:SCALPRADAR_OFFICE_PYTHON=$python
    $env:PATH=(Split-Path -Parent $python)+';'+$env:PATH
    $scannerBat=Join-Path $root 'tools\START-OFFICE-SCANNER.bat'
    Start-Process -FilePath $env:ComSpec -ArgumentList ('/k ""'+$scannerBat+'""') -WorkingDirectory $ScannerRoot
    $argsList=@('-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $script + '"'),'-Worker','-Database',('"' + $Database + '"'),'-ScannerRoot',('"' + $ScannerRoot + '"'),'-OutputRoot',('"' + $OutputRoot + '"'))
    Start-Process -FilePath 'powershell.exe' -ArgumentList $argsList -WindowStyle Hidden
    explorer.exe $OutputRoot
    Write-Host 'Scanner + worker riset dimulai. Worker.log, office-settings.json dan Results berada di D:.' -ForegroundColor Green
    exit
}
Assert-DFile $Database
$host.UI.RawUI.WindowTitle='Scalp Radar Office Research'
$log=Join-Path $OutputRoot 'worker.log'
$workerLock=[IO.File]::Open((Join-Path $OutputRoot 'worker.lock'),'OpenOrCreate','ReadWrite','None')
function Log([string]$s){("$(Get-Date -Format s) $s") | Tee-Object -FilePath $log -Append}
try {
    (Get-Process -Id $PID).PriorityClass='BelowNormal'
    $python=Get-Python
    try {
        $ErrorActionPreference='Continue'
        & $python -c 'import numpy' 2>$null
        $numpyExit=$LASTEXITCODE
    } finally { $ErrorActionPreference='Stop' }
    if ($numpyExit -ne 0) {
        $venv=Join-Path $OutputRoot 'venv'
        & $python -m venv $venv
        if ($LASTEXITCODE) {throw 'venv failed'}
        $python=Join-Path $venv 'Scripts\python.exe'
        & $python -m pip install --no-cache-dir numpy
        if ($LASTEXITCODE) {throw 'numpy gagal diinstall'}
    }
    $sha=[Security.Cryptography.SHA256]::Create()
    try {$dbKey=[BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Database.ToLowerInvariant()))).Replace('-','').Substring(0,16)} finally {$sha.Dispose()}
    $lastfile=Join-Path $OutputRoot ("last_snapshot-$dbKey.txt")
    $lower=-1
    if (Test-Path $lastfile) {$lower=[long](Get-Content $lastfile -Raw)}
    $heartbeat=Join-Path (Split-Path $Database) 'r10-heartbeat.json'
    while ($true) {
        $bench=$null;$r8job=$null;$dest=$null
        try {
            $cfg=Get-Content $cfgPath -Raw | ConvertFrom-Json
            if ($cfg.intervalMinutes -lt 30 -or $cfg.intervalMinutes -gt 720) { throw 'intervalMinutes 30..720' }
            if ((Get-PSDrive D).Free -lt ([double]$cfg.minFreeGB * 1GB)) { throw 'D: free space below configured minimum' }
            if (!(Test-Path $heartbeat) -or ((Get-Date)-(Get-Item $heartbeat).LastWriteTime).TotalSeconds -gt 180) {
                Log 'Waiting for fresh scanner heartbeat'; Start-Sleep 30; continue
            }
            $stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
            $dest=Join-Path $OutputRoot "Results\$stamp"
            New-Item -ItemType Directory -Path $dest -Force | Out-Null
            $detail=Join-Path $dest "ScalpRadar-DETAIL-$stamp.zip"
            $bench=Start-Job -ArgumentList $root,$python,$Database,$dest -ScriptBlock {
                param($root,$python,$db,$dest)
                for($i=0;$i -lt 240 -and !(Test-Path (Join-Path $dest 'benchmark.stop'));$i++) {
                    $cpu=Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'" -ErrorAction SilentlyContinue
                    $ram=Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
                    $disk=Get-CimInstance Win32_PerfFormattedData_PerfDisk_LogicalDisk -ErrorAction SilentlyContinue|Where-Object Name -eq 'D:'
                    $obs=& $python (Join-Path $root 'research\home_audit.py') $db
                    [pscustomobject]@{time=(Get-Date -Format s);cpuPct=$cpu.PercentProcessorTime;freeRamKB=$ram.FreePhysicalMemory;diskQueue=$disk.CurrentDiskQueueLength;diskBytesSec=$disk.DiskBytesPersec;scanner=($obs|ConvertFrom-Json -ErrorAction SilentlyContinue)}|ConvertTo-Json -Depth 6 -Compress|Add-Content (Join-Path $dest 'benchmark.jsonl')
                    Start-Sleep 5
                }
            }
            Log "Export $detail"
            Push-Location $ScannerRoot
            try {
                try {
                    $ErrorActionPreference='Continue'
                    & $python export_lite.py --database $Database --daily --complete --detail --output $detail *> (Join-Path $dest 'export.log')
                    $exportExit=$LASTEXITCODE
                } finally { $ErrorActionPreference='Stop' }
                if ($exportExit -ne 0 -or !(Test-Path $detail)) {throw 'Export failed; inspect export.log'}
            } finally {Pop-Location}
            $probe=Join-Path (Split-Path $Database) 'research_r8.sqlite'
            $r8job=Start-Job -ArgumentList $root,$python,$detail,$probe,$dest -ScriptBlock {
                param($root,$python,$detail,$probe,$dest)
                Set-Location $root
                (Get-Process -Id $PID).PriorityClass='BelowNormal'
                & $python -m research.office_r8 $detail $probe (Join-Path $dest 'R8') *> (Join-Path $dest 'r8.log')
                if ($LASTEXITCODE) {throw 'R8 audit failed; inspect r8.log'}
            }
            Push-Location $root
            try {
                $arg=@('-m','research.office_batch',$detail,'--output',$dest,'--lower-ms',$lower,'--config',$cfgPath)
                if ($cfg.regimes) {$arg+='--regimes'}
                try {
                    $ErrorActionPreference='Continue'
                    & $python @arg *> (Join-Path $dest 'grid.log')
                    $gridExit=$LASTEXITCODE
                } finally { $ErrorActionPreference='Stop' }
                if ($gridExit) {throw 'Grid failed; inspect grid.log'}
            } finally { Pop-Location }
            Receive-Job $r8job -Wait -AutoRemoveJob -ErrorAction Continue | Out-File (Join-Path $dest 'r8-job.log')
            New-Item -ItemType File -Path (Join-Path $dest 'benchmark.stop') -Force | Out-Null
            Receive-Job $bench -Wait -AutoRemoveJob -ErrorAction Continue | Out-File (Join-Path $dest 'benchmark-job.log')
            $lower=[long](& $python -c "import zipfile,json,sys; z=zipfile.ZipFile(sys.argv[1]); print(json.loads(z.read('detail/manifest.json'))['snapshotMs'])" $detail)
            $lower|Set-Content $lastfile
            & $python -c "import pathlib,sys,zipfile; p=pathlib.Path(sys.argv[1]); files=[f for f in p.rglob('*') if f.is_file() and f.suffix.lower() in ('.csv','.json','.jsonl','.log','.sqlite') and not f.name.endswith('-AUDIT.json')]; z=zipfile.ZipFile(p/'RESEARCH-BATCH.zip','w',zipfile.ZIP_DEFLATED,compresslevel=6); [z.write(f,f.relative_to(p)) for f in files]; z.close()" $dest
            if ($LASTEXITCODE) {Log 'Research package compression failed; individual outputs retained'}
            elseif ((Get-Item (Join-Path $dest 'RESEARCH-BATCH.zip')).Length -gt 100MB) {Log 'Research package >100 MB; split selected audit outputs for delivery'}
            Log "Completed research batch: $dest"
            Start-Sleep -Seconds ([int]$cfg.intervalMinutes*60)
        } catch {
            Log "ERROR: $_"
            if ($dest) {New-Item -ItemType File -Path (Join-Path $dest 'benchmark.stop') -Force -ErrorAction SilentlyContinue | Out-Null}
            foreach ($job in @($bench,$r8job)) {if ($job) {Stop-Job -Job $job -ErrorAction SilentlyContinue; Remove-Job -Job $job -Force -ErrorAction SilentlyContinue}}
            Start-Sleep 120
        }
    }
} catch {Log "FATAL: $_";throw} finally {$workerLock.Dispose()}
