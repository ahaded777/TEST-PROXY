param([int]$Balance = 67676767, [switch]$SimulatePurchases, [switch]$SimulateInventory, [switch]$CaptureGameUdp, [switch]$CaptureAvatarAssets, [switch]$LocalGameSkins, [switch]$ObserveAvatar)
$ErrorActionPreference = 'Stop'
if ($ObserveAvatar -and ($LocalGameSkins -or $SimulateInventory -or $SimulatePurchases)) {
    throw 'ObserveAvatar preserves original traffic and cannot be combined with simulation or game skin editing.'
}
if ($LocalGameSkins) {
    $CaptureGameUdp = $true
    $CaptureAvatarAssets = $true
    $SimulateInventory = $true
}
$versionDir = 'C:\Users\User\AppData\Local\Fishstrap\Versions\version-2c6fd5e09aaf4cfa'
$pidFile = Join-Path $PSScriptRoot 'session-relay.pid'
$watcherPidFile = Join-Path $PSScriptRoot 'game-skins-watcher.pid'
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
$pythonExe = (python -c 'import sys; print(sys.executable)').Trim()
$relayArgs = @('-u','session_currency_proxy.py')
if ($ObserveAvatar) { $relayArgs += '--observe-avatar' }
else { $relayArgs += @('--edit','--balance',"$Balance") }
if ($SimulatePurchases) { $relayArgs += '--simulate-purchases' }
if ($SimulateInventory) { $relayArgs += '--simulate-inventory' }
if ($CaptureGameUdp) { $relayArgs += '--capture-game-udp' }
if ($CaptureAvatarAssets) { $relayArgs += '--capture-avatar-assets' }
if ($LocalGameSkins) { $relayArgs += '--local-game-skins' }
$relay = Start-Process -FilePath $pythonExe -ArgumentList $relayArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log') -PassThru
$relay.Id | Set-Content -LiteralPath $pidFile
foreach ($player in Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue) {
    if ($player.Path -eq (Join-Path $versionDir 'RobloxPlayerBeta.exe')) {
        Stop-Process -Id $player.Id -PassThru | Wait-Process
    }
}
& (Join-Path $PSScriptRoot 'launch_keylog_test.ps1')
if ($LocalGameSkins) {
    $currentPlayer = Get-Process -Name RobloxPlayerBeta -ErrorAction Stop | Where-Object { $_.Path -eq (Join-Path $versionDir 'RobloxPlayerBeta.exe') } | Select-Object -First 1
    $watcher = Start-Process -FilePath $pythonExe -ArgumentList @('-u','auto_game_skins.py',"$($currentPlayer.Id)") -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'game-skins-watcher.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'game-skins-watcher.stderr.log') -PassThru
    $watcher.Id | Set-Content -LiteralPath $watcherPidFile
}
if ($ObserveAvatar) { Write-Output "Avatar observation running (relay PID $($relay.Id)); original traffic preserved." }
else { Write-Output "Local currency editor running (relay PID $($relay.Id), display balance $Balance)." }
Write-Output 'Stop with: .\stop_currency_edit.ps1'
