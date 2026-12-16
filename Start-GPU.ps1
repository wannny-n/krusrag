param([ValidateRange(1,99)][int]$Layers=8,[string]$Device='',[switch]$Probe)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$port=if($Probe){18085}else{8081}
if ((Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) -or ((-not $Probe) -and (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue))) {
    throw 'Ports busy. Close the assistant with Stop.cmd before switching modes.'
}
$exe=Join-Path $PSScriptRoot 'runtime/llama-vulkan/llama-server.exe'
$log=if($Probe){'reports/gpu-probe'}else{'reports/gpu'}
$p=$null
$ready=$false
try {
    $ErrorActionPreference='Continue'
    $lines=@(& $exe --list-devices 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference='Stop'
    $devices=@($lines | Where-Object {$_ -match '^\s*Vulkan\d+:'})
    $devices | Set-Content "$log-devices.txt"
    $devices | ForEach-Object {Write-Host $_}
    if($Device){
        if($Device -notmatch '^Vulkan\d+$'){throw 'Invalid Vulkan device name'}
        $choice=$devices | Where-Object { $_ -match "^\s*${Device}:" } | Select-Object -First 1
    }else{
        $choice=$devices | Where-Object {$_ -match 'RX\s*550(?!\d)'} | Select-Object -First 1
        if(-not $choice -and $devices.Count -eq 1 -and $devices[0] -notmatch 'Vega\s*11'){ $choice=$devices[0] }
    }
    if(-not $choice){throw 'RX 550 not identified. Check reports/gpu-devices.txt and Vulkan drivers.'}
    $name=($choice -split ':')[0].Trim()
    $model=(Get-Content 'models/llm_manifest.json' -Raw | ConvertFrom-Json).models.'qwen35-2b'.path
    $argsList=@('-m',('"' + $model + '"'),'--alias','qwen35-2b','--host','127.0.0.1','--port',$port,'-c','4096','-t','4','-tb','4','-np','1','-ngl',$Layers,'--device',$name,'-lv','4','--jinja','--reasoning','off','--reasoning-budget','0','--no-webui')
    $p=Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot -ArgumentList $argsList -PassThru -WindowStyle Hidden -RedirectStandardError "$log.log" -RedirectStandardOutput "$log.out"
    for($i=0;$i -lt 100;$i++){
        if($p.HasExited){break}
        try{if((Invoke-RestMethod "http://127.0.0.1:$port/health" -TimeoutSec 1).status -eq 'ok'){ $ready=$true;break }}catch{}
        Start-Sleep -Seconds 1
    }
    if(-not $ready){throw 'Model did not start'}
    $details=Get-Content "$log.log" | Select-String 'offloaded [0-9]+/[0-9]+ layers to GPU'
    if(-not ($details -match 'offloaded [1-9][0-9]*/')){throw 'Could not verify GPU offload'}
    Write-Host "$choice"
    Write-Host "$details"
    if($Probe){
        $body=@{model='qwen35-2b';messages=@(@{role='user';content='Reply with the number 7.'});temperature=0;max_tokens=12;chat_template_kwargs=@{enable_thinking=$false}} | ConvertTo-Json -Depth 6
        $result=Invoke-RestMethod "http://127.0.0.1:$port/v1/chat/completions" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 60
        Write-Host $result.choices[0].message.content
    }else{$p.Id | Set-Content runtime/llama.pid}
}catch{
    $ready=$false
    if($Probe){throw}
    Write-Warning "$_ - switching to CPU. See reports/gpu.log"
}finally{
    if(($Probe -or -not $ready) -and $p -and -not $p.HasExited){$p.Kill();$p.WaitForExit()}
}
if(-not $Probe){& "$PSScriptRoot/Start.ps1"}
