param()

$ErrorActionPreference = 'Stop'
$creatorPidFile = Join-Path $PSScriptRoot 'owned-outfit-sync.pid'
if (Test-Path -LiteralPath $creatorPidFile) {
    $creatorPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $creatorPython)) { $creatorPython = (Get-Command python -ErrorAction Stop).Source }
    & $creatorPython (Join-Path $PSScriptRoot 'owned_outfit_sync.py') --stop
    if ($LASTEXITCODE -ne 0) { throw 'Creator outfit worker could not finish its graceful shutdown. Check its log before restarting.' }
}
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '"'
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $arguments -WindowStyle Hidden -Wait | Out-Null
    Write-Output 'Requested Administrator access to stop the elevated relay.'
    exit 0
}

$watcherPidFile = Join-Path $PSScriptRoot 'game-skins-watcher.pid'
if (Test-Path -LiteralPath $watcherPidFile) {
    $watcherId = 0
    [void][int]::TryParse((Get-Content -LiteralPath $watcherPidFile -Raw), [ref]$watcherId)
    $watcher = if ($watcherId -gt 0) { Get-CimInstance Win32_Process -Filter "ProcessId=$watcherId" -ErrorAction SilentlyContinue } else { $null }
    if ($watcher -and $watcher.CommandLine -match 'auto_game_skins\.py') {
        Stop-Process -Id $watcherId -Force -ErrorAction SilentlyContinue
        Write-Output 'Stopped the local game-skins watcher.'
    }
    Remove-Item -LiteralPath $watcherPidFile -Force -ErrorAction SilentlyContinue
}

$pidFile = Join-Path $PSScriptRoot 'session-relay.pid'
$relayStopped = $false
if (Test-Path -LiteralPath $pidFile) {
    $relayId = 0
    [void][int]::TryParse((Get-Content -LiteralPath $pidFile -Raw), [ref]$relayId)
    $relay = if ($relayId -gt 0) { Get-CimInstance Win32_Process -Filter "ProcessId=$relayId" -ErrorAction SilentlyContinue } else { $null }
    if ($relay -and $relay.CommandLine -match 'session_currency_proxy\.py') {
        $redirectors = Get-CimInstance Win32_Process -Filter "ParentProcessId=$relayId" -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'windows-redirector' }
        foreach ($child in $redirectors) {
            Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Stop-Process -Id $relayId -Force -ErrorAction SilentlyContinue
        $relayStopped = $true
        Write-Output 'Stopped the local relay.'
    }
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
}

$otherMitm = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match 'windows-redirector|^mitmproxy|^mitmdump' -or
    ($_.Name -match '^python' -and $_.CommandLine -match 'session_currency_proxy\.py|roblox_proxy\.py')
}
if (-not $otherMitm) {
    $driver = Get-CimInstance Win32_SystemDriver -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'WinDivert' -and $_.State -eq 'Running' }
    if ($driver -and $driver.PathName -match 'mitmproxy_windows\\WinDivert64\.sys$') {
        & sc.exe stop WinDivert | Out-Null
    }
}

$settingsPath = Join-Path $PSScriptRoot 'diagnostics\local-cosmetic-previews.json'
if (Test-Path -LiteralPath $settingsPath) {
    try {
        $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
        $settings | Add-Member -NotePropertyName robuxBalancePreview -NotePropertyValue $false -Force
        $settings | Add-Member -NotePropertyName robuxPageHtmlReplacement -NotePropertyValue $false -Force
        $settings | Add-Member -NotePropertyName plusPage -NotePropertyValue $false -Force
        $json = $settings | ConvertTo-Json -Depth 20
        [System.IO.File]::WriteAllText($settingsPath, $json, (New-Object System.Text.UTF8Encoding($false)))
    } catch {
        throw "Could not disable local page previews in $settingsPath : $($_.Exception.Message)"
    }
}

if ($relayStopped) {
    Write-Output 'Preview settings are off. Close and reopen Roblox normally to restore its original pages.'
} else {
    Write-Output 'The relay was not running. Preview settings are off; reopen Roblox normally if a preview page is still visible.'
}
