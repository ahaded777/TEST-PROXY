param([string]$PlayerPath)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'resolve_roblox_player.ps1')
if ([string]::IsNullOrWhiteSpace($PlayerPath)) { $PlayerPath = Resolve-XmodzRobloxPlayer }
else { $PlayerPath = Resolve-XmodzRobloxPlayer -OverridePath $PlayerPath }
$env:XMODZ_ROBLOX_PLAYER = $PlayerPath
$versionDir = Split-Path -Parent $PlayerPath
$keyPath = Join-Path $PSScriptRoot 'diagnostics\roblox-tls.keys'
New-Item -ItemType Directory -Path (Split-Path $keyPath) -Force | Out-Null
$info = New-Object Diagnostics.ProcessStartInfo
$info.FileName = $PlayerPath
$info.Arguments = '--app'
$info.WorkingDirectory = $versionDir
$info.UseShellExecute = $false
$info.EnvironmentVariables['SSLKEYLOGFILE'] = $keyPath
$previewSettings = Join-Path $PSScriptRoot 'diagnostics\local-cosmetic-previews.json'
if (Test-Path -LiteralPath $previewSettings) {
    $previewEnabled = (Get-Content -LiteralPath $previewSettings -Raw | ConvertFrom-Json).plusPage
    $robuxBalanceEnabled = (Get-Content -LiteralPath $previewSettings -Raw | ConvertFrom-Json).robuxBalancePreview
    if ($previewEnabled -or $robuxBalanceEnabled) {
        $existingArguments = $info.EnvironmentVariables['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS']
        $previewArguments = '--disable-quic --ssl-key-log-file="' + $keyPath + '"'
        $info.EnvironmentVariables['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = ($existingArguments + ' ' + $previewArguments).Trim()
    }
}
$player = [Diagnostics.Process]::Start($info)
if ($player.WaitForExit(7000)) {
    Write-Output "Roblox exited with code $($player.ExitCode)."
} else {
    Write-Output "Roblox is running (PID $($player.Id))."
}
if (Test-Path -LiteralPath $keyPath) {
    $labels = Get-Content -LiteralPath $keyPath | Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { ($_ -split ' ')[0] } | Group-Object | Select-Object Name,Count
    Write-Output 'Session-key labels only (key values are not displayed):'
    $labels | Format-Table
} else {
    Write-Output 'No session-key file emitted yet.'
}
