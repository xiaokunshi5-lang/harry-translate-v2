# 多平台发布运行手册

> 状态：Windows 尚未开工；本手册只定义 R01-R17 七阶段的阶段提交与最终单仓多平台发布流程。
> `ADR-024` 定义 Windows 从零建设，`ADR-025` 定义发布流水线，`ADR-026`
> 定义子代理路由，`ADR-027` 定义阶段候选与最终集成的分离。

## 1. 仓库与基线

- 唯一活动开发与发布仓：公开的 `harry-translate-v2`。
- Mac 稳定基线：`v2.0-r18.1-ready`，内部版本 `0.2.1`。
- Windows 基线：从当前 Mac 稳定源码开始，按 R01-R17 从零建设。
- 旧的 W1-W6 交付文档、旧 Windows 分支、旧 Windows 报告和旧 Windows 标签不作为计划、分支、验收或发布依据。
- Mac 历史标签只读；不得移动、删除或用新构建覆盖。
- 最终 Release 必须从同一源码仓同时提供 Mac 和 Windows 资产。

## 2. 阶段分支与提交

| 名称 | 用途 |
| :--- | :--- |
| `main` | 公开稳定分支，只接受已通过阶段门禁并经用户接受的变更 |
| `windows/stage-1-r01-r02` | 阶段一候选分支 |
| `windows/stage-2-r03-r05` | 阶段二候选分支 |
| `windows/stage-3-r06-r07` | 阶段三候选分支 |
| `windows/stage-4-r08-r09` | 阶段四候选分支 |
| `windows/stage-5-r10-r12` | 阶段五候选分支 |
| `windows/stage-6-r13-r15` | 阶段六候选分支 |
| `windows/stage-7-r16-r17` | 阶段七候选分支 |

执行规则：

1. 从最新 `main` 创建当前阶段分支。
2. 阶段内按轮次或逻辑变更做原子本地提交。
3. 自动门禁、文档同步和脱敏通过后，可上传阶段候选分支与草稿 PR 供 Windows
   真机验证；候选上传不是用户 Release 或最终阶段通过。
4. 当前阶段 S0/S1 修复可形成新的 candidate generation；每次源码或验证包
   变化必须产生新 commit、新 artifact SHA 和新报告哈希，禁止 force-push。
5. Windows 真机、独立验收、文档一致和用户接受全部通过后，才合并到
   `main`；合并是最终集成点。
6. 下一阶段必须从更新后的 `main` 重新创建分支，并确认工作树干净。
7. 禁止移动历史标签，禁止使用旧 `windows/wN` 或 `win-wN-ok` 命名，禁止
   创建阶段 Release。

## 3. 阶段门禁

每个阶段至少执行：

1. 该阶段对应 R 轮次文档的全部要求。
2. 前端、Python、Rust、契约、构建、性能和安全检查。
3. Mac 已验收行为零退化。
4. 当前阶段适用的 Windows Runner 构建、单测、Sidecar、NSIS 和便携包检查。
5. Markdown 链接、公开仓脱敏、个人路径扫描和 Gitleaks。
6. 阶段四栏报告：已完成、保持不变、尚未验证、已拒绝建议及理由。

阶段门禁未通过，不得合并到 `main` 或发布；Windows 真机项未完成，不得写成
已交付。草稿候选上传仅用于验证，不改变阶段状态。

## 4. 最终 Release

只有 R01-R17 七个阶段全部完成并获得用户验收后，才允许创建最终双平台正式 Release。

| 项目 | 要求 |
| :--- | :--- |
| Mac 资产 | 已验收的 `v2.0-r18.1-ready` DMG，或经重新构建并完成同等验收的新 DMG |
| Windows 资产 | NSIS 安装器、便携 ZIP、SHA-256 校验文件 |
| 元数据 | `BUILD-METADATA.json` 和 `SHA256SUMS.txt` |
| 发布说明 | 明确 Windows 真机验收、Mac 签名状态、R16 导出暂缓、WASAPI Process Loopback 待实施 |
| 标签 | 最终标签在阶段七验收后确定；不得提前创建或移动 |

