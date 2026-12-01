$ErrorActionPreference = 'Stop'
$watcherPidFile = Join-Path $PSScriptRoot 'game-skins-watcher.pid'
if (Test-Path -LiteralPath $watcherPidFile) {
    $watcherId = [int](Get-Content -LiteralPath $watcherPidFile)
    $watcher = Get-CimInstance Win32_Process -Filter "ProcessId=$watcherId"
    if ($watcher.CommandLine -match 'auto_game_skins\.py') {
        Stop-Process -Id $watcherId -PassThru | Wait-Process
    }
}
$pidFile = Join-Path $PSScriptRoot 'session-relay.pid'
if (Test-Path -LiteralPath $pidFile) {
    $relayId = [int](Get-Content -LiteralPath $pidFile)
    $relay = Get-CimInstance Win32_Process -Filter "ProcessId=$relayId"
    if ($relay.CommandLine -match 'session_currency_proxy\.py') {
        Stop-Process -Id $relayId -PassThru | Wait-Process
        Write-Output 'Stopped local currency editing. Reopen Roblox normally to restore its display.'
    } else {
        Write-Output 'The currency relay is not running.'
    }
}
