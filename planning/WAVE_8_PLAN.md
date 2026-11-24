# Wave 8 研发计划（交互重设计 P0：主控重构 / 托盘防丢录 / 悬浮窗升级 / 全局快捷键）

- **状态**：`IN_PROGRESS`（2026-11-24 人工 CTO 批准，正在专题分支 `feat/wave-8-p0-ux-redesign` 执行）
- **基线版本**：`v1.1.6`（`develop` / `main` 已包含 Wave 7）
- **上位裁决**：[12-Wave8-交互重设计P0增量裁决-v1.0.md](../docs/01-prd/12-Wave8-交互重设计P0增量裁决-v1.0.md)
- **后端影响**：零后端 API Contract / SQLite Schema / WebSocket 破坏，纯前端 + Electron 主进程/Preload 增量。

---

## 1. 任务拆分

| Issue | 优先级 | 交付范围 |
|---|---|---|
| `M8-FE-001` | P0 | 废除 360° 圆盘，会议顶栏固定控制组 + 模拟回放下拉 + 结束二次确认（确认前不断录）+ 后台自动生成纪要与 Toast/通知直达 |
| `M8-FE-002` | P0 | `TopStatusBar` 跨页全局录音态胶囊（红/琥珀 + 计时 + 一键返回）+ `App.tsx` Keep-Alive 保活 `MeetingPage` |
| `M8-FE-003` | P0 | Electron 系统托盘（4 态菜单）、主窗点 `×` 最小化托盘、录音中退出强拦截、异常/纪要完成系统原生通知 |
| `M8-FE-004` | P0 | 悬浮窗升级：默认 `setContentProtection(true)` 防共享隐身、单卡翻页 `[‹] N/M [›]` + 未读回最新、`📌` 标疑、内联出处预览、滑出快问抽屉、`260×40` 折叠胶囊、`360/520px` `@container` 自适应、窗口位置记忆 |
| `M8-FE-005` | P0 | 6 组 `Alt+Shift+*` 系统级全局快捷键 + 兼容别名 + 设置页自定义录制与冲突检测 |

---

## 2. 质量门禁

- `python tools/check-architecture.py`：5/5 规则 0 违规（严守 `NO_RENDERER_NODE_IMPORT`）
- `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` 全绿
- `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` & `e2e -q` 零回归
- 证据归档至 `planning/progress/2026-11-24/wave-8-p0-ux-redesign/E2E-REPORT.md`
