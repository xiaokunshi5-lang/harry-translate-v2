# 多平台发布运行手册

本手册定义 Windows W1–W6 与最终 `v2.0-dual-platform-ready` 的公开发布流程。
它配合 `ADR-024`（Windows 对齐）与 `ADR-025`（多平台发布流水线）使用。

## 1. 仓库角色

| 仓库 | 角色 | 内容 |
| :--- | :--- | :--- |
| `xiaokunshi5-lang/harry-translate-v2` | 主开发 + 发布仓 | 源码、测试、ADR、文档、CI、GitHub Release 资产 |
| `xiaokunshi5-lang/harry-translate-v2-dev` | 历史归档/参考 | 旧私有历史与 5000 行静态候选参考分支；不参与日常同步 |

- 日常开发、分支、PR、CI、Release **全部在公开仓完成**。
- 私有 `-dev` 仓只作归档；其 `windows/static-parity-candidate` 分支可对照，
  但不合并进公开 `main`。
- 公开 `main` = `v2.0-r18.1-ready` + 发布基础设施（CI/Release/ADR-025/发布文档）；
  Windows 业务代码从 W1 开始逐轮通过 PR 进入。
- 公开仓仍是脱敏仓：新提交不得包含 `.env`、用户配置、日志、导出、构建产物、
  私有提交号或个人主目录路径。

## 2. 分支与标签

| 名称 | 用途 |
| :--- | :--- |
| `main` | 公开稳定分支，只接受通过门禁的 PR |
| `windows/w1` … `windows/w6` | 每轮 Windows 工作分支与 PR 源分支 |
| `v2.0-r18.1-ready` | Mac 已验收基线，也是 W1 的干净起点 |
| `windows/static-parity-candidate` | 私有归档参考分支；仅用于对照，不作为发布起点 |
| `win-w1-ok` … `win-w6-ok` | 每轮 Windows 真机验收后的发布标签 |
| `v2.0-dual-platform-ready` | 最终双平台正式发布标签 |

历史 Mac 标签（`v2.0-mac-ready`、`v2.0-r18-ready`、`v2.0-r18.1-ready`）永久只读。
标签不可移动；构建失败时创建 `win-wN-ok-r2`，不要改旧标签。

## 3. 单仓 PR 工作流

以 W1 为例：

1. **同步 main**：`git fetch origin && git checkout main && git pull --ff-only`。
2. **建本轮分支**：`git checkout -b windows/w1`。
3. **实现/修复**：按 Windows 专篇 W1 执行书修改；如需参考静态候选，只对照，
   不整体合并。
4. **本地门禁**：在本地 Apple Silicon Mac 跑 Python/前端/Rust/打包静态检查
   （见第 5 节）。
5. **提交并推送**：提交后 `git push -u origin windows/w1`。
6. **开 PR**：
   `gh pr create --base main --head windows/w1 --title "Windows W1: ..." --body-file docs/releases/windows/W1.md`。
7. **CI 与真机验收**：PR 触发 Frontend/Hygiene + Windows 测试 + Windows 打包
   artifact；在 Windows 10/11 x64 主机完成本轮待验项，填写
   `docs/releases/windows/W1.md`。
8. **合并**：CI 绿且真机项通过后合并 PR（squash 或 merge），删除分支；从更新后的
   `main` 开始 W2。
9. **标签与发布**：`git checkout main && git pull --ff-only`，然后
   `git tag win-w1-ok && git push origin win-w1-ok`；`Release` 工作流自动构建并
   发布预发布。

W2–W6 重复以上步骤。**按 W1→W6 顺序合并**，每轮从最新 `main` 建分支，避免同时
修改同一批文件产生冲突。

```bash
# W1 完整示例
git fetch origin
git checkout main && git pull --ff-only
git checkout -b windows/w1
# ...按 W1 执行书实现、测试、提交...
git push -u origin windows/w1
gh pr create --base main --head windows/w1 \
  --title "Windows W1: bootstrap, UTF-8 and sidecar port recovery" \
  --body-file docs/releases/windows/W1.md

# PR CI 绿 + Windows 真机验收后
gh pr merge --squash --delete-branch
git checkout main && git pull --ff-only
git tag win-w1-ok && git push origin win-w1-ok
```

## 4. 发布工作流

### 4.1 自动触发

推送以下标签会自动触发 `.github/workflows/release.yml`：

- `win-w1-ok` … `win-w6-ok`：预发布，仅 Windows 资产；
- `v2.0-dual-platform-ready`：正式发布，Windows 资产 + 已验收的 Mac R18.1 DMG。

最终双平台发布默认从 `v2.0-r18.1-ready` 获取已验收 Mac DMG。后续如需复用
其他已验收 Mac Release，只需在仓库变量中设置 `MACOS_RELEASE_TAG`，无需修改
工作流；未设置时仍回退到 `v2.0-r18.1-ready`。

### 4.2 手动演练

在 GitHub Actions 页面选择 `Release` → `Run workflow`：

- `tag`：已存在的标签（如 `win-w1-ok`）；
- `prerelease`：预发布选 `true`；
- `include_macos`：仅最终发布或需要附带 Mac DMG 时选 `true`；
- `dry_run`：选 `true` 只构建并上传 CI artifact，不创建/更新 Release。

首次接入建议先对一个分支或测试标签跑 `dry_run=true`，确认 Windows 构建、校验和与 artifact 都正常，再创建正式标签。

### 4.3 资产命名

