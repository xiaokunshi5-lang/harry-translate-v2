[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$ActionOrTarget = "",

    [Parameter(Position = 1)]
    [string]$OptionFlag = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

function Show-Usage {
    Write-Output @"
用法:
  .\scripts\rollback.ps1 <target-tag-or-commit>            执行安全无损回滚
  .\scripts\rollback.ps1 <target-tag-or-commit> --dry-run  仅预演将发生的操作，不修改任何文件
  .\scripts\rollback.ps1 --list                            列出所有可用快照基线与救援分支
"@
}

function Assert-NativeExitCode {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Description,

        [Parameter(Mandatory = $true)]
        [int]$ExitCode
    )
    if ($ExitCode -ne 0) {
        throw "$Description 失败 (退出码 $ExitCode)"
    }
}

function Test-PathWithinRoot {
    param(
        [string]$Path,
        [string]$Root
    )
    if ([string]::IsNullOrWhiteSpace($Path)) {
        return $false
    }
    $normalizedPath = ([System.IO.Path]::GetFullPath($Path) -replace "/", "\").TrimEnd("\")
    $normalizedRoot = ([System.IO.Path]::GetFullPath($Root) -replace "/", "\").TrimEnd("\")
    return $normalizedPath.Equals($normalizedRoot, [System.StringComparison]::OrdinalIgnoreCase) `
        -or $normalizedPath.StartsWith("${normalizedRoot}\", [System.StringComparison]::OrdinalIgnoreCase)
}

function Test-CommandLineWithinRoot {
    param(
        [string]$CommandLine,
        [string]$Root
    )
    if ([string]::IsNullOrWhiteSpace($CommandLine)) {
        return $false
    }
    $normalizedCommand = $CommandLine -replace "/", "\"
    $normalizedRoot = ([System.IO.Path]::GetFullPath($Root) -replace "/", "\").TrimEnd("\")
    $index = $normalizedCommand.IndexOf($normalizedRoot, [System.StringComparison]::OrdinalIgnoreCase)
    while ($index -ge 0) {
        $after = $index + $normalizedRoot.Length
        if ($after -eq $normalizedCommand.Length) {
            return $true
        }
        if ("\", "`"", "'", " ", "`t" -contains $normalizedCommand[$after]) {
            return $true
        }
        $index = $normalizedCommand.IndexOf(
            $normalizedRoot,
            $index + 1,
            [System.StringComparison]::OrdinalIgnoreCase
        )
    }
    return $false
}

