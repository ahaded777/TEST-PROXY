function Resolve-XmodzRobloxPlayer {
    [CmdletBinding()]
    param([string]$OverridePath = $env:XMODZ_ROBLOX_PLAYER)

    if (-not [string]::IsNullOrWhiteSpace($OverridePath)) {
        $configured = [Environment]::ExpandEnvironmentVariables($OverridePath.Trim())
        if (Test-Path -LiteralPath $configured -PathType Container) {
            $configured = Join-Path $configured 'RobloxPlayerBeta.exe'
        }
        if (-not (Test-Path -LiteralPath $configured -PathType Leaf)) {
            throw "XMODZ_ROBLOX_PLAYER does not point to an installed RobloxPlayerBeta.exe or version directory: $configured"
        }
        if ([IO.Path]::GetFileName($configured) -ine 'RobloxPlayerBeta.exe') {
            throw "Configured Roblox Player path must end in RobloxPlayerBeta.exe: $configured"
        }
        return [IO.Path]::GetFullPath($configured)
    }

    $localAppData = $env:LOCALAPPDATA
    if ([string]::IsNullOrWhiteSpace($localAppData)) {
        throw 'LOCALAPPDATA is unavailable. Set XMODZ_ROBLOX_PLAYER to the installed RobloxPlayerBeta.exe path.'
    }

    $roots = @(
        (Join-Path $localAppData 'Roblox\Versions'),
        (Join-Path $localAppData 'Fishstrap\Versions')
    )
    $candidates = foreach ($root in $roots) {
        if (Test-Path -LiteralPath $root -PathType Container) {
            foreach ($version in (Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue)) {
                $candidate = Join-Path $version.FullName 'RobloxPlayerBeta.exe'
                if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                    Get-Item -LiteralPath $candidate
                }
            }
        }
    }
    $selected = $candidates | Sort-Object -Property LastWriteTimeUtc -Descending | Select-Object -First 1
    if ($selected) { return $selected.FullName }
    throw 'Roblox Player was not found under LOCALAPPDATA\Roblox\Versions or LOCALAPPDATA\Fishstrap\Versions. Install Roblox or set XMODZ_ROBLOX_PLAYER to the intended executable.'
}
