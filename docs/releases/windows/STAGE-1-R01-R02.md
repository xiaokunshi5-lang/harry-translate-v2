# Windows Stage 1 Candidate Report: R01-R02

> **状态**：自动门禁通过，Windows 10/11 x64 真机待验证，用户尚未接受
> **日期**：2026-12-04
> **分支**：`windows/stage-1-r01-r02`
> **source_commit**：`7e00c887fc9edc2c5852899dd8d5e28206ecb3b1`
> **artifact_commit**：`7e00c887fc9edc2c5852899dd8d5e28206ecb3b1`
> **docs_commit**：本报告所在提交；完整 SHA 由草稿 PR 阶段卡记录
> **generation**：5

本报告记录 Windows R01-R02 的候选状态。候选上传不等于阶段通过、Windows
真机通过、合并到 `main` 或用户 Release；本轮没有创建阶段标签。

## 阶段卡

| 字段 | 值 |
| :--- | :--- |
| Stage ID | `windows-stage-1-r01-r02` |
| R 轮次范围 | `R01-R02` |
| PR 状态 | 草稿候选；不自动合并 |
| CI 范围 | macOS 回归 + `windows-2022` Stage 1 契约检查 |
| 验证包 | `windows-stage-1-r01-r02-validation-generation-5.zip` |
| 验证包大小 | `30,419` 字节 |
| `artifact_sha256` | `2965b2ba2634fb95085648bbefab72fac059796716a4ed017de702f33c9c306a` |
| 已作废 generation 1 | `f8c654bcbc72fee2bcfecdc7c34628a633eab79c2148009ea5e43966f07986e1` |
| 已作废 generation 2 | `36cbad3be81b0c9ace647c86db53b067557f8f369c19706e2dd5d18bfa98e536` |
| 已作废 generation 3 | `1220e2a11185821071a6d9f536c2cb79bd58a86888a5e7711113c1ce58ad65ce` |
| 已作废 generation 4 | `7d9b8a38b00d3eb96b3a420da796ca701bfca5c319728f560b4190fb73ab7243` |
| `report_sha256` | Windows verifier 回传原始 `validation-report.zip` 并复算后填写 |
| 阶段标签 | 无 |
| Release | 无 |
| 最终合并 | 未发生 |

验证包生成命令：

```bash
.venv-v2/bin/python scripts/release/build_windows_stage_validation.py \
  --stage 1 \
  --source-commit 7e00c887fc9edc2c5852899dd8d5e28206ecb3b1 \
  --output release/windows-stage-1-r01-r02-validation-generation-5.zip
```

验证包内含 `BUILD-METADATA.json`、`SHA256SUMS.txt`、
`validation-cases.json`、Windows 验证入口，以及固定提交中的回滚脚本、
Python 看门狗和项目契约。Windows verifier 只运行临时 Git 夹具，不读取真实
`.env`、密钥、音频、截图或用户目录。

## 已完成

- R01：补齐 `.gitattributes` 双平台行尾规则、Windows
  `rollback.ps1` / `rollback.bat`、显式目标保护、受保护资产白名单、
  `rescue/head_*` 与 `rescue/wip_*` 防灾分支，并修复 POSIX 回滚对已跟踪
  保护资产的恢复。
- R02：加入纯标准库 `watchdog_gate.py`，镜像退出码 `0, 101..108`，
  支持 Windows 解释器路径适配、`--self-test`、测试防作弊和 3% 性能门禁。
- 更新 Windows 七阶段契约、`ADR-024` 至 `ADR-027`、公开发布索引和
  Windows 分阶段真机验证流程。
- 新增可复现 Stage 1 验证包生成器、Windows PowerShell/CMD 验证入口和
  CASE 清单；验证包与包内 SHA-256 清单均已校验。
- generation 5 修复独立验收发现的证据缺口：验证器强制 Windows AMD64，
  报告 JSON 写入架构；回滚 CASE 同时覆盖 `.agents`、`scripts` 和
  `glossary_bank` 中已跟踪但未提交的修改；包内未列出的额外文件会被拒绝。

## 自动证据

