param([string]$PlayerPath)
$ErrorActionPreference = 'Stop'
# This entry point restores the repository's native local purchase/inventory
# simulation. The ordinary currency launcher remains display-only.
$arguments = @{ SimulateInventory = $true }
if (-not [string]::IsNullOrWhiteSpace($PlayerPath)) { $arguments.PlayerPath = $PlayerPath }
& (Join-Path $PSScriptRoot 'start_currency_edit.ps1') @arguments
