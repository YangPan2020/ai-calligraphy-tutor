$previous = $env:OLLAMA_HOST
try {
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    & ollama list
    exit $LASTEXITCODE
} finally { $env:OLLAMA_HOST = $previous }
