$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
& .\.venv\Scripts\python.exe --version
& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
pnputil /enum-devices /connected /class Camera
try {
    $uri = 'http://127.0.0.1:11434'
    Invoke-RestMethod "$uri/api/version" -TimeoutSec 3
    (Invoke-RestMethod "$uri/api/tags" -TimeoutSec 3).models | Select-Object name, size, digest
} catch {
    Write-Warning 'Project Ollama is not listening. Run scripts/start-model.ps1 to start it.'
}
