# Meeting Copilot（会议需求评审助手）v1.1.6 发布说明

- **发布版本**：`v1.1.6`（Wave 7：会议知识库会中作用域 / RAG 流式跟随滚动 / 版本化产品导览）
- **发布日期**：2026-11-24
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.1.5`（系统设置一键跨电脑加密导出/导入）之上合入 **PR `#53`** 与 **PR `#54`**，正式交付 Wave 7 全部 3 项核心体验升级；**零 SQLite Schema 迁移、零 WebSocket 协议破坏、零高风险开关变更**。

---

## 1. v1.1.6 核心新功能

### 📚 会中知识库作用域实时生效与默认记忆（M7-BE-001 / M7-FE-001）
- **会中动态切库立即生效**：新增 `PUT /api/v1/meetings/{meeting_id}/kb-scope`（CCR-001 批准），会议进行中勾选或取消知识库后经 300ms 防抖同步至当前会议持久化记录，后续新生成的解释、手动重新生成与会中追问均使用最新知识库范围；已完成与正在流式生成的卡片保持原作用域，不追溯改写。
- **默认作用域恢复链**：本机独立键 `mc.meeting.lastKbScope` 精确区分「从未设置」与「明确保存空数组（检索全部启用库）」；新会议按「上次使用 → `default` → 第一个启用库 → `[]`」回退，已删除/停用库自动过滤并轻提示；打开已有会议始终以会议持久化 `kb_ids` 为权威作用域。
- **反乱序与失败回滚**：基于请求序号确保快速连续勾选时仅最后一次响应生效，失败自动回滚到最近一次已同步作用域；全部知识库停用时展示非阻塞提示，不拦截开始会议或回放。

### 📜 RAG 流式输出分区块跟随滚动（M7-FE-002）
- **分区块智能跟随**：新增 `useStreamingFollowScroll` 并接入解释卡片流与右侧追问面板——新解释卡片对齐标题、`talk → logic → relation → questions` 区块切换对齐新区块标题、同区块流式输出跟随当前区块底部、`rAF` 节流并尊重 `prefers-reduced-motion`。
- **用户意图优先**：手动上滑立即暂停自动跟随并显示「有新内容 · 回到最新」浮动按钮，绝不强行拉回；点击按钮或自行回到底部附近后恢复跟随；流式结束停止滚动；两路并发解释固定跟随最新活跃段，支持点击卡片切换跟随目标。

### 🧭 版本化 6 页产品导览与帮助中心（M7-FE-003）
- **首次安装与版本更新自动展示**：通过 Electron Preload 只读 `getAppVersion` IPC 获取应用版本，独立记录 `mc.ui.tourSeenVersion`；首次安装或版本更新后的首次启动自动展示 6 页产品导览（离线矢量产品示意图 + 编号标注 + 方向键 / Esc / 焦点陷阱），同一版本完成或跳过后不再弹出；首次配置向导优先于产品导览。
- **顶栏帮助中心随时重看**：顶栏新增「帮助」入口，支持随时重看产品导览（不改变已看版本记录）、查看快捷键速查、本地安全与隐私承诺以及常见问题。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.1.6-x64.exe` 与 `SHA256SUMS.txt`（已安装旧版可直接覆盖升级，默认完整保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库、配置与历史会话数据；升级后首次启动将自动展示一次新版产品导览）。
2. 建议在 PowerShell 中核对校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.1.6-x64.exe -Algorithm SHA256
   ```
3. **关于未签名提示（Windows SmartScreen）**：本版本默认未附加付费 Authenticode 证书，首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **架构静态门禁** | **PASS（5/5，0 违规）** | `python tools/check-architecture.py` 5/5 规则 0 违规（含 `NO_CROSS_DOMAIN_IMPORT` 与 `NO_RENDERER_NODE_IMPORT`） |
| **后端单测 & 集成** | **PASS（192 / 192）** | `pytest backend/tests -q` 全绿（含 `test_meeting_kb_scope.py` 4 项） |
| **跨进程 E2E** | **PASS（23 / 23，0 skip）** | `pytest e2e -q` 全绿（含 `test_m7_kb_scope_smoke.py` 真实子进程会中切库与错误契约验证） |
| **前端检查与构建** | **PASS（157 / 157）** | `typecheck` 0 错；`vitest run` 33 文件 157 用例全绿；`vite build` + `tsc -p tsconfig.electron.json` 通过 |
| **冻结后端真冒烟 & 桌面实测** | **PASS** | `scripts/build-win-installer.ps1` 含 `smoke_frozen_backend.py` 真冒烟通过；人工 CTO 已完成 Windows 桌面端实际体验验收 |