function Test-AppMainCommandLine {
    param(
        [string]$CommandLine
    )
    if ([string]::IsNullOrWhiteSpace($CommandLine)) {
        return $false
    }
    $normalized = $CommandLine -replace "/", "\"
    $interpreter = '(?i)^\s*(?:"[^"]*\\python(?:w)?\.exe"|(?:[^\s"]*\\)?python(?:w)?(?:\.exe)?)'
    return $normalized -match "${interpreter}\s+(?:-\d+(?:\.\d+)*\s+)?-m\s+app\.main(?:\s|$)" `
        -or $normalized -match "${interpreter}\s+(?:(?:-\d+(?:\.\d+)*)\s+)?(?:"[^"]*app\\main\.py"|\S*app\\main\.py)(?:\s|$)"
}

function Test-HarryRuntimeProcess {
    param(
        [string]$Name,
        [string]$ExecutablePath,
        [string]$CommandLine,
        [string]$ProjectRoot
    )
    $exeWithinRoot = Test-PathWithinRoot -Path $ExecutablePath -Root $ProjectRoot
    $commandWithinRoot = Test-CommandLineWithinRoot -CommandLine $CommandLine -Root $ProjectRoot
    if (-not ($exeWithinRoot -or $commandWithinRoot)) {
        return $false
    }
    if ($Name -like "harry-sidecar*") {
        return $true
    }
    if ($Name -like "harry-translate*" -or $Name -like "HARRY Translate*") {
        return $true
    }
    if ($Name -like "python*") {
        return Test-AppMainCommandLine -CommandLine $CommandLine
    }
    return $false
}

if ([string]::IsNullOrWhiteSpace($ActionOrTarget) -or $ActionOrTarget -eq "-h" -or $ActionOrTarget -eq "--help") {
    Show-Usage
    exit 1
}

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$RunId = "${Timestamp}_${PID}"

$ProtectedAssets = @(
    ".env",
    ".env.*",
    "*.key",
    "*.pem",
    "*.token",
    ".venv",
    ".venv-*",
    "venv",
    "node_modules",
    "src-tauri/target",
    ".tmp",
    ".agents",
    "release",
    "dist",
    "logs",
    "exports",
    "glossary_bank",
    "config/user_settings.json",
    "config/glossary.json",
    "正式版",
    "归档",
    "scripts",
    ".DS_Store",
    "tests/repro_*",
    "tests/test_repro_*"
)

$RuntimeFiles = @(
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    "config/user_settings.json",
    "config/glossary.json"
)

$RobocopyExcludeDirs = @(
    ".agents",
    ".venv",
    ".venv-*",
    "venv",
    "node_modules",
    "src-tauri\target",
    ".tmp",
    "scripts",
    "release",
    "dist",
    "logs",
    "exports",
    "glossary_bank",
    "正式版",
    "归档"
)

$RobocopyExcludeFiles = @(
    ".env",
    ".env.*",
    "*.key",
    "*.pem",
    "*.token",
    "config\user_settings.json",
    "config\glossary.json",
    ".DS_Store",
    "tests\repro_*",
    "tests\test_repro_*"
)

function Get-HarryResidualProcesses {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot
    )
    $patterns = @("harry-sidecar*", "harry-translate*", "HARRY Translate*", "python*")
    $found = @()
    foreach ($pattern in $patterns) {
        $filter = "Name LIKE '{0}'" -f ($pattern -replace '\*', '%')
        foreach ($process in @(Get-CimInstance Win32_Process -Filter $filter -ErrorAction SilentlyContinue)) {
            if (Test-HarryRuntimeProcess `
                -Name ([string]$process.Name) `
                -ExecutablePath ([string]$process.ExecutablePath) `
                -CommandLine ([string]$process.CommandLine) `
                -ProjectRoot $ProjectRoot) {
                $found += $process
            }
        }
    }
    return $found | Sort-Object ProcessId -Unique
}

function Stop-HarryResidualProcesses {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot,

        [switch]$DryRun
    )
    $processes = @(Get-HarryResidualProcesses -ProjectRoot $ProjectRoot)
    if ($processes.Count -eq 0) {
        Write-Output "🧯 未发现属于当前项目路径的残留 harry-sidecar / HARRY Translate 进程。"
        return
    }
    foreach ($process in $processes) {
        $label = "$($process.Name) (PID $($process.ProcessId))"
        if ($DryRun) {
            Write-Output "  • [Dry-Run] 将优雅终止当前项目残留进程: $label"
            continue
        }
        Write-Output "🧯 正在优雅终止当前项目残留进程: $label"
        try {
            Stop-Process -Id $process.ProcessId -ErrorAction Stop
        } catch {
            if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
                throw "无法正常终止进程 $label：$($_.Exception.Message)"
            }
        }
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            if (-not (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue)) {
                break
            }
            Start-Sleep -Milliseconds 100
        }
        if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
            Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop
            for ($attempt = 0; $attempt -lt 20; $attempt++) {
                if (-not (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue)) {
                    break
                }
                Start-Sleep -Milliseconds 100
            }
        }
        if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
            throw "进程仍占用项目文件，拒绝继续回滚: $label"
        }
    }
}

function Invoke-RobocopyChecked {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Source,

        [Parameter(Mandatory = $true)]
        [string]$Destination,

        [Parameter(Mandatory = $true)]
        [string[]]$ExcludeDirs,

        [Parameter(Mandatory = $true)]
        [string[]]$ExcludeFiles,

        [switch]$Mirror
    )
    $arguments = @($Source, $Destination)
    if ($Mirror) {
        $arguments += "/MIR"
    } else {
        $arguments += "/E"
    }
    $arguments += "/XD"
    $arguments += $ExcludeDirs
    $arguments += "/XF"
    $arguments += $ExcludeFiles
    $arguments += @("/NFL", "/NDL", "/NJH", "/NJS", "/R:2", "/W:2")
    & robocopy @arguments | Out-Null
    $robocopyExitCode = $LASTEXITCODE
    if ($robocopyExitCode -lt 0 -or $robocopyExitCode -ge 8) {
        throw "robocopy 复制失败: '$Source' -> '$Destination' (退出码 $robocopyExitCode)"
    }
    Write-Output "  • robocopy '$Source' -> '$Destination' 完成 (退出码 $robocopyExitCode)"
}

$null = & git rev-parse --is-inside-work-tree 2>$null
$InGitRepo = ($LASTEXITCODE -eq 0)
$ProjectRoot = (Get-Location).Path

if (-not $InGitRepo) {
    $SnapRoot = ".agents/snapshots"
    if ($ActionOrTarget -eq "--list" -or $ActionOrTarget -eq "-l") {
        Write-Output "📂 [非 Git 模式] 当前可用目录快照 (${SnapRoot}):"
        if (Test-Path $SnapRoot) {
            Get-ChildItem -Path $SnapRoot -Directory | ForEach-Object { Write-Output $_.Name }
        } else {
            Write-Output "  (暂无快照)"
        }
        exit 0
    }
    $TargetSnap = Join-Path $SnapRoot $ActionOrTarget
    if (-not (Test-Path $TargetSnap -PathType Container)) {
        [Console]::Error.WriteLine("❌ 错误: 未找到目录快照 $TargetSnap")
        exit 1
    }
    if ($OptionFlag -eq "--dry-run") {
        Write-Output "🔍 [Dry-Run 预演] 将备份当前目录至 ${SnapRoot}/rescue_${RunId}，并从 ${TargetSnap} 恢复。"
        Write-Output "  • 恢复使用 robocopy /MIR，并保留 .env、密钥、虚拟环境、配置、导出、日志与归档资产。"
        Stop-HarryResidualProcesses -ProjectRoot $ProjectRoot -DryRun
        exit 0
    }

    try {
        Stop-HarryResidualProcesses -ProjectRoot $ProjectRoot
        $RescueSnap = Join-Path $SnapRoot "rescue_${RunId}"
        New-Item -ItemType Directory -Force -Path $RescueSnap | Out-Null
        Invoke-RobocopyChecked `
            -Source $ProjectRoot `
            -Destination $RescueSnap `
            -ExcludeDirs $RobocopyExcludeDirs `
            -ExcludeFiles $RobocopyExcludeFiles
        Invoke-RobocopyChecked `
            -Source $TargetSnap `
            -Destination $ProjectRoot `
            -ExcludeDirs $RobocopyExcludeDirs `
            -ExcludeFiles $RobocopyExcludeFiles `
            -Mirror
        Write-Output "🎉 [保险箱管理员] 已从目录快照 [$ActionOrTarget] 无损恢复！"
        exit 0
    } catch {
        [Console]::Error.WriteLine("❌ 错误: $($_.Exception.Message)")
        exit 1
    }
}

