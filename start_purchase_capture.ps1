$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'resolve_roblox_player.ps1')
$playerPath = Resolve-XmodzRobloxPlayer
$env:XMODZ_ROBLOX_PLAYER = $playerPath
& (Join-Path $PSScriptRoot 'stop_currency_edit.ps1')
$pythonExe = (python -c 'import sys; print(sys.executable)').Trim()
$relay = Start-Process -FilePath $pythonExe -ArgumentList @('-u','session_currency_proxy.py','--capture-purchases','--output','diagnostics/genuine-purchases') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log') -PassThru
$relay.Id | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'session-relay.pid')
foreach ($player in Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue) {
    if ($player.Path -eq $playerPath) {
        Stop-Process -Id $player.Id -PassThru | Wait-Process
    }
}
& (Join-Path $PSScriptRoot 'launch_keylog_test.ps1') -PlayerPath $playerPath
Write-Output 'Genuine purchase capture is running. Balance and purchase responses are NOT edited.'
