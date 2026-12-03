[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RootDir

$TargetTriple = "x86_64-pc-windows-msvc"
$Thumbprint = if ($env:WINDOWS_SIGN_THUMBPRINT) { $env:WINDOWS_SIGN_THUMBPRINT.Trim() } else { "" }
$TimestampUrl = if ($env:WINDOWS_SIGN_TIMESTAMP_URL) { $env:WINDOWS_SIGN_TIMESTAMP_URL.Trim() } else { "http://timestamp.digicert.com" }
$ProjectedMode = if ($Thumbprint) { "authenticode_signed" } else { "unsigned_local" }

function Write-Log { param([string]$Message) Write-Output ">> $Message" }
function Fail-Package { param([string]$Message) Write-Error ">> [ERROR] $Message"; exit 1 }

foreach ($rel in @(
    "rust-toolchain.toml",
    "src-tauri\Cargo.toml",
    "src-tauri\tauri.conf.json",
    "src-tauri\tauri.windows.conf.json",
    "src-tauri\icons\icon.ico",
    "frontend\package.json"
)) {
    if (-not (Test-Path (Join-Path $RootDir $rel) -PathType Leaf)) {
        Fail-Package "missing packaging input: $rel"
    }
}

Write-Log "projected signature mode: $ProjectedMode"
if (-not $Thumbprint) {
    Write-Log "no WINDOWS_SIGN_THUMBPRINT supplied; build remains reproducible as unsigned_local (SmartScreen may prompt on cold download)."
}

$PythonBin = ""
foreach ($cand in @(
    (Join-Path $RootDir ".venv-v2\Scripts\python.exe"),
    (Join-Path $RootDir ".venv\Scripts\python.exe"),
    "python"
)) {
    if ($cand -eq "python" -or (Test-Path $cand -PathType Leaf)) {
        & $cand -c "import PyInstaller" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $PythonBin = $cand
            break
        }
    }
}

if ($CheckOnly -or $DryRun) {
    $PyCheck = if ($PythonBin) { $PythonBin } else { "python" }
    & $PyCheck (Join-Path $RootDir "scripts\build_sidecar.py") --target $TargetTriple --check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Log "DRY_RUN: would run npm --prefix frontend run typecheck && npm --prefix frontend run build"
    Write-Log "DRY_RUN: would build harry-sidecar-$TargetTriple.exe and tauri build --target $TargetTriple --config tauri.windows.conf.json"
    exit 0
}

if (-not $PythonBin) {
    Fail-Package "install PyInstaller in .venv-v2 (.venv-v2\Scripts\python.exe -m pip install pyinstaller)."
}

$NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
if (-not $NpmCmd) { Fail-Package "npm was not found." }

# The sidecar embeds frontend/dist when it exists, so build the web bundle
# before PyInstaller. A clean checkout has no dist directory.
& $NpmCmd.Source --prefix (Join-Path $RootDir "frontend") run typecheck
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $NpmCmd.Source --prefix (Join-Path $RootDir "frontend") run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$SidecarExe = Join-Path $RootDir "src-tauri\binaries\harry-sidecar-$TargetTriple.exe"
& $PythonBin (Join-Path $RootDir "scripts\build_sidecar.py") --target $TargetTriple
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($Thumbprint) {
    $signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if (-not $signtool) { Fail-Package "WINDOWS_SIGN_THUMBPRINT set but signtool.exe was not found in PATH." }
    & $signtool.Source sign /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $SidecarExe
    if ($LASTEXITCODE -ne 0) { Fail-Package "signtool failed for sidecar." }
}

Push-Location (Join-Path $RootDir "src-tauri")
try {
    $TauriCmd = Get-Command tauri -ErrorAction SilentlyContinue
    if (-not $TauriCmd) {
        Fail-Package "tauri CLI was not found. Install @tauri-apps/cli@2.9.4."
    }
    & $TauriCmd.Source build --target $TargetTriple --config tauri.windows.conf.json
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$NsisDir = Join-Path $RootDir "src-tauri\target\$TargetTriple\release\bundle\nsis"
$Installer = Get-ChildItem -Path $NsisDir -Filter "*.exe" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $Installer) { Fail-Package "Tauri did not produce an NSIS installer under $NsisDir." }

if ($Thumbprint) {
    $signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
    & $signtool.Source sign /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $Installer.FullName
    if ($LASTEXITCODE -ne 0) { Fail-Package "signtool failed for NSIS installer." }
}

$Hash = (Get-FileHash -Path $Installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Log "NSIS Installer: $($Installer.FullName)"
Write-Log "SHA256: $Hash"

& $PythonBin (Join-Path $RootDir "scripts\verify_package_smoke.py") --target $TargetTriple --lifecycle --binary $SidecarExe
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Log "package build complete (mode: $ProjectedMode)"
