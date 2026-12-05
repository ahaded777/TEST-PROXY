param([ValidateRange(0,2000000000)][int]$Balance, [switch]$SimulatePurchases, [switch]$SimulateInventory, [switch]$CaptureGameUdp, [switch]$CaptureAvatarAssets, [switch]$LocalGameSkins, [switch]$AllowServerBodyFallback, [ValidateSet('isolated-new-instances','none')][string]$ClothingMode = 'isolated-new-instances', [ValidateSet('r15-0749','none')][string]$BodyMode = 'r15-0749', [switch]$ObserveAvatar, [switch]$RelayOnly, [string]$PlayerPath, [string]$PythonPath)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'resolve_roblox_player.ps1')
. (Join-Path $PSScriptRoot 'relay_startup_health.ps1')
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
        $watcherId = 0
        [void][int]::TryParse((Get-Content -LiteralPath $watcherPidFile -Raw -ErrorAction SilentlyContinue), [ref]$watcherId)
        $watcherProcess = if ($watcherId -gt 0) { Get-CimInstance Win32_Process -Filter "ProcessId=$watcherId" -ErrorAction SilentlyContinue } else { $null }
        if ($watcherProcess -and $watcherProcess.CommandLine -match 'auto_game_skins\.py') {
            Stop-Process -Id $watcherId -PassThru -ErrorAction SilentlyContinue | Wait-Process -ErrorAction SilentlyContinue
        }
    }
    if (Test-Path -LiteralPath $pidFile) {
        $existingId = 0
        [void][int]::TryParse((Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue), [ref]$existingId)
        $existing = if ($existingId -gt 0) { Get-CimInstance Win32_Process -Filter "ProcessId=$existingId" -ErrorAction SilentlyContinue } else { $null }
        if ($existing -and $existing.CommandLine -match 'session_currency_proxy\.py') {
            foreach ($child in Get-CimInstance Win32_Process -Filter "ParentProcessId=$existingId" -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'windows-redirector' }) {
                Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue
            }
            Stop-Process -Id $existingId -PassThru -ErrorAction SilentlyContinue | Wait-Process -ErrorAction SilentlyContinue
        }
    }
    foreach ($orphan in Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue) {
        if ($orphan.CommandLine -match 'session_currency_proxy\.py' -or $orphan.CommandLine -match 'auto_game_skins\.py') {
            foreach ($child in Get-CimInstance Win32_Process -Filter "ParentProcessId=$($orphan.ProcessId)" -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'windows-redirector' }) {
                Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue
            }
            Stop-Process -Id $orphan.ProcessId -PassThru -ErrorAction SilentlyContinue | Wait-Process -ErrorAction SilentlyContinue
        }
    }
    foreach ($player in Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue) {
        if ($player.Path -eq $playerPath) {
            Stop-Process -Id $player.Id -PassThru | Wait-Process
        }
    }
    if ($LocalGameSkins) {
        Push-Location -LiteralPath $PSScriptRoot
        try {
            & $pythonExe -c @'
from atomic_game_plan import publish
from xmodz_paths import diagnostics_root
root = diagnostics_root()
publish(root / 'game-skin-plan.json', {'enabled': False, 'reason': 'waiting_for_new_player_session'})
publish(root / 'game-skin-status.json', {'phase': 'waiting_for_new_player_session', 'sent': False, 'appearance_verified': False})
publish(root / 'live-accessory-status.json', {'phase': 'waiting_for_new_player_session', 'memory_written': False, 'full_outfit_visually_verified': False})
'@
            if ($LASTEXITCODE -ne 0) { throw 'Could not clear the previous game session plan before restart.' }
        } finally { Pop-Location }
    }
    $relay = Start-Process -FilePath $pythonExe -ArgumentList $relayArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log') -PassThru
    $relay.Id | Set-Content -LiteralPath $pidFile
    try {
        Assert-XmodzRelayStarted -RelayProcessId $relay.Id -StandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -StandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log')
    } catch {
        # This branch owns the newly started relay. Stop its Python worker too;
        # a surviving wrapper alone previously made a failed launch look ready.
        $owned = @($relay.Id)
        $processes = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
        do {
            $children = @($processes | Where-Object { $_.ParentProcessId -in $owned -and $_.ProcessId -notin $owned })
            $owned += @($children | ForEach-Object { $_.ProcessId })
        } while ($children.Count -gt 0)
        [array]::Reverse($owned)
        foreach ($processId in $owned) { Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue }
        Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
        throw
    }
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
$relayLauncher = Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $relayOnlyCommand -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
# Wait for the setup shell only. Start-Process -Wait also waits for its
# long-running relay child and prevents the key-logging Player from launching.
if (-not $relayLauncher.WaitForExit(30000)) {
    throw 'Relay setup did not finish within 30 seconds. Check session-relay.stderr.log.'
}
if ($relayLauncher.ExitCode -ne 0) {
    throw "Relay setup failed with exit code $($relayLauncher.ExitCode). Check session-relay.stderr.log."
}
Start-Sleep -Seconds 1

