$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script in a normal PowerShell window, without Run as administrator. Elevated WebView2 hosts ignore the required environment flags.'
}
. (Join-Path $PSScriptRoot 'resolve_roblox_player.ps1')
$playerPath = Resolve-XmodzRobloxPlayer
$env:XMODZ_ROBLOX_PLAYER = $playerPath
$existingPlayer = Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue
if ($existingPlayer) {
    throw 'Close the current Roblox window before running this launcher.'
}
$relayPidFile = Join-Path $PSScriptRoot 'session-relay.pid'
if (-not (Test-Path -LiteralPath $relayPidFile)) { throw 'The local preview relay is not running.' }
$relayId = [int](Get-Content -LiteralPath $relayPidFile)
$relayProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$relayId"
if (-not $relayProcess -or $relayProcess.Name -notmatch '^python.*\.exe$' -or
    ($relayProcess.CommandLine -and $relayProcess.CommandLine -notmatch 'session_currency_proxy\.py')) {
    throw 'The expected local preview relay is not running.'
}
& (Join-Path $PSScriptRoot 'launch_keylog_test.ps1') -PlayerPath $playerPath
$player = Get-Process -Name RobloxPlayerBeta -ErrorAction Stop |
    Where-Object { $_.Path -eq $playerPath } |
    Select-Object -First 1
if (-not $player) { throw 'The expected Roblox player did not start.' }
$pythonExe = (python -c 'import sys; print(sys.executable)').Trim()
$watcher = Start-Process -FilePath $pythonExe -ArgumentList @('-u','auto_game_skins.py',"$($player.Id)") -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'game-skins-watcher.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'game-skins-watcher.stderr.log') -PassThru
$watcher.Id | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'game-skins-watcher.pid')
Write-Output 'Roblox started normally with the local cosmetic preview settings. Open the Plus page.'
