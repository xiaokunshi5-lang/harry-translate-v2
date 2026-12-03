[CmdletBinding()]
param(
    [switch]$Desktop,
    [switch]$Legacy,
    [switch]$CheckOnly,
    [switch]$NoOpenSettings,
    [int]$Port = $(if ($env:PORT -match '^\d+$') { [int]$env:PORT } else { 8000 })
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RootDir

$VenvDir = Join-Path $RootDir ".venv-v2"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$AgentsDir = Join-Path $RootDir ".agents"
$RuntimePortFile = Join-Path $AgentsDir "runtime_port"
$RuntimeStateFile = Join-Path $AgentsDir "runtime_state.json"
$LaunchLockDir = Join-Path $AgentsDir "launch.lock"
$UvLockHashFile = Join-Path $AgentsDir ".venv-v2.lockhash"
$CargoFingerprintFile = Join-Path $AgentsDir "cargo-build.fingerprint"

$Script:ServerProc = $null
$Script:ServerOwned = $false
$Script:ActivePort = 0
$Script:ReusedBackend = $false
$Script:ReusedPid = 0
$Script:LockOwned = $false

if ($NoOpenSettings) {
    $env:HARRY_NO_OPEN_SETTINGS = "1"
}

function Write-Log {
    param([string]$Message)
    Write-Output ">> $Message"
}

function Fail-Bootstrap {
    param([string]$Message)
    Write-Error ">> [错误] $Message"
    exit 1
}

function Write-Utf8NoBom {
    param([string]$Path, [string]$Content)
    $parent = Split-Path -Parent $Path
    if ($parent) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    $temp = "$Path.tmp.$PID"
    [System.IO.File]::WriteAllText($temp, $Content, [System.Text.UTF8Encoding]::new($false))
    Move-Item -Path $temp -Destination $Path -Force
}

function Read-Utf8Text {
    param([string]$Path)
    return [System.IO.File]::ReadAllText($Path, [System.Text.UTF8Encoding]::new($true))
}

function Test-PortRange {
    if ($Port -lt 0 -or $Port -gt 65535) {
        Fail-Bootstrap "PORT 必须是 0-65535 的整数。"
    }
}

function Initialize-LocalFiles {
    New-Item -ItemType Directory -Force -Path $AgentsDir | Out-Null
    $envPath = Join-Path $RootDir ".env"
    $envTxtPath = Join-Path $RootDir ".env.txt"
    $envExamplePath = Join-Path $RootDir ".env.example"

    if (-not (Test-Path $envPath -PathType Leaf)) {
        if (Test-Path $envTxtPath -PathType Leaf) {
            $raw = Read-Utf8Text $envTxtPath
            Write-Utf8NoBom -Path $envPath -Content $raw
            Write-Log "已将 .env.txt 迁移为无 BOM 的 .env。"
        } elseif (Test-Path $envExamplePath -PathType Leaf) {
            $raw = Read-Utf8Text $envExamplePath
            Write-Utf8NoBom -Path $envPath -Content $raw
            Write-Log "已从 .env.example 创建 .env；请按需填写本地密钥。"
        } else {
            Fail-Bootstrap "缺少 .env 和 .env.example，无法初始化本地配置。"
        }
    }
}

function Get-LockHash {
    $uvLock = Join-Path $RootDir "uv.lock"
    $pyproject = Join-Path $RootDir "pyproject.toml"
    if (-not (Test-Path $uvLock -PathType Leaf)) { Fail-Bootstrap "缺少 uv.lock。" }
    if (-not (Test-Path $pyproject -PathType Leaf)) { Fail-Bootstrap "缺少 pyproject.toml。" }
    $uvHash = (Get-FileHash -Path $uvLock -Algorithm SHA256).Hash.ToLowerInvariant()
    $pyHash = (Get-FileHash -Path $pyproject -Algorithm SHA256).Hash.ToLowerInvariant()
    $payload = "uv.lock`n$uvHash`npyproject.toml`n$pyHash`n"
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)) -replace "-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Test-Python312 {
    param([string]$PythonBin)
    & $PythonBin -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Fail-Bootstrap "V2 运行时必须是 Python 3.12；不会改动 V1 的 .venv。"
    }
}

function Find-Python312 {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            return @("py", "-3.12")
        }
    }
    foreach ($candidate in @("python3.12", "python")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) {
            & $cmd.Source -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) {
                return @($cmd.Source)
            }
        }
    }
    return $null
}