$relayId = [int](Get-Content -LiteralPath $pidFile)
$relayProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$relayId"
if (-not $relayProcess) { throw 'The elevated relay did not stay running. Check session-relay.stderr.log.' }
Assert-XmodzRelayStarted -RelayProcessId $relayId -StandardOutput (Join-Path $PSScriptRoot 'session-relay.stdout.log') -StandardError (Join-Path $PSScriptRoot 'session-relay.stderr.log')

& (Join-Path $PSScriptRoot 'launch_keylog_test.ps1') -PlayerPath $PlayerPath
# The optional creator integration is independent of experimental packet skins.
# No configured target means this call is a no-op; the lobby relay stays intact.
$creatorArgs = @('sync-if-configured')
if ($SimulateInventory) { $creatorArgs += '--simulate-inventory' }
if ($SimulatePurchases) { $creatorArgs += '--simulate-purchases' }
if ($LocalGameSkins) { $creatorArgs += '--local-game-skins' }
& $pythonExe (Join-Path $PSScriptRoot 'roblox_launcher.py') @creatorArgs
if ($LASTEXITCODE -ne 0) { Write-Warning 'Configured creator outfit sync did not start; the lobby relay is still running.' }
if ($LocalGameSkins) {
    $currentPlayer = $null
    for ($i = 0; $i -lt 10; $i++) {
        $currentPlayer = Get-Process -Name RobloxPlayerBeta -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $playerPath } | Sort-Object StartTime -Descending | Select-Object -First 1
        if ($currentPlayer) { break }
        Start-Sleep -Milliseconds 200
    }
    if (-not $currentPlayer) { throw 'Roblox Player exited before the game-skins watcher could attach.' }
    $watcherArgs = @('-u','auto_game_skins.py',"$($currentPlayer.Id)",'--player-path',$playerPath)
    if ($AllowServerBodyFallback) { $watcherArgs += '--allow-server-body-fallback' }
    if ($BodyMode -ne 'none' -and -not [string]::IsNullOrWhiteSpace($BodyMode)) { $watcherArgs += @('--body-mode',$BodyMode) }
    if ($ClothingMode -ne 'none' -and -not [string]::IsNullOrWhiteSpace($ClothingMode)) { $watcherArgs += @('--clothing-mode',$ClothingMode) }
    $watcher = Start-Process -FilePath $pythonExe -ArgumentList $watcherArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'game-skins-watcher.stdout.log') -RedirectStandardError (Join-Path $PSScriptRoot 'game-skins-watcher.stderr.log') -PassThru
    $watcher.Id | Set-Content -LiteralPath $watcherPidFile
}
if ($ObserveAvatar) { Write-Output "Avatar observation running (relay PID $relayId); original traffic preserved." }
else { Write-Output "Local display relay running (relay PID $relayId); see XMODZ Custom Robux Display settings for the configured amount." }
Write-Output 'Stop with: .\stop_currency_edit.ps1'
