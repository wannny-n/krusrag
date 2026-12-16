param(
    [ValidateSet('qwen35-2b','qwen3-4b','qwen3-1.7b')][string]$Model = 'qwen35-2b',
    [ValidateSet('cpu','vulkan')][string]$Backend = 'cpu',
    [int]$Port = 8081,
    [int]$Threads = 4,
    [int]$Context = 4096,
    [int]$GpuLayers = 99,
    [switch]$Background
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$manifest = Get-Content -LiteralPath (Join-Path $root 'models/llm_manifest.json') -Raw | ConvertFrom-Json
$modelPath = Join-Path $root $manifest.models.$Model.path
$runtimePath = Join-Path $root $manifest.runtime.$Backend.path
$server = Get-ChildItem -LiteralPath $runtimePath -Filter llama-server.exe -Recurse | Select-Object -First 1
if (-not $server -or -not (Test-Path -LiteralPath $modelPath)) { throw 'Run scripts/download_models.py first.' }
if ($Backend -eq 'cpu') { $GpuLayers = 0 }
$serverArgs = @('-m', ('"' + $modelPath + '"'), '--alias', $Model, '--host', '127.0.0.1', '--port', $Port, '-c', $Context, '-t', $Threads, '-tb', $Threads, '-ngl', $GpuLayers, '-np', '1', '--jinja', '--reasoning', 'off', '--reasoning-budget', '0', '--no-webui')
if ($Background) {
    $logDir = Join-Path $root 'reports'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $process = Start-Process -FilePath $server.FullName -ArgumentList $serverArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir 'llama.stdout.log') -RedirectStandardError (Join-Path $logDir 'llama.stderr.log')
    Write-Output "PID=$($process.Id) MODEL=$Model API=http://127.0.0.1:$Port/v1"
} else {
    $serverArgs[1] = $modelPath
    & $server.FullName @serverArgs
}
