param([ValidateRange(0,2000000000)][int]$Balance, [switch]$SimulatePurchases, [switch]$SimulateInventory, [switch]$CaptureGameUdp, [switch]$CaptureAvatarAssets, [switch]$LocalGameSkins, [switch]$ObserveAvatar, [switch]$RelayOnly, [string]$PlayerPath, [string]$PythonPath)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'resolve_roblox_player.ps1')
if ($ObserveAvatar -and ($LocalGameSkins -or $SimulateInventory -or $SimulatePurchases)) {
    throw 'ObserveAvatar preserves original traffic and cannot be combined with simulation or game skin editing.'
}
if ($LocalGameSkins) {
    $CaptureGameUdp = $true
    $CaptureAvatarAssets = $true
    $SimulateInventory = $true
}
if ([string]::IsNullOrWhiteSpace($PlayerPath)) { $PlayerPath = Resolve-XmodzRobloxPlayer }
else { $PlayerPath = Resolve-XmodzRobloxPlayer -OverridePath $PlayerPath }
$env:XMODZ_ROBLOX_PLAYER = $PlayerPath
$pidFile = Join-Path $PSScriptRoot 'session-relay.pid'
$watcherPidFile = Join-Path $PSScriptRoot 'game-skins-watcher.pid'
$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$pythonExe = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { (python -c 'import sys; print(sys.executable)').Trim() }
if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
    if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw "Python executable not found: $PythonPath" }
    $pythonExe = [IO.Path]::GetFullPath($PythonPath)
}

$relayArgs = @('-u','session_currency_proxy.py')
if ($ObserveAvatar) { $relayArgs += '--observe-avatar' }
else {
    $relayArgs += '--edit'
    if ($PSBoundParameters.ContainsKey('Balance')) { $relayArgs += @('--balance',"$Balance") }
}
if ($SimulatePurchases) { $relayArgs += '--simulate-purchases' }
if ($SimulateInventory) { $relayArgs += '--simulate-inventory' }
if ($CaptureGameUdp) { $relayArgs += '--capture-game-udp' }
if ($CaptureAvatarAssets) { $relayArgs += '--capture-avatar-assets' }
if ($LocalGameSkins) { $relayArgs += '--local-game-skins' }

if ($RelayOnly) {
    if (Test-Path -LiteralPath $watcherPidFile) {
        $watcherId = [int](Get-Content -LiteralPath $watcherPidFile)
        $watcherProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$watcherId"
        if ($watcherProcess.CommandLine -match 'auto_game_skins\.py') {
            Stop-Process -Id $watcherId -PassThru | Wait-Process
        }
    }
    if (Test-Path -LiteralPath $pidFile) {
        $existingId = [int](Get-Content -LiteralPath $pidFile)
        $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$existingId"
        if ($existing.CommandLine -match 'session_currency_proxy\.py') {
            Stop-Process -Id $existingId -PassThru | Wait-Process
        }
    }
    foreach ($player in Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue) {
        if ($player.Path -eq $playerPath) {
            Stop-Process -Id $player.Id -PassThru | Wait-Process
        }
    }
    $relay = Start-Process -FilePath $pythonExe -ArgumentList $relayArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log') -PassThru
    $relay.Id | Set-Content -LiteralPath $pidFile
    Write-Output "Relay started (PID $($relay.Id))."
    exit 0
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this launcher from a normal, non-Administrator PowerShell window. It elevates only the relay so Roblox WebView can inherit its local key-log settings.'
}

# Elevate only the redirect relay. Keep Roblox in the normal user session so
# its embedded WebView inherits SSLKEYLOGFILE and browser arguments.
$relayOnlyCommand = '-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -RelayOnly -PlayerPath "' + $PlayerPath + '"'
if (-not [string]::IsNullOrWhiteSpace($PythonPath)) { $relayOnlyCommand += ' -PythonPath "' + $pythonExe + '"' }
if ($PSBoundParameters.ContainsKey('Balance')) { $relayOnlyCommand += ' -Balance ' + $Balance }
if ($SimulatePurchases) { $relayOnlyCommand += ' -SimulatePurchases' }
if ($SimulateInventory) { $relayOnlyCommand += ' -SimulateInventory' }
if ($CaptureGameUdp) { $relayOnlyCommand += ' -CaptureGameUdp' }
if ($CaptureAvatarAssets) { $relayOnlyCommand += ' -CaptureAvatarAssets' }
if ($LocalGameSkins) { $relayOnlyCommand += ' -LocalGameSkins' }
if ($ObserveAvatar) { $relayOnlyCommand += ' -ObserveAvatar' }
Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $relayOnlyCommand -WorkingDirectory $PSScriptRoot -WindowStyle Hidden | Out-Null
Start-Sleep -Seconds 3

$relayId = [int](Get-Content -LiteralPath $pidFile)
$relayProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$relayId"
if (-not $relayProcess) { throw 'The elevated relay did not stay running. Check session-relay.stderr.log.' }

& (Join-Path $PSScriptRoot 'launch_keylog_test.ps1') -PlayerPath $PlayerPath
if ($LocalGameSkins) {
    $currentPlayer = Get-Process -Name RobloxPlayerBeta -ErrorAction Stop | Where-Object { $_.Path -eq $playerPath } | Select-Object -First 1
    $watcher = Start-Process -FilePath $pythonExe -ArgumentList @('-u','auto_game_skins.py',"$($currentPlayer.Id)") -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'game-skins-watcher.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'game-skins-watcher.stderr.log') -PassThru
    $watcher.Id | Set-Content -LiteralPath $watcherPidFile
}
if ($ObserveAvatar) { Write-Output "Avatar observation running (relay PID $relayId); original traffic preserved." }
else { Write-Output "Local display relay running (relay PID $relayId); see XMODZ Custom Robux Display settings for the configured amount." }
Write-Output 'Stop with: .\stop_currency_edit.ps1'
