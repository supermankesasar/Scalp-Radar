param([ValidateSet('Start','Export','New','Fresh','Home')][string]$Mode='Start')
$ErrorActionPreference='Stop'
$code=Split-Path -Parent $PSScriptRoot
if ((Split-Path -Leaf $code) -eq 'main' -and (Test-Path (Join-Path (Split-Path -Parent $code) 'trial\research\unified_runner.py'))) {
    $root=Split-Path -Parent $code
    $trial=Join-Path $root 'trial'
} else {
    # Allow a flat Git checkout for developers; packaged distribution is three roots.
    $root=$code
    $trial=$code
}
Set-Location -LiteralPath $code
$env:PYTHONPATH="$code;$trial"
if ([IO.Path]::GetPathRoot($root) -ne 'D:\') {throw 'Extract package into D:\ScalpRadar. Database will never use C:.'}
$runtime=Join-Path $root 'main\runtime'
New-Item -ItemType Directory -Path (Join-Path $runtime 'temp') -Force | Out-Null
$env:TEMP=Join-Path $runtime 'temp'
$env:TMP=$env:TEMP
$env:PYTHONUTF8='1'
function Find-Python {
    $ErrorActionPreference='Continue'
    $probe='import sys; assert sys.version_info >= (3,10); print(sys.executable)'
    $py=Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($py) {
        $out=& $py.Source -3 -c $probe 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) {
            $exe=[string]($out|Select-Object -Last 1)
            if (Test-Path -LiteralPath $exe -PathType Leaf) {return $exe}
        }
    }
    $paths=@(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
    foreach($base in @("$env:LOCALAPPDATA\Programs\Python",$env:ProgramFiles,'D:\')) {
        if($base -and (Test-Path -LiteralPath $base)){
            $paths+=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python*' -ErrorAction SilentlyContinue | ForEach-Object {Join-Path $_.FullName 'python.exe'})
        }
    }
    foreach($exe in ($paths | Where-Object {$_ -and $_ -notlike '*\Microsoft\WindowsApps\*'} | Select-Object -Unique)) {
        if (!(Test-Path -LiteralPath $exe -PathType Leaf)){continue}
        $out=& $exe -c $probe 2>$null
        if($LASTEXITCODE -eq 0 -and $out){return [string]($out|Select-Object -Last 1)}
    }
    throw 'Python 3.10+ not found. Install Python 3.12, then restart START.bat.'
}
function Invoke-Checked([string]$Exe,[string[]]$Arg) {
    $ErrorActionPreference='Continue'
    & $Exe @Arg
    if($LASTEXITCODE -ne 0){throw "Python command failed (exit $LASTEXITCODE)."}
}
$venv=Join-Path $runtime 'venv'
$python=Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    $base=Find-Python
    Write-Host "Python: $base; installing local runtime inside $root\main\runtime"
    Invoke-Checked $base @('-m','venv',$venv)
}
try{
    $ErrorActionPreference='Continue'
    & $python -c "import numpy,psutil,websockets;assert websockets.__version__=='15.0.1'" 2>$null
    $ok=$LASTEXITCODE -eq 0
} finally {$ErrorActionPreference='Stop'}
if (!$ok) {
    Write-Host 'Installing dependencies into D: local runtime...' -ForegroundColor Cyan
    Invoke-Checked $python @('-m','pip','install','--no-cache-dir','-r',(Join-Path $code 'requirements-unified.txt'))
}
if ($Mode -eq 'Home') {
    Invoke-Checked $python @('-u','-m','tools.start_fresh',(Join-Path $runtime 'home'),'--home')
    exit
}
if ($Mode -eq 'Fresh') {
    Invoke-Checked $python @('-u','-m','tools.start_fresh',(Join-Path $root 'database'))
    exit
}
if ($Mode -eq 'Export' -and (Test-Path -LiteralPath (Join-Path $root 'database\market.sqlite3'))) {
    $db=Join-Path $root 'database\signals.sqlite3'
    $out=Join-Path $root 'exports'
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    $file=Join-Path $out ('ScalpRadar-3plus3-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.zip')
    Invoke-Checked $python @('-m','scanner.screening_history',$db,$file)
    Write-Host "Export: $file"
    exit
}
$argsList=@('-u','-m','research.unified_runner')
if ($Mode -eq 'Export') {$argsList+='--export'}
if ($Mode -eq 'New') {$argsList+='--new'}
Invoke-Checked $python $argsList
