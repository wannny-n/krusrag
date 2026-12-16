param([switch]$Offline,[switch]$CpuOnly)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Get-PackageDigest([string]$Path) {
    $stream=[IO.File]::OpenRead($Path)
    try {
        $algo=[Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($algo.ComputeHash($stream)).Replace('-','') }
        finally { $algo.Dispose() }
    } finally { $stream.Dispose() }
}
function Find-LocalPackage([string]$Name){
    foreach($dir in @($PSScriptRoot,(Split-Path -Parent $PSScriptRoot))){
        $path=Join-Path $dir $Name
        if(Test-Path -LiteralPath $path -PathType Leaf){return $path}
    }
}
$release='https://github.com/wannny-n/krusrag/releases/download/v1.0.0'
function Get-ReleasePackage([string]$Name,[string]$Hash){
    $final=Join-Path $PSScriptRoot $Name
    $part=$final+'.part'
    if([IO.File]::Exists($part) -and (Get-PackageDigest $part) -eq $Hash){
        [IO.File]::Move($part,$final)
        return $final
    }
    Write-Host "Downloading $Name from GitHub Releases..."
    if (!(Get-Command curl.exe -ErrorAction SilentlyContinue)){throw 'curl.exe not found. Download the release ZIP manually.'}
    & curl.exe -fL --proto '=https' --proto-redir '=https' --connect-timeout 30 --retry 3 --progress-bar -C - -o $part "$release/$Name"
    if($LASTEXITCODE -ne 0){
        if(!(Test-Path -LiteralPath $part) -or (Get-PackageDigest $part) -ne $Hash){
            throw "Could not download $Name. Run Install.cmd again to resume, or download the ZIP manually."
        }
    }
    if((Get-PackageDigest $part) -ne $Hash){
        Move-Item -LiteralPath $part -Destination ($part+'.invalid-'+[guid]::NewGuid().ToString('N'))
        throw "Checksum mismatch for $Name. Run Install.cmd again."
    }
    [IO.File]::Move($part,$final)
    return $final
}
function Expand-LocalPackage($file,$hash,$prefix,$allowed){
    Write-Host "Checking $file ..."
    if((Get-PackageDigest $file) -ne $hash){throw "Unexpected archive version or damaged download: $file"}
    Write-Host 'Installing files. Please wait...'
    $zip=[IO.Compression.ZipFile]::OpenRead($file)
    try{
        foreach($item in $zip.Entries){
            if(!$item.Name -or !$item.FullName.StartsWith($prefix)){continue}
            $relative=$item.FullName.Substring($prefix.Length)
            if($relative -notmatch $allowed){continue}
            $path=[IO.Path]::GetFullPath([IO.Path]::Combine($stage,$relative))
            if(!$path.StartsWith($stage+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Invalid package path'}
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($item,$path)
        }
    }finally{$zip.Dispose()}
}
$cpuHash='C3E995CFE49B2B9F4C1586A0F1C933C767974FEBCA4AD8F7EB3B92152DC3CBEC'
$gpuHash='6FBC062DE1D05B8B7F69348C49FE71B79AB2101E74751899636BA87A96880122'
$cpu=Find-LocalPackage 'KRUS-CPU.zip'
$gpu=Find-LocalPackage 'KRUS-GPU-addon.zip'
$installed=Test-Path -LiteralPath 'data/index.json'
if($Offline -and !$installed -and !$cpu){throw 'Place KRUS-CPU.zip next to Install.cmd. For setup with your own documents see README.md.'}
if(!$installed){
    foreach($dir in 'data','inspection','runtime','models'){
        if(Test-Path -LiteralPath $dir){throw "Existing $dir folder. Use a fresh clone to avoid overwriting local files."}
    }
}
$stage=Join-Path $PSScriptRoot ('.setup-'+[guid]::NewGuid().ToString('N'))
if(!$installed){
    if(!$cpu){$cpu=Get-ReleasePackage "KRUS-CPU.zip" $cpuHash}
    Expand-LocalPackage $cpu $cpuHash 'KRUS-CPU/' '^(runtime|models|inspection|data)/'
    foreach($dir in 'runtime','models','inspection','data'){
        [IO.Directory]::Move((Join-Path $stage $dir),(Join-Path $PSScriptRoot $dir))
    }
}
if(!$CpuOnly -and !(Test-Path -LiteralPath 'runtime/llama-vulkan') -and !$gpu -and !$Offline){
    try{$gpu=Get-ReleasePackage 'KRUS-GPU-addon.zip' $gpuHash}
    catch{Write-Warning "GPU download failed. CPU is available. Run Install.cmd again for Vulkan. $_"}
}
if(!$CpuOnly -and $gpu -and !(Test-Path -LiteralPath 'runtime/llama-vulkan')){
    Expand-LocalPackage $gpu $gpuHash '' '^runtime/llama-vulkan/'
    [IO.Directory]::Move((Join-Path $stage 'runtime/llama-vulkan'),(Join-Path $PSScriptRoot 'runtime/llama-vulkan'))
    [IO.Directory]::Delete((Join-Path $stage 'runtime'))
}
if(Test-Path -LiteralPath $stage){[IO.Directory]::Delete($stage)}
[void][IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot 'reports'))
if(!(Test-Path -LiteralPath 'runtime/python/python.exe')){throw 'Missing portable Python. See README.md for manual setup.'}
& runtime/python/python.exe -B -c "import json,pathlib,sqlite3,numpy as np; root=pathlib.Path('data'); n=json.loads((root/'index.json').read_text('utf8'))['chunks']; assert n==len(np.load(root/'vectors.npy',mmap_mode='r'))==sqlite3.connect('file:data/search.sqlite?mode=ro',uri=True).execute('select count(*) from chunks').fetchone()[0]; print('Verified index:',n)"
if($LASTEXITCODE -ne 0){throw 'Index check failed'}