| 类型 | 命名 |
| :--- | :--- |
| Windows NSIS（每轮） | `HARRY.Translate_0.2.1_x64-w1-setup.exe` |
| Windows 便携 ZIP（每轮） | `HARRY.Translate_0.2.1_x64-w1-portable.zip` |
| Windows NSIS（最终） | `HARRY.Translate_0.2.1_x64-setup.exe` |
| Windows 便携 ZIP（最终） | `HARRY.Translate_0.2.1_x64-portable.zip` |
| macOS DMG | `HARRY.Translate_0.2.1_aarch64.dmg` |
| 校验 | `<asset>.sha256`、`SHA256SUMS.txt` |
| 元数据 | `BUILD-METADATA.json` |

### 4.4 最终双平台 Release

- 推送 `v2.0-dual-platform-ready` 触发 `Release`：自动构建 Windows NSIS/便携 ZIP，
  并附上已验收的 R18.1 Mac DMG，因此 Release 同时有 Windows 和 Mac 安装包。
- 如果最终 Mac 代码有变化，或你想重新构建 Mac 包：在本地 Apple Silicon Mac 运行
  `./scripts/package-app.sh`，完成 DMG 安装验收后执行
  `gh release upload v2.0-dual-platform-ready <dmg> --clobber`，并重新生成
  `SHA256SUMS.txt`。
- 发布说明必须写明 Mac DMG 来源与签名状态（ad-hoc、未公证）。

## 5. 本地门禁（macOS 宿主）

```bash
UV_PROJECT_ENVIRONMENT=.venv-v2 uv sync --frozen --python 3.12
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build

.venv-v2/bin/python -m ruff check app scripts tests switch_key.py
.venv-v2/bin/python -m compileall -q app server.py switch_key.py scripts tests
.venv-v2/bin/python -m pytest -q tests/
.venv-v2/bin/python -m pytest -q tests/core_regression/
.venv-v2/bin/python scripts/smoke_e2e.py --mock
bash tests/check_markdown_links.sh

cargo test --manifest-path src-tauri/Cargo.toml
cargo build --manifest-path src-tauri/Cargo.toml --features custom-protocol
```

Windows 静态/打包检查：

```powershell
.venv-v2\Scripts\python.exe scripts\build_sidecar.py --target x86_64-pc-windows-msvc --check
.venv-v2\Scripts\python.exe scripts\verify_package_smoke.py --target x86_64-pc-windows-msvc --check
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\package-windows.ps1 -CheckOnly
```

`watchdog_gate.py --self-test` 可在两端运行；完整 Python 门禁依赖本地
`.agents/baseline/`，不进入公开仓，CI 使用直接的 pytest/ruff/compileall 等价门禁。

## 6. 公开仓脱敏

公开提交必须从公开 `main` 的独立 worktree 生成，不推送私有历史。提交前：

```bash
git diff --check
python scripts/release/check_public_sanitization.py --range HEAD~1..HEAD
gitleaks git --redact --no-banner .
```

必须保留公开仓已脱敏的以下文件，不要用私有整文件覆盖：

- `.agents/decisions/ADR-023-native-overlay-resize-state.md`
- `docs/RELEASE_REPORT_R18.1.md`
- `docs/fixes/ISSUE-OVERLAY-RESIZE.md`
- `.agents/PROJECT_CONTRACT.md`：保留公开仓稳定基线行，不写入私有提交号；
  只合并 Windows/多平台段落。

`ADR-024` 只能引用 `v2.0-r18.1-ready`，不能写入私有提交号。

## 7. 验证边界

| 环境 | 能证明 | 不能证明 |
| :--- | :--- | :--- |
| 本地 Apple Silicon Mac | Python/前端/Rust 全量、Sidecar 构建、DMG 构建与安装验收 | 真实 NSPanel 全屏/拖动需人工步骤、公证 |
| `windows-2022` GitHub runner | MSVC 编译、单测/契约、PyInstaller Sidecar、NSIS/便携打包、无音频生命周期冒烟 | Win10/11 WebView2/Win32 GUI、WASAPI 硬件采集、安装/卸载、SmartScreen 冷启动 |
| 真实 Windows 10/11 x64 | 上述待验项 | 商业 Authenticode 证书与干净机零提示（需证书） |

> **macOS CI 边界**：当前 GitHub-hosted macOS runner 会在分配前被取消（本账号），
> 因此 `.github/workflows/ci.yml` 的 `python-macos` job 仅保留手动触发。每轮
> W1–W6 的 Mac 0 回归必须在本地 Apple Silicon Mac 执行，不能以 Windows CI 代替。

发布说明必须保留“Windows 真机 GUI/WASAPI 待验收”或“已在本轮真机验收”的准确表述，不得用 CI 结果冒充真机结论。

## 8. 回滚

1. 代码回滚：检出上一轮 `win-wN-ok` 标签，按 `scripts/rollback.ps1` / `rollback.sh` 处理。
2. 发布回滚：在 GitHub Release 页面把上一轮预发布设为 latest，或删除本轮 Release 资产；不要移动标签。
3. 构建失败：保留失败标签作为记录，创建新标签 `win-wN-ok-r2` 重新构建。

## 9. 常见问题

| 现象 | 处理 |
| :--- | :--- |
| CI 读不到 `.agents/workflow.config` | CI 会从 `scripts/ci/workflow.config.fixture` 复制生成；不要提交 `.agents/workflow.config` |
| Windows 打包报 `cargo tauri` 不存在 | 安装 `cargo install tauri-cli --version 2.9.4 --locked`，或使用工作流中的安装步骤 |
| 打包出的应用没有前端界面 | 确认前端 `npm run build` 在 Sidecar 构建之前；脚本已调整为该顺序 |
| Windows 测试触发 macOS Chrome/AppKit | CI 在 Windows 上跳过这些平台专属测试；macOS 跑全量，不得删除测试 |
| 公开仓出现私有提交号 | 用 `scripts/release/check_public_sanitization.py` 定位并从公开提交中移除；不要改写历史标签 |
