[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$target = "x86_64-pc-windows-msvc"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "../..")).Path
$python = Join-Path $root ".venv-v2/Scripts/python.exe"
if ($env:PROCESSOR_ARCHITECTURE -ne "AMD64") {
    throw "Windows packaging requires an AMD64 host and x64 PowerShell."
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Run uv sync --frozen on Windows before building."
}

function Assert-StepSuccess([string]$Step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$Step exited with status $LASTEXITCODE."
    }
}

Push-Location -LiteralPath $root
try {
    npm.cmd --prefix frontend run build
    Assert-StepSuccess "Frontend build"
    & $python scripts/build_sidecar.py --platform windows
    Assert-StepSuccess "Windows Sidecar build"
    & $python -m scripts.smoke_windows_sidecar
    Assert-StepSuccess "Packaged Sidecar smoke"
    cargo tauri build --target $target --bundles nsis --ci --config src-tauri/tauri.windows.bundle.conf.json -- --locked
    Assert-StepSuccess "Tauri NSIS build"
} finally {
    Pop-Location
}