function Sync-Runtime {
    $reqLock = Join-Path $RootDir "requirements.lock"
    if (-not (Test-Path $reqLock -PathType Leaf)) { Fail-Bootstrap "缺少 requirements.lock。" }

    if ($env:HARRY_BOOTSTRAP_SKIP_SYNC -eq "1") {
        Write-Log "诊断模式：已跳过 uv/venv 依赖同步。"
        if (Test-Path $VenvPython -PathType Leaf) {
            Test-Python312 $VenvPython
        }
        return
    }

    $desiredHash = Get-LockHash
    $existingHash = ""
    if (Test-Path $UvLockHashFile -PathType Leaf) {
        $existingHash = (Get-Content $UvLockHashFile -Raw -Encoding UTF8).Trim()
    }
    if ((Test-Path $VenvPython -PathType Leaf) -and ($existingHash -eq $desiredHash)) {
        Test-Python312 $VenvPython
        & $VenvPython -c "import sounddevice" 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Log "依赖指纹未变化，跳过 uv sync。"
            return
        }
    }

    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        Write-Log "检测到 uv，正在同步 Python 3.12 的 .venv-v2 环境..."
        $env:UV_PROJECT_ENVIRONMENT = ".venv-v2"
        & $uvCmd.Source sync --frozen --python 3.12
        if ($LASTEXITCODE -ne 0) { Fail-Bootstrap "uv sync --frozen 失败。" }
    } else {
        $pyCmd = Find-Python312
        if (-not $pyCmd) {
            Fail-Bootstrap "未检测到 uv 或 Python 3.12；请先安装 uv 或 Python 3.12 后重试。"
        }
        if (-not (Test-Path $VenvPython -PathType Leaf)) {
            Write-Log "未检测到 uv，正在使用 Python 3.12 创建 .venv-v2..."
            if ($pyCmd.Count -gt 1) {
                & $pyCmd[0] $pyCmd[1] -m venv $VenvDir
            } else {
                & $pyCmd[0] -m venv $VenvDir
            }
            if ($LASTEXITCODE -ne 0) { Fail-Bootstrap "创建 .venv-v2 失败。" }
        }
        Test-Python312 $VenvPython
        Write-Log "正在按 requirements.lock 安装固定依赖..."
        $installed = $false
        foreach ($indexUrl in @(
            "https://pypi.org/simple",
            "https://mirrors.aliyun.com/pypi/simple",
            "https://pypi.tuna.tsinghua.edu.cn/simple"
        )) {
            & $VenvPython -m pip install --disable-pip-version-check --no-input --require-hashes --index-url $indexUrl -r $reqLock
            if ($LASTEXITCODE -eq 0) {
                $installed = $true
                break
            }
            Write-Log "当前镜像安装失败，将尝试下一个来源：$indexUrl"
        }
        if (-not $installed) {
            Fail-Bootstrap "官方源、阿里云镜像和清华镜像均无法安装锁定依赖。"
        }
    }

    if (-not (Test-Path $VenvPython -PathType Leaf)) { Fail-Bootstrap ".venv-v2 中缺少 python.exe。" }
    Test-Python312 $VenvPython
    & $VenvPython -c "import sounddevice" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Fail-Bootstrap "sounddevice 未能正常导入，请检查 Windows 音频运行时与依赖。"
    }
    Write-Utf8NoBom -Path $UvLockHashFile -Content "$desiredHash`n"
}

function Acquire-LaunchLock {
    $deadline = (Get-Date).AddSeconds(10)
    New-Item -ItemType Directory -Force -Path $AgentsDir | Out-Null
    while ($true) {
        try {
            New-Item -ItemType Directory -Path $LaunchLockDir -ErrorAction Stop | Out-Null
            break
        } catch {
            $ownerPidFile = Join-Path $LaunchLockDir "pid"
            $ownerPid = 0
            if (Test-Path $ownerPidFile -PathType Leaf) {
                [void][int]::TryParse((Get-Content $ownerPidFile -Raw -ErrorAction SilentlyContinue).Trim(), [ref]$ownerPid)
            }
            $alive = $false
            if ($ownerPid -gt 0) {
                $alive = [bool](Get-Process -Id $ownerPid -ErrorAction SilentlyContinue)
            }
            $age = ((Get-Date) - (Get-Item $LaunchLockDir -ErrorAction SilentlyContinue).LastWriteTime).TotalSeconds
            if ((-not $alive -and $ownerPid -gt 0) -or ($ownerPid -eq 0 -and $age -ge 10)) {
                $stale = "$LaunchLockDir.stale.$PID"
                try {
                    Move-Item -Path $LaunchLockDir -Destination $stale -Force -ErrorAction Stop
                    Remove-Item -Path $stale -Recurse -Force -ErrorAction SilentlyContinue
                    continue
                } catch {}
            }
            if ((Get-Date) -ge $deadline) {
                Fail-Bootstrap "等待其他启动实例超过 10 秒；未修改共享运行态。"
            }
            Start-Sleep -Milliseconds 100
        }
    }
    $Script:LockOwned = $true
    Write-Utf8NoBom -Path (Join-Path $LaunchLockDir "pid") -Content "$PID`n"
    Write-Utf8NoBom -Path (Join-Path $LaunchLockDir "started_at") -Content "$([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())`n"
}

