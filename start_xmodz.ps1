param(
    [switch]$PauseOnExit
)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$entryPoint = Join-Path $projectRoot 'xmodz_desktop.py'
$virtualEnvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $entryPoint -PathType Leaf)) {
    throw "XMODZ desktop entry point was not found: $entryPoint"
}

if (Test-Path -LiteralPath $virtualEnvPython -PathType Leaf) {
    $python = $virtualEnvPython
} else {
    $pythonCommand = Get-Command 'python' -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw 'Python 3.10 or newer was not found. Install Python or create the project .venv first.'
    }
    $python = $pythonCommand.Source
}

& $python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw 'XMODZ requires Python 3.10 or newer.'
}
& $python -c 'import tkinter'
if ($LASTEXITCODE -ne 0) {
    throw 'This Python installation does not include Tkinter. Install a Python build with Tcl/Tk support.'
}

Push-Location -LiteralPath $projectRoot
try {
    & $python $entryPoint
    if ($LASTEXITCODE -ne 0) {
        throw "XMODZ exited with code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

if ($PauseOnExit -and $Host.Name -eq 'ConsoleHost') {
    Read-Host 'Press Enter to close this window' | Out-Null
}