| 门禁 | 结果 |
| :--- | :--- |
| Python 全量（最终源码提交） | `297 passed, 544 subtests passed` |
| Python 核心回归 | `120 passed, 101 subtests passed` |
| R01/R02 定向测试 | `20 passed, 93 subtests passed` |
| 阶段验证工具定向测试 | `4 passed, 10 subtests passed` |
| 前端 TypeScript | PASS |
| 前端 Vitest | `83 passed`，16 个测试文件 |
| 前端 Vite build | PASS |
| Rust 测试 | `31 passed` + 集成测试 `2 passed` |
| Rust custom-protocol build | PASS |
| Mock smoke | PASS |
| Ruff / compileall | PASS |
| Markdown 链接与围栏 | PASS |
| 公开脱敏检查 | PASS |
| Gitleaks | 79 个提交、约 8.64 MB，无泄漏 |
| Sidecar 静态检查 | `SIDECAR-CHECK PASS`，250 词 |
| 包结构静态检查 | `PACKAGE-CHECK PASS` |
| macOS 打包 dry-run | PASS，`adhoc_local`，未公证 |
| Python 看门狗 | 门禁 0-5 全绿；`0.000640 -> 0.000630 ms` |
| Bash 看门狗兼容入口 | 门禁 0-5 全绿；`0.000640 -> 0.000597 ms` |
| Stage 1 验证包生成器 | `STAGE VALIDATION CHECK PASS` |
| Stage 1 ZIP 完整性 | `unzip -t` PASS；包内 SHA-256 逐文件 PASS |

性能门禁保持 `BENCH_THRESHOLD=3`、`PERF_CRITICAL=1`，没有豁免或放宽。
Bash 兼容入口曾出现一次 `0.000669 ms` 的边缘失败；随后在未改阈值、未改
热路径的情况下重跑为 `0.000653 ms`。该失败保留在过程记录中，不作为
通过证据。

## 保持不变

- macOS 已验收行为、`v2.0-r18.1-ready` 安装状态和历史标签不变。
- `MAX_OVERLAY_WINDOWS=1`、单主字幕会话和单活跃上游 Qwen WebSocket 不变。
- 50 ms 音频切片、有界队列、零客户端停推和 250 ms `session.finish` 不变。
- 250 词、4096 B 默认 / 6144 B 硬上限、零 Token/`usage`/费用统计不变。
- 零字幕标红、零 UI 音效、`qwen3.8*` 零顶层 `turn_detection` 不变。
- MD/SRT/JSON 用户侧下载/打开仍暂缓，不计为已交付。

## 尚未验证

- Windows 10/11 x64 物理机尚未执行 generation 5
  `windows-stage-1-r01-r02-validation-generation-5.zip`。
- PowerShell 5.1 / `cmd.exe` 真机回滚、保护资产与 Python 3.12 看门狗
  自检尚未形成 Windows verifier 报告。
- `windows-2022` GitHub Runner 结果需在候选分支推送后由 CI 生成。
- 独立验收、文档一致性签收和用户接受尚未完成。
- Windows 客户端、WASAPI、Win32/WebView2、NSIS 和便携包不属于阶段一
  交付，当前均未实现或未验证。
- 本阶段没有阶段标签、正式评审、Release 或 `main` 合并。
- generation 1 至 generation 4 验证包均已因源码提交或验证覆盖变化而
  作废，不得与 generation 5 的证据或报告混用。
- generation 4 的已收到报告缺少 x64 架构证明、未覆盖已跟踪受保护文件回滚，
  且只回传了解压文件；该报告不能用于本次合并。

## 已拒绝建议及理由

- 拒绝把 macOS 或 Runner 通过写成 Windows 真机通过；Windows 物理机证据
  不可替代。
- 拒绝在真机通过、独立验收和用户接受前合并 `main`、创建阶段标签或发布
  Release。
- 拒绝沿用旧 W1-W6 分支、报告、标签或 Release 作为阶段一依据。
- 拒绝恢复无参盲滚、悬空 stash、已退役进程命令、无退避原子替换或测试
  跳过。
- 拒绝放宽 3% 性能门限来消除微基准噪声；失败时按同阈值重跑并记录。
- 拒绝把验证包、本地基线、原始验证报告或用户运行态提交到 Git。

## 推送状态

- 本地提交按“阶段校验文档”“可复现验证工具”“最终同步报告”拆分。
- 按 `ADR-027`，只向 `windows/stage-1-r01-r02` 执行一次候选推送。
- 推送后只创建草稿 PR，不合并、不打标签、不发布 Release。
- 下一阶段必须等待本阶段真机、独立验收和用户接受，并从更新后的 `main`
  重新创建分支。
