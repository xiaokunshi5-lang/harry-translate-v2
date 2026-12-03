## 本轮/本 PR

- 轮次：W1 / W2 / W3 / W4 / W5 / W6 / 发布基础设施 / 其他
- 关联计划文档：
- 回滚锚点：

## 1. 做了什么

<!-- 新增/修改的文件、关键类与函数、平台隔离守卫位置。 -->

## 2. 验证结果

### 已在 macOS 宿主执行

- [ ] Python 全量 / 核心回归
- [ ] 前端 typecheck / Vitest / build
- [ ] Rust test / build
- [ ] 打包静态检查（`build_sidecar.py --check`、`verify_package_smoke.py --check`）

### 已在公开仓 CI 执行

- [ ] Frontend
- [ ] Hygiene
- [ ] Windows 测试与打包（仅 `windows/**` 分支/PR 触发）

### 待 Windows 10/11 x64 真机执行

<!-- 列出本轮尚未在真实 Windows 主机验证的项。 -->

## 3. 风险与阻塞

<!-- 端口、声卡环回、混合 DPI、SmartScreen、证书等。 -->

## 4. 发布与脱敏

- [ ] 未提交 `.env`、用户配置、日志、导出或构建产物
- [ ] 未新增私有提交号、checkpoint 标签、个人主目录路径
- [ ] 如本轮需要发布，已填写 `docs/releases/windows/WN.md`
- [ ] 不移动任何历史标签
