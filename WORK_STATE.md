# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.1）`
- **MODE**: `FULL`
- **STATE_VERSION**: `15.0`
- **UPDATED_AT**: `2026-11-23`
- **CURRENT_PHASE**: `V1_1_1_RELEASED`
- **CURRENT_STATUS**: `V1_1_1_PUBLISHED_TO_MAIN_AND_TAGGED`
- **VERIFIED_BASELINE**: `develop & main 已同步发布 v1.1.1（累计 PR #1~#38 全部合入，18/18 Issue DONE + RAG 证据截断与边界/冲突专项修复）；全量自动化（188 BE + 116 FE + 21 E2E 0 skip + 5 Arch 0 violations）+ 真实阿里云百炼 qwen-plus / text-embedding-v4 24 题 PRD 验收 R2（23/24 95.8%，Hit@5 100%，Q1 PASS，Q5 4/4 PASS，Q4 3/3 PASS，Q20 PASS，Q6 3/4 冲突披露）已获人工 CTO 批准发布 main`
- **NEXT_PHASE**: `v1.1.1 正式运行；后续可按需推进检索 Top1 排序优化、Q6 确定性冲突检测加固、Windows 安装包打包签名（electron-builder）或 M7 离线声纹聚类增强`
- **CURRENT_AUTHORIZATION**: `已获人工 CTO 正式批准将 develop（PR #37 + PR #38）合入 main 并发布 v1.1.1`

---

## 1. 当前结论与交付状态

- **`v1.1.1` 正式版（`main`）**：已发布、打 `v1.1.1` 标签并创建 GitHub Release；在 `v1.1.0`（`18/18 DONE`，M1~M5 + Wave 6 企业级 UI/UX 重构）基础上完成两项后端 RAG 核心修复，**零 API Contract / SQLite Schema / 前端 / 分块参数破坏**：
  - **PR `#37`（Query-Aware & Markdown-Table-Aware Evidence）**：拆分 UI 紧凑引用摘要（`<=200` 字）与 LLM 富证据窗口（Ask `2700` 字 / Explain `2150` 字 Header-inclusive 预算），支持超长单单元格键值表与多行表保表头提取，彻底修复长块后半段（如 15:00 口径规则）被前 160 字截断导致的误拒答。
  - **PR `#38`（Q5/Q6 Boundary & Conflict Hardening）**：高相关 `#4/#5` 命中复用预算余量至 `480` 字（无关噪声仍锁 `160` 字）、无引号复合词干提取与数字/HTML 边界防误伤、追问 `temperature=0.0` 与「口径冲突披露铁律 / 数值边界核对」Prompt 加固。
- 总目录计数：**`DONE 18 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` & `v1.1.0` 正式发布** — [RELEASE_NOTES_v1.0.0.md](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [RELEASE_NOTES_v1.1.0.md](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md)
- `2026-11-23`：**`v1.1.1` RAG 证据提取与边界/冲突修复正式发布（`main` + Tag + GitHub Release）** — [RELEASE_NOTES_v1.1.1.md](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)

## 3. 运维与启动速查

- **Windows 一键启动**：双击仓库根目录 `start-desktop.bat`（自动挂载 `backend/.venv` 与本地回环代理绕过）。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.1.1`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
