param(
    [ValidateSet('DSHOW','MSMF')]
    [string]$Backend = 'DSHOW',
    [int]$Index = 0
)
Set-Location (Split-Path -Parent $PSScriptRoot)
& .\.venv\Scripts\python.exe -X utf8 scripts/camera_probe.py --backend $Backend --index $Index
exit $LASTEXITCODE