资产建议命名：

- `HARRY.Translate_0.2.1_x64-setup.exe`
- `HARRY.Translate_0.2.1_x64-portable.zip`
- `HARRY.Translate_0.2.1_aarch64.dmg`
- `<asset>.sha256`、`SHA256SUMS.txt`、`BUILD-METADATA.json`

不得发布每阶段预发布标签，也不得用 W1-W6 轮次标签替代阶段门禁。

## 5. 签名与平台边界

### macOS

- 当前公开 R18.1 DMG 为 ad-hoc 签名且未公证。
- 保留 `hdiutil verify` 与 SHA-256 校验。
- quarantine 处理只允许针对单个 HARRY 应用，严禁建议关闭系统级 Gatekeeper。
- Developer ID 签名、公证和干净 Mac 无提示启动仍需凭据构建与人工验收。

### Windows

- 默认允许 `unsigned_local` 可复现构建。
- 可选 `WINDOWS_SIGN_THUMBPRINT` Authenticode 签名。
- 发布说明必须写明 SmartScreen 风险、SHA-256 校验和证书状态。
- 严禁建议关闭全局 Defender 或 SmartScreen。
- 用户入口使用 CMD `.bat` 与 PowerShell 5.1 `.ps1`；进程排查使用
  `Get-CimInstance Win32_Process`，不得调用已退役的 `wmic`。
- Windows 音频先支持 WASAPI 设备探测、Stereo Mix 或 VB-Audio Virtual Cable，
  缺失时回退麦克风；原生单应用 Process Loopback 仍待实施。
- 安装器使用 NSIS，最小运行环境需要 WebView2 Runtime；最终 Release 同时
  提供 NSIS 安装包与便携 ZIP。

## 6. 验证边界

| 环境 | 可以证明 | 不能证明 |
| :--- | :--- | :--- |
| Apple Silicon Mac | Mac 回归、共享前端/Python/Rust、DMG 构建与安装 | Windows Win32、WebView2、WASAPI、NSIS 真机行为 |
| `windows-2022` GitHub Runner | Windows 编译、单测、Sidecar、NSIS、便携包和冒烟 | 真实 GUI、多屏 DPI、音频硬件、安装卸载和 SmartScreen |
| Windows 10/11 x64 真机 | Win32、WebView2、DPI、WASAPI、安装卸载和用户体感 | 未提供商业证书的签名效果 |

发布说明必须使用准确状态：`Mac 已验证`、`Windows CI 已验证`、`Windows 真机已验证`、`尚未验证`、`暂缓实施`。

## 7. 发布前检查

```bash
git diff --check
python scripts/release/check_public_sanitization.py
bash tests/check_markdown_links.sh
gitleaks git --redact --no-banner .
```

同时确认：

1. 工作树干净。
2. 不包含 `.env*`、用户设置、日志、导出、构建产物或个人绝对路径。
3. Mac 历史标签和发布资产仍在。
4. Windows 安装包从当前验收提交构建。
5. 最终 Release 同时列出两个平台的资产和验证边界。

## 8. 回滚

1. 代码回滚到上一个已接受阶段或 Mac 稳定标签。
2. 不移动已有标签；失败重试使用新的版本标签和新的验收记录。
3. 不删除或覆盖已发布的历史 Mac 资产。
4. 若 Windows 资产失败，撤回该资产或发布新的修复版本，不改写旧标签。

## 9. 历史文件

`docs/releases/windows/W1.md` 至 `W6.md` 和 `docs/releases/DUAL_PLATFORM_v2.0.md` 仅为历史草案，不构成本手册的执行依据。正式 Windows 阶段报告在 R01-R17 对应阶段完成后新建。
