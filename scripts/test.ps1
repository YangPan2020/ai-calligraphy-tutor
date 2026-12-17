$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
& .\.venv\Scripts\python.exe -m unittest discover -s test -t . -v
exit $LASTEXITCODE
