param([string]$PlayerPath, [switch]$LobbyOnly)
$ErrorActionPreference = 'Stop'
# This entry point restores the repository's native local purchase/inventory
# simulation and (by default) in-game UDP skin synchronization.
$arguments = if ($LobbyOnly) { @{ SimulateInventory = $true } } else { @{ LocalGameSkins = $true } }
if (-not [string]::IsNullOrWhiteSpace($PlayerPath)) { $arguments.PlayerPath = $PlayerPath }
& (Join-Path $PSScriptRoot 'start_currency_edit.ps1') @arguments
