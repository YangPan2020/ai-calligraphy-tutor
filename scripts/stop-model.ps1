param([ValidateSet('qwen3-vl:4b-instruct','qwen4:35b-a3b')][string]$Model = 'qwen3-vl:4b-instruct')
$previous = $env:OLLAMA_HOST
try {
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    & ollama stop $Model
    exit $LASTEXITCODE
} finally { $env:OLLAMA_HOST = $previous }
