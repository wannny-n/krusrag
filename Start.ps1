param([ValidateSet('qwen35-2b','qwen3-4b','qwen3-1.7b')][string]$Model='qwen35-2b',[ValidateSet('cpu','vulkan')][string]$Backend='cpu')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$python=Join-Path $PSScriptRoot 'runtime/python/python.exe'
if (-not (Test-Path $python)) { $python=Join-Path $PSScriptRoot '.venv/Scripts/python.exe' }
if (-not (Test-Path $python)) { throw 'Python runtime missing. See README.md.' }
if (-not (Test-Path 'data/index.json')) { throw 'Search index missing. Run Install.cmd or follow README.md.' }
$config=Get-Content 'config/settings.json' -Raw | ConvertFrom-Json
if ($config.model -ne $Model) {
    $config.model=$Model
    $config | ConvertTo-Json | Set-Content 'config/settings.json' -Encoding utf8
}
try { $health=Invoke-RestMethod 'http://127.0.0.1:8081/health' -TimeoutSec 2 } catch { $health=$null }
if (-not $health) {
    $result=& "$PSScriptRoot/scripts/run_llama.ps1" -Model $Model -Backend $Backend -Background
    Write-Output $result
    if ($result -match 'PID=(\d+)') { $Matches[1] | Set-Content 'runtime/llama.pid' }
}
$ready=$false
for ($i=0;$i -lt 45;$i++) {
    try { if ((Invoke-RestMethod 'http://127.0.0.1:8081/health' -TimeoutSec 1).status -eq 'ok') { $ready=$true;break } } catch {}
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw 'Model did not start. See reports/llama.stderr.log.' }
try { $api=Invoke-RestMethod 'http://127.0.0.1:8080/health' -TimeoutSec 2 } catch { $api=$null }
if (-not $api) {
    $process=Start-Process -FilePath $python -ArgumentList 'scripts/serve.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput 'reports/api.stdout.log' -RedirectStandardError 'reports/api.stderr.log'
    $process.Id | Set-Content 'runtime/api.pid'
}
Write-Output 'Assistant: http://127.0.0.1:8080  API docs: http://127.0.0.1:8080/docs'
$apiReady=$false
for ($i=0;$i -lt 60;$i++) {
    try { if ((Invoke-RestMethod 'http://127.0.0.1:8080/health' -TimeoutSec 1).status -eq 'ready') { $apiReady=$true;break } } catch {}
    Start-Sleep -Seconds 1
}
if (-not $apiReady) { throw 'Web app did not start. See reports/api.stderr.log.' }
Start-Process 'http://127.0.0.1:8080'
