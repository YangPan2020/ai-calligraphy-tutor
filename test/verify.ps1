$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
& .\scripts\bootstrap.ps1
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
try {
    & .\scripts\start-model.ps1 -Model 'qwen3-vl:4b-instruct' | Out-Null
} catch {
    Write-Warning $_.Exception.Message
    exit 1
}
& .\.venv\Scripts\python.exe test/vision_smoke.py --native --model qwen3-vl:4b-instruct
exit $LASTEXITCODE
