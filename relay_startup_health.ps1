function Get-XmodzRelayStartupFailure {
    param([string]$StandardOutput, [string]$StandardError)
    $tail = @()
    foreach ($path in @($StandardOutput, $StandardError)) {
        if (Test-Path -LiteralPath $path) {
            $tail += Get-Content -LiteralPath $path -Tail 40 -ErrorAction SilentlyContinue
        }
    }
    return $tail | Where-Object {
        $_ -match 'redirect daemon exited prematurely|failed to propagate interception config|Cannot spawn more than one local redirector|Error starting proxy server'
    } | Select-Object -First 1
}

function Assert-XmodzRelayStarted {
    param([int]$RelayProcessId, [string]$StandardOutput, [string]$StandardError, [double]$TimeoutSeconds = 10)
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $healthyObservations = 0
    do {
        $failure = Get-XmodzRelayStartupFailure -StandardOutput $StandardOutput -StandardError $StandardError
        if ($failure) {
            $driver = Get-CimInstance Win32_SystemDriver -Filter "Name='WinDivert'" -ErrorAction SilentlyContinue
            if ($driver -and $driver.ExitCode -eq 226) {
                throw 'Windows security blocked the WinDivert driver (error 226). The local relay is unavailable; Roblox was not launched for this failed attempt.'
            }
            throw "Local relay startup failed: $failure"
        }
        $processes = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
        if (-not ($processes | Where-Object { $_.ProcessId -eq $RelayProcessId })) {
            throw 'The local relay process exited during startup.'
        }
        $descendants = @($RelayProcessId)
        do {
            $children = @($processes | Where-Object { $_.ParentProcessId -in $descendants -and $_.ProcessId -notin $descendants })
            $descendants += @($children | ForEach-Object { $_.ProcessId })
        } while ($children.Count -gt 0)
        $redirector = $processes | Where-Object { $_.ProcessId -in $descendants -and $_.Name -eq 'windows-redirector.exe' }
        if ($redirector) { $healthyObservations++ } else { $healthyObservations = 0 }
        if ($healthyObservations -ge 2) { return }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'The local redirector did not become ready. Check session-relay.stderr.log.'
}
