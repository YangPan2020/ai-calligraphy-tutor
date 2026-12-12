param(
    [ValidateSet('llama.cpp','ollama')]
    [string]$Engine = 'ollama',
    [string]$Model = 'qwen3-vl:4b-instruct',
    [switch]$Prewarm,
    [switch]$CameraPreview,
    [switch]$WindowsCamera,
    [switch]$AutoTutor,
    [switch]$RotateCamera,
    [string]$ReviewReport
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path '.venv\Scripts\python.exe')) {
    throw 'Missing project venv. See docs/DEPLOYMENT.md.'
}
$env:CALLIGRAPHY_REVIEW_SAMPLE = if ($ReviewReport) { (Resolve-Path -LiteralPath $ReviewReport).Path } else { '' }
$env:CALLIGRAPHY_ENGINE = $Engine
$env:CALLIGRAPHY_MODEL = $Model
$env:CALLIGRAPHY_CAMERA_PREVIEW = if ($CameraPreview) { "1" } else { "0" }
$env:CALLIGRAPHY_WINDOWS_CAMERA = if ($WindowsCamera) { "1" } else { "0" }
$env:CALLIGRAPHY_AUTO_TUTOR = if ($AutoTutor) { "1" } else { "0" }
$env:CALLIGRAPHY_ROTATE_CAMERA = if ($RotateCamera) { "1" } else { "0" }
if ($Engine -eq 'ollama' -and !$ReviewReport) {
    try {
        & .\scripts\start-model.ps1 -Model $Model | Out-Null
        if ($Prewarm -and $Model -eq 'qwen4:35b-a3b') {
            Write-Host 'Warming up Qwen4 using generated pictures. Cold start can take over two minutes.'
            & .\.venv\Scripts\python.exe scripts/vision_smoke.py --model $Model --native
            if ($LASTEXITCODE) { Write-Warning 'Vision warm-up did not pass.' }
        }
    } catch {
        Write-Warning "Ollama is unavailable. Image comparison can still run. $($_.Exception.Message)"
    }
}
& .\.venv\Scripts\python.exe app.py
exit $LASTEXITCODE
