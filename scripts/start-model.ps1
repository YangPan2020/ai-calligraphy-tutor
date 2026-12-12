param(
    [ValidateSet('qwen3-vl:4b-instruct','qwen4:35b-a3b')]
    [string]$Model = 'qwen3-vl:4b-instruct',
    [switch]$Pull
)
$ErrorActionPreference = 'Stop'
$uri = 'http://127.0.0.1:11434'
try {
    $status = Invoke-RestMethod "$uri/api/version" -TimeoutSec 3
} catch {
    throw 'Start Ollama from the Windows Start menu. The shared service at 127.0.0.1:11434 is unavailable.'
}
if ($Model -eq 'qwen4:35b-a3b' -and [version]$status.version -lt [version]'0.40.21') {
    throw "Shared Ollama version $($status.version) does not support Qwen4. Upgrade Ollama to 0.40.21 or later."
}
$models = (Invoke-RestMethod "$uri/api/tags" -TimeoutSec 5).models
if (!$Pull -and $Model -notin $models.name) {
    throw "Model $Model is missing from shared Ollama on 11434."
}
$status
if ($Pull) {
    $previous = $env:OLLAMA_HOST
    try {
        $env:OLLAMA_HOST = '127.0.0.1:11434'
        & ollama pull $Model
        exit $LASTEXITCODE
    } finally { $env:OLLAMA_HOST = $previous }
}