function Release-LaunchLock {
    if ($Script:LockOwned) {
        $ownerPidFile = Join-Path $LaunchLockDir "pid"
        $owner = ""
        if (Test-Path $ownerPidFile -PathType Leaf) {
            $owner = (Get-Content $ownerPidFile -Raw -ErrorAction SilentlyContinue).Trim()
        }
        if ([string]::IsNullOrEmpty($owner) -or $owner -eq "$PID") {
            Remove-Item -Path $LaunchLockDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        $Script:LockOwned = $false
    }
}

function Get-FrontendFingerprint {
    $dist = Join-Path $RootDir "frontend\dist"
    if (-not (Test-Path $VenvPython -PathType Leaf)) {
        return "missing"
    }
    $fp = & $VenvPython -c "import sys; from pathlib import Path; from app.main import frontend_fingerprint; print(frontend_fingerprint(Path(sys.argv[1])))" $dist 2>$null
    if ($LASTEXITCODE -eq 0 -and $fp) {
        return $fp.Trim()
    }
    return "missing"
}

function Get-HealthIdentity {
    param([int]$TargetPort)
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:${TargetPort}/api/health?fast=1" -TimeoutSec 2 -Method Get
    } catch {
        return $null
    }
}

function Test-HealthCurrent {
    param(
        [int]$TargetPort,
        [int]$ExpectedPid = 0,
        [string]$ExpectedFingerprint = ""
    )
    $health = Get-HealthIdentity $TargetPort
    if (-not $health) { return $false }
    if ($health.service -ne "harry-translate-v2") { return $false }
    if (([System.IO.Path]::GetFullPath($health.project_root)).TrimEnd('\') -ne ([System.IO.Path]::GetFullPath($RootDir)).TrimEnd('\')) { return $false }
    if ([int]$health.port -ne $TargetPort) { return $false }
    if ($ExpectedFingerprint -and $health.frontend_fingerprint -ne $ExpectedFingerprint) { return $false }
    if ($ExpectedPid -gt 0 -and [int]$health.pid -ne $ExpectedPid) { return $false }
    return $true
}

function Find-ReusableBackend {
    if (-not (Test-Path $RuntimeStateFile -PathType Leaf)) { return $false }
    try {
        $state = (Read-Utf8Text $RuntimeStateFile) | ConvertFrom-Json
    } catch {
        return $false
    }
    if ($state.service -ne "harry-translate-v2") { return $false }
    $statePid = [int]($state.pid)
    $statePort = [int]($state.port)
    if ($statePid -le 0 -or $statePort -le 0) { return $false }
    if (-not (Get-Process -Id $statePid -ErrorAction SilentlyContinue)) { return $false }
    $fp = Get-FrontendFingerprint
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        if (Test-HealthCurrent -TargetPort $statePort -ExpectedPid $statePid -ExpectedFingerprint $fp) {
            $Script:ActivePort = $statePort
            $Script:ReusedPid = $statePid
            $Script:ReusedBackend = $true
            return $true
        }
        Start-Sleep -Milliseconds 100
    }
    return $false
}

function Stop-VerifiedProjectProcesses {
    $processes = @()
    try {
        $processes = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue
    } catch {
        $processes = @()
    }
    foreach ($proc in $processes) {
        $cmdLine = [string]$proc.CommandLine
        if (-not $cmdLine) { continue }
        $procId = [int]$proc.ProcessId
        if ($procId -le 1 -or $procId -eq $PID) { continue }
        if ($cmdLine.Contains($RootDir) -and ($cmdLine -like "*legacy\v1\server.py*" -or $cmdLine -like "*legacy/v1/server.py*")) {
            Write-Log "停止旧版 V1 进程 PID ${procId}..."
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        }
    }
    if (Test-Path $RuntimeStateFile -PathType Leaf) {
        try {
            $state = (Read-Utf8Text $RuntimeStateFile) | ConvertFrom-Json
            $statePid = [int]$state.pid
            $statePort = [int]$state.port
            if ($statePid -gt 0 -and -not (Get-Process -Id $statePid -ErrorAction SilentlyContinue)) {
                Remove-Item -Path $RuntimeStateFile -Force -ErrorAction SilentlyContinue
                if ($statePort -gt 0 -and (Test-Path $RuntimePortFile -PathType Leaf)) {
                    $curPort = (Read-Utf8Text $RuntimePortFile).Trim()
                    if ($curPort -eq "$statePort") {
                        Remove-Item -Path $RuntimePortFile -Force -ErrorAction SilentlyContinue
                    }
                }
            }
        } catch {}
    }
}

function Ensure-FrontendDist {
    $indexHtml = Join-Path $RootDir "frontend\dist\index.html"
    if (Test-Path $indexHtml -PathType Leaf) { return }
    $npmCmd = Get-Command npm -ErrorAction SilentlyContinue
    if (-not $npmCmd) { Fail-Bootstrap "缺少 frontend\dist 且未检测到 npm，无法构建前端。" }
    Write-Log "检测到前端构建缺失，正在构建 frontend\dist..."
    & $npmCmd.Source --prefix (Join-Path $RootDir "frontend") run build
    if ($LASTEXITCODE -ne 0) { Fail-Bootstrap "frontend 构建失败。" }
}

function Find-OverlayBinary {
    foreach ($rel in @(
        "src-tauri\target\debug\harry-translate-mac.exe",
        "src-tauri\target\release\harry-translate-mac.exe",
        "src-tauri\target\debug\HARRY Translate.exe",
        "src-tauri\target\release\HARRY Translate.exe"
    )) {
        $candidate = Join-Path $RootDir $rel
        if (Test-Path $candidate -PathType Leaf) { return $candidate }
    }
    return $null
}

function Ensure-CargoBuild {
    Ensure-FrontendDist
    $existing = Find-OverlayBinary
    if ($existing) { return $existing }
    $cargoCmd = Get-Command cargo -ErrorAction SilentlyContinue
    if (-not $cargoCmd) {
        Fail-Bootstrap "缺少 Tauri 桌面二进制且未检测到 cargo，无法编译。"
    }
    Write-Log "正在编译 Windows Tauri 桌面悬浮窗 (custom-protocol)..."
    & $cargoCmd.Source build --offline --features custom-protocol --manifest-path (Join-Path $RootDir "src-tauri\Cargo.toml")
    if ($LASTEXITCODE -ne 0) { Fail-Bootstrap "cargo build 失败。" }
    $built = Find-OverlayBinary
    if (-not $built) { Fail-Bootstrap "cargo build 未生成预期 Tauri 可执行文件。" }
    return $built
}

function Start-V2Backend {
    Write-Log "正在启动 V2 同传服务，请求端口：$Port"
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $VenvPython
    $psi.Arguments = "-m app.main --host 127.0.0.1 --port $Port --project-root `"$RootDir`" --runtime-port-file `"$RuntimePortFile`""
    $psi.WorkingDirectory = $RootDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1"
    $psi.EnvironmentVariables["PYTHONUTF8"] = "1"
    $proc = [System.Diagnostics.Process]::Start($psi)
    $Script:ServerProc = $proc
    $Script:ServerOwned = $true

    $deadline = (Get-Date).AddSeconds(60)
    $fp = Get-FrontendFingerprint
    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) {
            Fail-Bootstrap "app.main 在健康检查就绪前退出 (exit=$($proc.ExitCode))。"
        }
        if (Test-Path $RuntimeStateFile -PathType Leaf) {
            try {
                $state = (Read-Utf8Text $RuntimeStateFile) | ConvertFrom-Json
                $candPort = [int]$state.port
                if ($candPort -gt 0 -and (Test-HealthCurrent -TargetPort $candPort -ExpectedPid $proc.Id -ExpectedFingerprint $fp)) {
                    $Script:ActivePort = $candPort
                    return
                }
            } catch {}
        }
        if (Test-Path $RuntimePortFile -PathType Leaf) {
            $portText = (Read-Utf8Text $RuntimePortFile).Trim()
            $candPort = 0
            if ([int]::TryParse($portText, [ref]$candPort) -and $candPort -gt 0) {
                if (Test-HealthCurrent -TargetPort $candPort -ExpectedPid $proc.Id -ExpectedFingerprint $fp) {
                    $Script:ActivePort = $candPort
                    return
                }
            }
        }
        Start-Sleep -Milliseconds 50
    }
    Fail-Bootstrap "等待 app.main 就绪超时。"
}

