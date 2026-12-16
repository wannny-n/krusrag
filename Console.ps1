param([ValidateSet('qwen35-2b','qwen3-4b','qwen3-1.7b')][string]$Model='qwen35-2b',[switch]$SourcesOnly)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$python=Join-Path $PSScriptRoot 'runtime/python/python.exe'
if (-not (Test-Path $python)) { $python=Join-Path $PSScriptRoot '.venv/Scripts/python.exe' }
if (-not (Test-Path 'data/index.json')) { throw 'Index is not ready yet. See reports/index-build.log.' }
$config=Get-Content 'config/settings.json' -Raw | ConvertFrom-Json
if ($config.model -ne $Model) {
    $config.model=$Model
    $config | ConvertTo-Json | Set-Content 'config/settings.json' -Encoding utf8
}
if (-not $SourcesOnly) {
    try { $health=Invoke-RestMethod 'http://127.0.0.1:8081/health' -TimeoutSec 2 } catch { $health=$null }
    if (-not $health) {
        $result=& "$PSScriptRoot/scripts/run_llama.ps1" -Model $Model -Backend cpu -Background
        Write-Output $result
        if ($result -match 'PID=(\d+)') { $Matches[1] | Set-Content 'runtime/llama.pid' }
    }
    $ready=$false
    for ($i=0;$i -lt 60;$i++) {
        try { if ((Invoke-RestMethod 'http://127.0.0.1:8081/health' -TimeoutSec 1).status -eq 'ok') { $ready=$true;break } } catch {}
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'Model did not start. See reports/llama.stderr.log.' }
    $models=Invoke-RestMethod 'http://127.0.0.1:8081/v1/models' -TimeoutSec 2
    if ($Model -notin $models.data.id) { throw 'A different model is already running. Run Stop.ps1 before switching models.' }
}
$env:PYTHONIOENCODING='utf-8'
if ($SourcesOnly) { & $python scripts/chat.py --sources-only } else { & $python scripts/chat.py }