$RepoRootOutput = (& git rev-parse --show-toplevel 2>$null)
Assert-NativeExitCode -Description "读取 Git 仓库根目录" -ExitCode $LASTEXITCODE
$RepoRoot = ([string]$RepoRootOutput).Trim()
Set-Location $RepoRoot
$ProjectRoot = $RepoRoot

if ($ActionOrTarget -eq "--list" -or $ActionOrTarget -eq "-l") {
    Write-Output "🏷️  可用安全基线标签 (Tags):"
    & git tag -l | Select-Object -Last 30
    Assert-NativeExitCode -Description "列出 Git 标签" -ExitCode $LASTEXITCODE
    Write-Output ""
    Write-Output "🛟 可用救援分支 (Rescue Branches):"
    & git branch --list "rescue/*"
    Assert-NativeExitCode -Description "列出救援分支" -ExitCode $LASTEXITCODE
    Write-Output ""
    Write-Output "🔨 最近尝试提交 (Fix Attempts):"
    & git tag -l "fix-attempt/*" | Select-Object -Last 10
    Assert-NativeExitCode -Description "列出修复尝试标签" -ExitCode $LASTEXITCODE
    exit 0
}

$TargetRef = $ActionOrTarget
$null = & git rev-parse --verify "${TargetRef}^{commit}" 2>$null
if ($LASTEXITCODE -ne 0) {
    [Console]::Error.WriteLine("❌ 错误: 目标快照或提交 [${TargetRef}] 不存在！请运行 .\scripts\rollback.ps1 --list 查看可用基线。")
    exit 1
}

$CleanArgs = @("-fd")
foreach ($pattern in $ProtectedAssets) {
    $CleanArgs += @("-e", $pattern)
}

