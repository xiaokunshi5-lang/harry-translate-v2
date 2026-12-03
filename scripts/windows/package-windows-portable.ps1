[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [string]$OutDir = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RootDir

$TargetTriple = "x86_64-pc-windows-msvc"
if (-not $OutDir) {
    $OutDir = Join-Path $RootDir "dist"
}

function Fail-Portable { param([string]$Message) Write-Error ">> [ERROR] $Message"; exit 1 }

foreach ($rel in @(
    "pyproject.toml",
    "config\provider_catalog.json",
    "glossary_bank\00_base_emergency.json",
    "glossary_bank\01_curated_everyday.json",
    ".env.example"
)) {
    if (-not (Test-Path (Join-Path $RootDir $rel) -PathType Leaf)) {
        Fail-Portable "missing portable input: $rel"
    }
}

$PythonBin = ""
foreach ($cand in @(
    (Join-Path $RootDir ".venv-v2\Scripts\python.exe"),
    (Join-Path $RootDir ".venv\Scripts\python.exe"),
    "python"
)) {
    if ($cand -eq "python" -or (Test-Path $cand -PathType Leaf)) {
        $PythonBin = $cand
        break
    }
}

if ($CheckOnly) {
    & $PythonBin (Join-Path $RootDir "scripts\build_sidecar.py") --target $TargetTriple --check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output ">> PORTABLE-CHECK PASS"
    exit 0
}

$AppExe = Join-Path $RootDir "src-tauri\target\$TargetTriple\release\harry-translate-mac.exe"
$SidecarExe = Join-Path $RootDir "src-tauri\binaries\harry-sidecar-$TargetTriple.exe"
if (-not (Test-Path $AppExe -PathType Leaf)) {
    Fail-Portable "missing release binary: $AppExe (run package-windows.ps1 or cargo build --release first)."
}
if (-not (Test-Path $SidecarExe -PathType Leaf)) {
    & $PythonBin (Join-Path $RootDir "scripts\build_sidecar.py") --target $TargetTriple
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$Version = "0.2.1"
$PyToml = Get-Content (Join-Path $RootDir "pyproject.toml") -Raw -Encoding UTF8
if ($PyToml -match 'version\s*=\s*"([^"]+)"') {
    $Version = $Matches[1]
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$StageDir = Join-Path $RootDir ".tmp\portable-stage-$PID"
$ZipPath = Join-Path $OutDir "HARRY-Translate-v$Version-win64-portable.zip"
if (Test-Path $StageDir) { Remove-Item -Path $StageDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

try {
    Copy-Item -Path $AppExe -Destination (Join-Path $StageDir "HARRY Translate.exe") -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "binaries") | Out-Null
    Copy-Item -Path $SidecarExe -Destination (Join-Path $StageDir "binaries\harry-sidecar.exe") -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "glossary_bank") | Out-Null
    Copy-Item -Path (Join-Path $RootDir "glossary_bank\00_base_emergency.json") -Destination (Join-Path $StageDir "glossary_bank\") -Force
    Copy-Item -Path (Join-Path $RootDir "glossary_bank\01_curated_everyday.json") -Destination (Join-Path $StageDir "glossary_bank\") -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "config") | Out-Null
    Copy-Item -Path (Join-Path $RootDir "config\provider_catalog.json") -Destination (Join-Path $StageDir "config\") -Force
    Copy-Item -Path (Join-Path $RootDir ".env.example") -Destination (Join-Path $StageDir ".env.example") -Force
    [System.IO.File]::WriteAllText((Join-Path $StageDir ".harry-portable"), "portable=1`n", [System.Text.UTF8Encoding]::new($false))
    $ReadmeText = "HARRY Translate v$Version Portable (Windows x64)`r`n1. Run HARRY Translate.exe`r`n2. Configure DASHSCOPE_API_KEY in native settings.`r`n"
    [System.IO.File]::WriteAllText((Join-Path $StageDir "README-PORTABLE.txt"), $ReadmeText, [System.Text.UTF8Encoding]::new($false))

    if (Test-Path $ZipPath) { Remove-Item -Path $ZipPath -Force }
    Compress-Archive -Path (Join-Path $StageDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal
    $Hash = (Get-FileHash -Path $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Output ">> Portable ZIP: $ZipPath"
    Write-Output ">> SHA256: $Hash"
} finally {
    if (Test-Path $StageDir) { Remove-Item -Path $StageDir -Recurse -Force -ErrorAction SilentlyContinue }
}