function Prepare-Backend {
    if (Find-ReusableBackend) {
        Write-Log "复用已确认的最新版 V2 后端：http://127.0.0.1:$($Script:ActivePort)"
        return
    }
    Stop-VerifiedProjectProcesses
    Start-V2Backend
}

function Start-LegacyServer {
    $legacyPy = Join-Path $RootDir ".venv\Scripts\python.exe"
    $legacyServer = Join-Path $RootDir "legacy\v1\server.py"
    if (-not (Test-Path $legacyPy -PathType Leaf)) { Fail-Bootstrap "V1 应急回退缺失 .venv\Scripts\python.exe。" }
    if (-not (Test-Path $legacyServer -PathType Leaf)) { Fail-Bootstrap "缺少 legacy\v1\server.py。" }
    Write-Log "以应急模式启动 legacy/v1；该入口不属于 V2 自动验收。"
    Start-Process "http://127.0.0.1:8000/" | Out-Null
    & $legacyPy $legacyServer
    exit $LASTEXITCODE
}

try {
    Test-PortRange
    Initialize-LocalFiles
    if ($CheckOnly) {
        Sync-Runtime
        Write-Log "诊断模式：初始化与校验完成，未获取启动锁、未启动 app.main，也未打开浏览器。"
        exit 0
    }
    if ($Legacy) {
        Start-LegacyServer
    }

    Acquire-LaunchLock
    Sync-Runtime
    if ($Desktop) {
        $tauriBin = Ensure-CargoBuild
        Prepare-Backend
        $env:HARRY_PROJECT_ROOT = $RootDir
        $env:HARRY_ATTACH_BACKEND_URL = "http://127.0.0.1:$($Script:ActivePort)"
        Write-Log "正在以附着模式启动唯一原生悬浮窗 (共享同一后端)..."
        $tauriProc = Start-Process -FilePath $tauriBin -WorkingDirectory $RootDir -PassThru
        $regDeadline = (Get-Date).AddSeconds(5)
        $registered = $false
        while ((Get-Date) -lt $regDeadline) {
            try {
                $status = Invoke-RestMethod -Uri "http://127.0.0.1:$($Script:ActivePort)/api/overlay/status" -TimeoutSec 1 -Method Get
                if ($status.registered -eq $true) {
                    $registered = $true
                    break
                }
            } catch {}
            Start-Sleep -Milliseconds 100
        }
        if (-not $registered) {
            Fail-Bootstrap "原生悬浮窗未在 5 秒内注册 loopback 控制服务。"
        }
        Release-LaunchLock
        $tauriProc.WaitForExit()
    } else {
        Ensure-FrontendDist
        Prepare-Backend
        Release-LaunchLock
        $url = "http://127.0.0.1:$($Script:ActivePort)/settings"
        Write-Log "服务已就绪：$url"
        if ($env:HARRY_NO_OPEN_SETTINGS -ne "1") {
            Start-Process $url | Out-Null
        }
        if ($Script:ReusedBackend -and $Script:ReusedPid -gt 0) {
            while (Get-Process -Id $Script:ReusedPid -ErrorAction SilentlyContinue) {
                Start-Sleep -Seconds 1
            }
        } elseif ($Script:ServerProc) {
            $Script:ServerProc.WaitForExit()
        }
    }
} finally {
    if ($Script:ServerOwned -and $Script:ServerProc -and -not $Script:ServerProc.HasExited) {
        try {
            Invoke-RestMethod -Uri "http://127.0.0.1:$($Script:ActivePort)/api/system/shutdown" -Method Post -TimeoutSec 1 | Out-Null
            Start-Sleep -Milliseconds 300
        } catch {}
        if (-not $Script:ServerProc.HasExited) {
            Stop-Process -Id $Script:ServerProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Release-LaunchLock
}