$HeadShaOutput = (& git rev-parse --short HEAD)
Assert-NativeExitCode -Description "读取当前 HEAD" -ExitCode $LASTEXITCODE
$HeadSha = ([string]$HeadShaOutput).Trim()
$TargetShaOutput = (& git rev-parse --short "${TargetRef}^{commit}")
Assert-NativeExitCode -Description "读取目标提交" -ExitCode $LASTEXITCODE
$TargetSha = ([string]$TargetShaOutput).Trim()

if ($OptionFlag -eq "--dry-run") {
    Write-Output "🔍 [Dry-Run 预演模式] 不会创建、修改或删除任何文件："
    Write-Output "  • 当前 HEAD (${HeadSha}) 将被永久锁定至救援分支: rescue/head_${RunId}"
    $PorcelainOutput = (& git --no-optional-locks status --porcelain)
    Assert-NativeExitCode -Description "读取工作区状态" -ExitCode $LASTEXITCODE
    if ($PorcelainOutput) {
        Write-Output "  • 检测到未提交改动，将被自动封存至救援分支: rescue/wip_${RunId}"
    } else {
        Write-Output "  • 当前工作区无未提交改动"
    }
    Write-Output "  • 主工作分支将重置 (reset --hard) 至: ${TargetRef} (${TargetSha})"
    Write-Output "  • 预计将被清理的未跟踪文件 (已应用白名单保护):"
    & git clean -n @CleanArgs | ForEach-Object { Write-Output "      $_" }
    Assert-NativeExitCode -Description "预演受控清理" -ExitCode $LASTEXITCODE
    Stop-HarryResidualProcesses -ProjectRoot $RepoRoot -DryRun
    exit 0
}

Write-Output "🛡️  [保险箱管理员] 启动安全防灾回滚流程..."

$BaseBranchCfg = ""
if (Test-Path ".agents/workflow.config") {
    foreach ($line in Get-Content ".agents/workflow.config" -Encoding UTF8) {
        if ($line -match '^\s*BASE_BRANCH\s*=\s*"?([^"\r\n#]+)"?') {
            $BaseBranchCfg = $Matches[1].Trim()
        }
    }
}

function Resolve-BaseBranch {
    if ($BaseBranchCfg) {
        & git show-ref --verify --quiet "refs/heads/${BaseBranchCfg}"
        if ($LASTEXITCODE -eq 0) { return $BaseBranchCfg }
    }
    & git show-ref --verify --quiet "refs/heads/main"
    if ($LASTEXITCODE -eq 0) { return "main" }
    & git show-ref --verify --quiet "refs/heads/master"
    if ($LASTEXITCODE -eq 0) { return "master" }
    $firstOutput = (& git for-each-ref --format="%(refname:short)" refs/heads/ | Where-Object { $_ -notlike "rescue/*" } | Select-Object -First 1)
    Assert-NativeExitCode -Description "枚举本地分支" -ExitCode $LASTEXITCODE
    if ($firstOutput) { return ([string]$firstOutput).Trim() }
    return "main"
}

$CurrentBranchOutput = (& git symbolic-ref --short -q HEAD 2>$null)
if ($LASTEXITCODE -eq 0) {
    $CurrentBranch = ([string]$CurrentBranchOutput).Trim()
} else {
    $CurrentBranch = ""
}

$WorkBranch = $CurrentBranch
if ([string]::IsNullOrWhiteSpace($WorkBranch) -or $WorkBranch -like "rescue/*") {
    $WorkBranch = Resolve-BaseBranch
}

$RescueHeadBranch = "rescue/head_${RunId}"
$RescueWipBranch = ""
$TmpBackup = ""
$FailureMessage = ""
$RollbackSucceeded = $false

