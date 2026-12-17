$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$version = 'v0.40.21'
$release = Invoke-RestMethod "https://api.github.com/repos/ollama/ollama/releases/tags/$version" -Headers @{'User-Agent'='calligraphy-agent'}
$asset = $release.assets | Where-Object name -eq 'ollama-windows-amd64.zip'
if ($asset.digest -notmatch '^sha256:[0-9a-f]{64}$') {
    throw 'Official Ollama archive digest unavailable.'
}
$directory = New-Item -ItemType Directory -Force "data/runtime/ollama-$version"
$archive = Join-Path $directory.FullName $asset.name
if (!(Test-Path -LiteralPath $archive) -or (Get-Item -LiteralPath $archive).Length -ne $asset.size) {
    curl.exe --fail --location --retry 3 --continue-at - --silent --show-error --output $archive $asset.browser_download_url
    if ($LASTEXITCODE) { throw "Ollama download failed ($LASTEXITCODE)." }
}
if ((Get-FileHash -LiteralPath $archive).Hash -ne $asset.digest.Substring(7)) {
    throw 'Ollama archive failed SHA-256 verification.'
}
tar -xf $archive -C $directory.FullName
if ($LASTEXITCODE) { throw "Ollama archive extraction failed ($LASTEXITCODE)." }
& (Join-Path $directory.FullName 'ollama.exe') --version
exit $LASTEXITCODE
