# CCR-014 日志按天滚动与脱敏诊断包重新入范围 —— 已批准（2026-12-14）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M18-BE-001](../issues/wave-18/M18-BE-001.md) / [M18-FE-001](../issues/wave-18/M18-FE-001.md)（Wave 18）
- **当前 Contract**：[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md)（日志与诊断）；[SSOT §4.5](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)
- **发现的问题**（人话）：[19 号增量裁决](../../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)把「日志按天滚动」与「一键导出诊断包」暂缓后，后端日志只写 `stderr`、Electron 只留内存环形日志、启动窗「打开日志目录」实际打开的是数据目录。用户报障只能靠截图，线上问题无法复盘。
- **是否已有 SSOT / PRD 支撑**：`YES` 但已被 19 号裁决暂缓——重新入范围必须由人工 CTO 作出新裁决。
- **建议变更（最小集）**：
  1. 后端日志按天滚动：`MC_DATA_DIR/logs/backend-YYYY-MM-DD.log`，保留 7 天、总量上限 50 MB，沿用现有 [logging.py](../../backend/app/core/logging.py) 的 `SecretRedactingFilter`（密钥脱敏不变）。
  2. Electron 主进程日志同样按天滚动（同一目录）。
  3. 一键导出**脱敏诊断包**（zip）：两份日志、版本与环境信息、设置快照（脱敏）、WS 事件计数；**不含**音频、转写正文、知识库正文与任何密钥（SSOT §4.5 约束）。
  4. 启动窗「打开日志目录」改为真实日志目录。
- **影响范围**：
  - 模块影响：`backend/app/core/logging.py`、`backend/app/main.py`、`frontend/electron/{main,backendManager}.ts`、新增诊断包导出模块；
  - API 影响：新增 1 个只读导出接口（或纯主进程本地打包，不经后端）；
  - Schema / DB 影响：无；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：设置页「系统诊断」新增导出入口；
  - 测试影响：脱敏断言（注入假密钥后导出包内不得出现）、滚动与清理逻辑。
- **是否涉及产品裁决**：`YES`（19 号裁决 #1 / #2 重新入范围）

---

## 1. 审批

- **人工 CTO**：**2026-12-14 批准**（指示开启 Wave 18，范围含本 CCR 的裁决条款）。
- **保护基线变更**：`docs/04-api/01-...md` 日志与诊断章节；19 号裁决需追加「重新入范围」记录。

## 2. 裁决条款

> 确认 19 号裁决第 1、2 项重新进入范围：后端与 Electron 日志按天滚动（保留 7 天 / 上限 50 MB）；提供一键导出脱敏诊断包，诊断包不得包含音频、转写正文、知识库正文与任何密钥（SSOT §4.5 约束作为验收项）。PRD §10 产品内指标、Rerank 等其余暂缓项保持不变。

## 3. 验证（待实现后补全）

Wave 18 实现与门禁见 [M18-BE-001 报告](../progress/2026-12-14/wave-18-observability/M18-BE-001_REPORT.md) / [M18-FE-001 报告](../progress/2026-12-14/wave-18-observability/M18-FE-001_REPORT.md)：后端单测 32 passed、e2e 2 passed、架构 5/5；全量门禁后端 389 passed、e2e 34 passed（0 skip）、前端 57 files / 297 passed。注入假密钥后诊断包内不出现；`MC_LOG_FILE_ENABLED=false` 时包内不含 `logs/`（fail-closed）。Electron 主进程日志与导出入口为主进程 / jsdom 单测，真实桌面 `NOT_EXECUTED`。

## 4. 回滚方案

- 关闭文件日志 Handler 回到 stderr-only；诊断包入口移除。无 Schema / 数据迁移。

## 5. 遗留

- 诊断包是否包含崩溃 dump、是否允许用户附加截图由后续裁决决定。
- 2026-12-14（Wave 18 落地，独立 Reviewer H-1 修复后）：诊断包 `logs/` 同时包含后端 `backend-*.log` 与 Electron 主进程 `electron-*.log` **两份日志**（其它前缀一律不进包），与本 CCR 条款一致。
- 2026-12-14 主控裁决：文件日志**默认开启**（写入前脱敏、仅落本机、7 天保留、可一键关闭；真实桌面验证并入 `M17-QA-003`）。理由与回滚见 [Wave 18 验收报告](../progress/2026-12-14/wave-18-acceptance/ACCEPTANCE_REPORT.md) §6。
