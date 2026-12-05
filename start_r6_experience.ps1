param(
    [ValidateSet('local', 'observed')][string]$Source = 'local',
    [string]$OutputPath = 'diagnostics\studio-body-tests\R6LiveExperience.rbxlx',
    [switch]$OpenInStudio,
    [switch]$AllowControlledExperience
)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$venvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
$pythonExe = if (Test-Path -LiteralPath $venvPython -PathType Leaf) { $venvPython } else { 'python' }

$resolvedOutput = if ([IO.Path]::IsPathRooted($OutputPath)) { $OutputPath } else { Join-Path $projectRoot $OutputPath }
$argsList = @(
    (Join-Path $projectRoot 'r6_avatar_builder.py'),
    '--source', $Source,
    '--export-place', $resolvedOutput
)
if ($AllowControlledExperience) {
    $argsList += '--allow-controlled-experience'
}

& $pythonExe @argsList
if ($LASTEXITCODE -ne 0) {
    throw "R6 builder failed with exit code $LASTEXITCODE"
}

if ($OpenInStudio) {
    $studio = Get-ChildItem "$env:LOCALAPPDATA\Roblox\Versions" -Filter RobloxStudioBeta.exe -Recurse -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTimeUtc -Descending |
        Select-Object -First 1
    if (-not $studio) {
        throw 'RobloxStudioBeta.exe was not found under LOCALAPPDATA\Roblox\Versions.'
    }
    Start-Process -FilePath $studio.FullName -ArgumentList "`"$resolvedOutput`""
    Write-Output "Opened R6 test experience in Studio: $resolvedOutput (press F5 to Play as your R6 character, or F8 to Run NPC check)."
} else {
    Write-Output "Exported playable R6 Studio experience: $resolvedOutput"
    Write-Output "To launch in Studio, run: .\start_r6_experience.ps1 -OpenInStudio"
}
