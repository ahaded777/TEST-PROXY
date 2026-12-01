[CmdletBinding()]
param(
    # Parent directory containing modern-decoder\src and decoder\python.
    [string]$DecoderRoot
)

$ErrorActionPreference = 'Continue'
$exitCode = 0
$oldPythonPath = $env:PYTHONPATH
$pythonPathWasSet = Test-Path Env:PYTHONPATH

try {
    Push-Location -LiteralPath $PSScriptRoot

    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        $pythonCommand = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -eq $pythonCommand) {
            [Console]::Error.WriteLine('Python was not found. Create .venv or install Python and add python.exe to PATH.')
            $exitCode = 2
        }
        else {
            $python = $pythonCommand.Source
        }
    }

    if ($exitCode -eq 0) {
        if ([string]::IsNullOrWhiteSpace($DecoderRoot)) {
            $DecoderRoot = $env:XMODZ_DECODER_ROOT
        }

        if (-not [string]::IsNullOrWhiteSpace($DecoderRoot)) {
            $resolvedRoot = Resolve-Path -LiteralPath $DecoderRoot -ErrorAction SilentlyContinue
            if ($null -ne $resolvedRoot) {
                $decoderRootPath = $resolvedRoot.Path
            }
            else {
                $decoderRootPath = $DecoderRoot
            }
        }
        else {
            $decoderRootPath = @(
                (Join-Path $PSScriptRoot 'New folder\udp-research'),
                (Join-Path $PSScriptRoot 'diagnostics\udp-research')
            ) | Where-Object {
                (Test-Path -LiteralPath (Join-Path $_ 'modern-decoder\src') -PathType Container) -and
                (Test-Path -LiteralPath (Join-Path $_ 'decoder\python') -PathType Container)
            } | Select-Object -First 1
        }

        if ([string]::IsNullOrWhiteSpace([string]$decoderRootPath)) {
            [Console]::Error.WriteLine('The two decoder source trees were not found. They are separate research sources, not pip requirements.')
            [Console]::Error.WriteLine('Expected: <decoder root>\modern-decoder\src and <decoder root>\decoder\python')
            [Console]::Error.WriteLine('Set XMODZ_DECODER_ROOT or pass -DecoderRoot with their parent directory.')
            $exitCode = 2
        }
        else {
            $modernSource = Join-Path $decoderRootPath 'modern-decoder\src'
            $decoderPython = Join-Path $decoderRootPath 'decoder\python'
            if (-not (Test-Path -LiteralPath $modernSource -PathType Container) -or
                -not (Test-Path -LiteralPath $decoderPython -PathType Container)) {
                [Console]::Error.WriteLine("Decoder root is incomplete: $decoderRootPath")
                [Console]::Error.WriteLine('Both modern-decoder\src and decoder\python must exist beneath it.')
                $exitCode = 2
            }
            else {
                $pythonPaths = [System.Collections.Generic.List[string]]::new()
                foreach ($path in @($modernSource, $decoderPython) + @($oldPythonPath -split ';')) {
                    if ([string]::IsNullOrWhiteSpace($path)) { continue }
                    if (-not $pythonPaths.Exists([System.Predicate[string]]{
                        param($existing)
                        [string]::Equals($existing, $path, [System.StringComparison]::OrdinalIgnoreCase)
                    })) {
                        $pythonPaths.Add($path)
                    }
                }
                $env:PYTHONPATH = $pythonPaths -join ';'
                Write-Host "Python: $python"
                Write-Host "Decoder sources: $decoderRootPath"
                & $python -m unittest discover -p 'test_*.py'
                $exitCode = $LASTEXITCODE
            }
        }
    }
}
finally {
    if ($pythonPathWasSet) {
        $env:PYTHONPATH = $oldPythonPath
    }
    else {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    }
    Pop-Location -ErrorAction SilentlyContinue
}

exit $exitCode
