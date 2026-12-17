param([string]$Python = '')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$venv = Join-Path $PWD '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $venv)) {
    if (!$Python) {
        $bundled = Get-ChildItem .python -Filter python.exe -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object FullName -Match 'cpython-3\.12\.' | Select-Object -First 1
        if ($bundled) { $Python = $bundled.FullName }
    }
    if ($Python) {
        & $Python -m venv .venv
    } else {
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if (!$launcher) { throw 'Install Python 3.12 or pass its executable path using -Python.' }
        & $launcher.Source -3.12 -m venv .venv
    }
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
& $venv -c "import cv2, numpy, PIL, requests, tkinter"
if ($LASTEXITCODE) {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        $env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache'
        & $uv.Source pip install --python $venv -r requirements.lock.txt
    } else {
        & $venv -m pip install -r requirements.lock.txt
    }
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
& $venv -m unittest discover -s test -t . -q
exit $LASTEXITCODE