try {
    & git branch $RescueHeadBranch HEAD
    Assert-NativeExitCode -Description "创建 HEAD 救援分支" -ExitCode $LASTEXITCODE
    Write-Output "📌 已将当前提交 (${HeadSha}) 锁定至救援分支: ${RescueHeadBranch}"

    $TmpParent = Join-Path $RepoRoot ".tmp"
    New-Item -ItemType Directory -Force -Path $TmpParent | Out-Null
    $TmpBackup = Join-Path $TmpParent "rollback-runtime.${RunId}"
    New-Item -ItemType Directory -Force -Path $TmpBackup | Out-Null
    foreach ($rel in $RuntimeFiles) {
        $src = Join-Path $RepoRoot $rel
        if (Test-Path $src -PathType Leaf) {
            $dst = Join-Path $TmpBackup $rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
            Copy-Item -Path $src -Destination $dst -Force
        }
    }

    Stop-HarryResidualProcesses -ProjectRoot $RepoRoot

    $DirtyOutput = (& git status --porcelain)
    Assert-NativeExitCode -Description "检查未提交工作区" -ExitCode $LASTEXITCODE
    if ($DirtyOutput) {
        $RescueWipBranch = "rescue/wip_${RunId}"
        Write-Output "📦 检测到未提交探索改动，正在封存至救援分支: ${RescueWipBranch}..."
        & git checkout -q -b $RescueWipBranch
        Assert-NativeExitCode -Description "创建 WIP 救援分支" -ExitCode $LASTEXITCODE

        $ExcludesFile = Join-Path $TmpBackup "git-local-excludes"
        $ExcludesText = ($ProtectedAssets -join "`n") + "`n"
        [System.IO.File]::WriteAllText($ExcludesFile, $ExcludesText, [System.Text.UTF8Encoding]::new($false))
        & git -c "core.excludesFile=$ExcludesFile" add -A
        Assert-NativeExitCode -Description "暂存 WIP 救援改动" -ExitCode $LASTEXITCODE

        & git diff --cached --quiet
        $StagedDiffExitCode = $LASTEXITCODE
        if ($StagedDiffExitCode -eq 0) {
            throw "git add 未封存任何可提交改动；为避免 reset 丢失 WIP，已停止回滚。"
        }
        if ($StagedDiffExitCode -ne 1) {
            throw "检查 WIP 暂存差异失败 (退出码 $StagedDiffExitCode)。"
        }

        & git commit -q -m "chore(rescue): 自动封存回滚前的未提交代码碎片 [${RunId}]" --no-verify
        Assert-NativeExitCode -Description "提交 WIP 救援分支" -ExitCode $LASTEXITCODE
        $null = (& git rev-parse --verify HEAD)
        Assert-NativeExitCode -Description "确认 WIP 救援提交" -ExitCode $LASTEXITCODE
        Write-Output "✅ 未提交代码已安全封存于 ${RescueWipBranch}。"
    }

    Stop-HarryResidualProcesses -ProjectRoot $RepoRoot

    & git show-ref --verify --quiet "refs/heads/${WorkBranch}"
    if ($LASTEXITCODE -eq 0) {
        & git checkout -q $WorkBranch
        Assert-NativeExitCode -Description "切换到工作分支" -ExitCode $LASTEXITCODE
    } else {
        & git checkout -q -B $WorkBranch
        Assert-NativeExitCode -Description "重建工作分支" -ExitCode $LASTEXITCODE
    }

    Write-Output "🔄 正在将分支 [${WorkBranch}] 重置至基线: ${TargetRef} (${TargetSha})..."
    & git reset --hard $TargetRef
    Assert-NativeExitCode -Description "重置到目标提交" -ExitCode $LASTEXITCODE

    Write-Output "🧹 执行白名单受控清理..."
    & git clean @CleanArgs | Out-Null
    Assert-NativeExitCode -Description "执行受控清理" -ExitCode $LASTEXITCODE

    foreach ($rel in $RuntimeFiles) {
        $bak = Join-Path $TmpBackup $rel
        if (Test-Path $bak -PathType Leaf) {
            $dst = Join-Path $RepoRoot $rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
            Copy-Item -Path $bak -Destination $dst -Force
        }
    }

    $Suffix = if ($RescueWipBranch) { " 或 $RescueWipBranch" } else { "" }
    Write-Output "🎉 [保险箱管理员] 已无损恢复至稳定基线 [${TargetRef}] (${TargetSha})！"
    Write-Output "   如需找回回滚前状态，可随时检出: ${RescueHeadBranch}${Suffix}"
    $RollbackSucceeded = $true
} catch {
    $FailureMessage = $_.Exception.Message
} finally {
    if ($TmpBackup -and (Test-Path $TmpBackup)) {
        if ($RollbackSucceeded) {
            Remove-Item -Path $TmpBackup -Recurse -Force -ErrorAction SilentlyContinue
        } else {
            [Console]::Error.WriteLine("⚠️ 回滚失败，运行时备份已保留: $TmpBackup")
        }
    }
}

if ($FailureMessage) {
    [Console]::Error.WriteLine("❌ 错误: $FailureMessage")
    exit 1
}

exit 0
