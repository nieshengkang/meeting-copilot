# Meeting Copilot `v1.13.3` 发布说明

- **发布日期**：`2026-12-25`
- **安装包**：`Meeting-Copilot-Setup-1.13.3-x64.exe`（Windows x64 NSIS，**`274,938,199` 字节 / `262.20 MB`**）
- **SHA-256**：`9CFC0A61CC5D3ED075D7807FD13D3CF70C738E5D6E76B54945BA12272711A246`
- **SHA-512（Base64）**：`ay7ljzSPTfyn2UzrBcESURcY/7W4xbgfBrow1sm5aUMExZawH/4eTscPCR9LRpeK1u/+pUW9EJ0JU1b235uAaw==`
- **BlockMap**：`Meeting-Copilot-Setup-1.13.3-x64.exe.blockmap`（`287,351` 字节）
- **签名与自动更新状态**：`AuthenticodeSignature: NotSigned`（`OD-042` 待外部证书）；`app-update.yml url: ""`（`OD-041` 待公开静态更新源，客户端 fail-closed 禁用自动更新请求）；本次仅本地构建，未上传 GitHub Release。

---

## 1. 本次更新内容（合入 PR `#139` / `#140` / `#141`）

1. **实时解释默认手动触发 + 小齐风 MCP 设置页（[PR #139](https://github.com/nieshengkang/meeting-copilot/pull/139)，`CCR-023`）**：
   - `auto_explain` 默认关闭，支持增量「立即解释」，设置页提供「自动生成人话解释」开关；
   - 新增「MCP / 智能体接入」分类页，展示水流式连接拓扑、`tools/list` 工具列表及多客户端配置片段。
2. **会后自动重置工作台并回到欢迎页（[PR #140](https://github.com/nieshengkang/meeting-copilot/pull/140)）**：
   - 会议结束并生成纪要后自动清空当前工作台视图并切回欢迎页（不改写首次引导持久化标记）；返回工作台可见干净空态，新开会议自动收起欢迎页。
3. **「系统设置」五分类页扁平重构（[PR #141](https://github.com/nieshengkang/meeting-copilot/pull/141)）**：
   - 重做 **网络 / 音频与采集 / 解释与分段 / 外观与快捷键 / 系统诊断与安全** 视觉、分组与文案，统一为单层 `SettingsSurface` + `1px` 分割线 + 左标签右控件设置行（No Card-in-Card，去工程黑话与装饰图标）；
   - 拆分为 `SettingsSectionLayout.tsx` 及 4 个独立面板组件，`SettingsPage.tsx` 净减约 990 行；新增 `design-system/meeting-copilot/pages/settings.md` 与 `09~13` 参考概念图；
   - 「模型与服务商」与「MCP / 智能体接入」保持原布局不变，零 API/Schema/依赖变更。

---

## 2. 验证结果

- **架构门禁**（`python tools/check-architecture.py`）：**`PASS`**（5 条规则，0 skipped，0 violations）
- **合并前 `develop` 全量 CI**：
  - PR `#139`（run `51701601352`）：**`7/7 success`**
  - PR `#140`（run `51701685590`）：**`7/7 success`**
  - PR `#141`（run `51701705194`）：**`7/7 success`**
- **版本升级回归**：`npm --prefix frontend run typecheck` **PASS**；`tests/wave15LoadingAndFirstLaunch.test.tsx` + `tests/wave21StopThenSummary.test.tsx` **`25/25 PASS`**。
- **冻结后端冒烟**（`scripts/smoke_frozen_backend.py`）：**`12/12 PASS`**（`server.ready in 3.11s`，`version=1.13.3`，`backend=wasapi`，`diarization_backend=sherpa_onnx`，`.docx/.pdf/.xlsx`、多格式导出与 `401`、火山豆包 & 百炼、用量统计全通过）。
- **包内 MCP 启动器**：`win-unpacked\resources\meeting-copilot-mcp.cmd` 校验存在。
- **更新资产一致性校验**（`verify-update-assets.ps1`）：**`PASS 12 / FAIL 0 / WARN 0 / SKIP 2`**（安装包、`blockmap`、`latest.yml`、`SHA256SUMS.txt` 三者一致）。

---

## 3. 升级与 Anti-Fake 说明

- **直接覆盖安装**：运行 `frontend/release/Meeting-Copilot-Setup-1.13.3-x64.exe` 可无损覆盖升级旧版本，保留 `%APPDATA%\Meeting Copilot\` 下密钥、配置与历史数据。
- **验证边界**：安装包未签名（`OD-042`），首次运行 Windows SmartScreen 可能提示，请核对 SHA-256 后运行；本次未执行新打包 `v1.13.3` `.exe` 的真机云端 Key / 声卡实机抽检与 GitHub Release 上传。
