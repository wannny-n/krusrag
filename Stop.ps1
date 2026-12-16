$root=$PSScriptRoot
foreach ($name in @('api','llama')) {
    $file=Join-Path $root "runtime/$name.pid"
    if (Test-Path -LiteralPath $file) {
        $processId=[int](Get-Content -LiteralPath $file)
        $process=Get-CimInstance Win32_Process -Filter "ProcessId=$processId"
        # A stale PID may have been reused. Only stop a process owned by this bundle.
        if ($process -and ($process.ExecutablePath -like "$root\*") -and ($process.Name -match 'python|llama-server')) { Stop-Process -Id $processId }
        Remove-Item -LiteralPath $file
    }
}
