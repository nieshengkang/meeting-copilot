# Wave 17 研发计划（流式失败态与重试复位 × 有效命中判定 × 腾讯时间锚点 × 版本感知检索 × 冻结冒烟导出项）

- **状态**：`DONE`（2026-12-12 人工 CTO 批准本规划、CCR-015、CCR-016 与 OD-038；八项开发与收口验收完成，已推送并开 PR #103；证据见 [ACCEPTANCE_REPORT.md](progress/2026-12-12/wave-17-acceptance/ACCEPTANCE_REPORT.md)；`M17-BE-002` AC-1 未达成，见报告 §4 与 `OD-040`）
- **基线版本**：`v1.10.0`（`main = develop = v1.10.0`；Wave 16 已发布，`DONE 63`）
- **上位依据**：[SSOT §4.3 ~ §4.4](../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) · [PRD §5.5 / §5.6 / §11](../docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md) · [19 号增量裁决](../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)（不变） · [Wave 16 验收报告 §8](progress/2026-12-12/wave-16-acceptance/ACCEPTANCE_REPORT.md)
- **契约与后端影响**：Contract 04 新增可选字段 `attempt`（[CCR-015](ccr/CCR-015-explain-attempt-and-reset.md)）；解释链路「有效命中」规则变更（[CCR-016](ccr/CCR-016-effective-hit-definition.md)，产品裁决）；**零 SQLite Schema 迁移**（保持 `SCHEMA_VERSION = 6`）、零新增第三方依赖
- **来源**：PR #99 独立 Reviewer 审查（High H3）、`M16-QA-001` 评测发现（无命中类泄漏 / 版本混淆）、`M16-BE-003` Spike 报告（腾讯重连锚点缺陷）、`v1.10.0` 发布过程（冻结冒烟导出项为一次性核验）
- **不在本波**：真机与真实 Key 补充验收登记为 [`M17-QA-003`](issues/wave-17/M17-QA-003.md)（BACKLOG，由人工 CTO 另行安排）

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **流式失败态与重试复位（`M17-FE-001` → `M17-BE-001` + `M17-FE-002`）**
   - 纯前端先行：首次解释失败清空半截正文并显示失败态；regenerate 失败保留上一版、进行中不拼接旧文本。
   - 契约部分：`explain.delta` / `explain.done` / `error` 增加 `attempt`，前端按 attempt 复位，主备切换不再重复（需 CCR-015）。
2. **无命中「有效命中」判定（`M17-BE-002`）**
   - 现状 [main.py](../backend/app/main.py) 的 `bm25_score > 0.0 or vector_score >= 0.28` 在中文分词下几乎恒真，无命中类泄漏率 1.0；改为「向量阈值 **或** 词法实词命中数 + 得分比」判定（需 CCR-016），用 `tools/eval` 的 `no_hit` 类守回归。
3. **腾讯 ASR 重连 / 恢复后的时间锚点（`M17-BE-003`）**
   - `send_frame` 不再丢弃 `timeline_ms`；每个发送突发（新会话 / 恢复后首帧）建立 base，结果时间 = base + 引擎时间；修复重连后时间戳回退到 0 与暂停漂移。
4. **版本感知检索（`M17-BE-004`）**
   - 版本键解析 + 文档族归一 + 同族版本加权（显式版本查询优先，否则最高版本优先）；零 Schema、零契约字段变更。
5. **冻结冒烟第 12 项：导出链路（`M17-QA-001`）**
   - 把 `v1.10.0` 发布时的一次性导出核验纳入 `scripts/smoke_frozen_backend.py`。
6. **全量门禁回归与验收归档（`M17-QA-002`）**

### Out of Scope（严禁越界）

- 不做真机与真实 Key 验收（`M17-QA-003`）；
- 不做 VAD 门控 / 通用时间映射层、本地 ASR、MCP、日志诊断包、屏幕 OCR（`CCR-011 ~ CCR-014` 仍为草案）；
- 不做 Rerank、文件夹导入、自定义 System Prompt、按块裁剪、PRD §10 产品内指标（19 号裁决仍然有效）；
- 不升 `SCHEMA_VERSION`；不修改 SSOT / PRD 原文；不新增第三方依赖；不触碰 `frontend/electron/{secretStore,backendManager,settingsTransfer,systemProxy}.ts`；
- 不做引用条目的「旧版本」UI 标注（需 CitationItem 契约字段，留后续）；
- 向量阈值 `θ_v` 本波不改默认值（标定依赖真实 Embedding 基线，见 `M17-QA-003`）。

## 2. 任务队列

| Issue | 角色 | 优先级 | 状态 | Allowed Modules | Forbidden Modules | 依赖 | 核心交付物 |
|---|---|---|---|---|---|---|---|
| [M17-FE-001](issues/wave-17/M17-FE-001.md) | Frontend | P0 | `DONE` | `frontend/src/stores/meetingStore.ts`、`frontend/src/components/meeting/ExplainCardStream.tsx`、`frontend/src/components/meeting/FloatingOverlayView.tsx`（复审 M3 授权）、`frontend/src/types/contract.ts`、`frontend/tests/**` | `frontend/electron/**`、`backend/**` | 无 | 失败态 + regenerate 快照 |
| [M17-BE-001](issues/wave-17/M17-BE-001.md) | Backend | P0 | `DONE` | `backend/app/domain/explain/service.py`、`backend/tests/test_explain_api_and_ws.py`、`e2e/test_m4_*`（契约已由主控按 CCR-015 修订） | `backend/app/api/**` 其余路由、`frontend/**`、`docs/00-ssot/**`、`docs/01-prd/**` | CCR-015 获批 | `attempt` 字段与递增 |
| [M17-FE-002](issues/wave-17/M17-FE-002.md) | Frontend | P0 | `DONE` | 同 `M17-FE-001` | 同上 | `M17-BE-001` | 按 attempt 复位 |
| [M17-BE-002](issues/wave-17/M17-BE-002.md) | Backend | P0 | `DONE` | `backend/app/main.py`、`backend/app/domain/kb/**`、`backend/tests/test_explain_segmenter_and_rag.py`、`backend/tests/test_kb_*.py`、`tools/eval/**`、`tools/test_retrieval_eval.py`（`e2e/test_m4_*` 仅运行） | `backend/app/api/**`、`frontend/**`、`docs/00-ssot/**`、`docs/01-prd/**` | CCR-016 获批 | 有效命中判定 + 评测回归 |
| [M17-BE-003](issues/wave-17/M17-BE-003.md) | Backend | P0 | `DONE` | `backend/app/providers/tencent_asr.py`、`backend/tests/test_realtime_audio_and_asr.py`、`backend/tests/test_asr_hotwords_and_qwen3.py` | `backend/app/api/**`、`frontend/**`、`backend/app/providers/{dashscope,volcengine}_asr.py` | 无 | 突发锚点 + 回归 |
| [M17-BE-004](issues/wave-17/M17-BE-004.md) | Backend | P1 | `DONE` | `backend/app/domain/kb/{search,service,parser}.py`、`backend/app/storage/kb_repo.py`（只读辅助）、`backend/tests/test_kb_*.py`、`tools/eval/**`、`tools/test_retrieval_eval.py`、`e2e/test_m2_*` | `backend/app/api/**`、`frontend/**`、`backend/app/storage/database.py`（Schema） | OD-038 裁决 | 版本键 / 文档族 / 加权 |
| [M17-QA-001](issues/wave-17/M17-QA-001.md) | QA | P0 | `DONE` | `scripts/smoke_frozen_backend.py`、`scripts/acceptance/**`、`docs/07-testing/**` | `backend/app/**`、`frontend/src/**` | 无 | 冻结冒烟 12 项 |
| [M17-QA-002](issues/wave-17/M17-QA-002.md) | QA | P0 | `DONE` | `planning/progress/<date>/wave-17-*/**`、`e2e/**`（仅补测试） | 业务代码实现 | 前 7 项 | 门禁全绿 + 验收报告 |
| [M17-QA-003](issues/wave-17/M17-QA-003.md) | QA / 人工 CTO | P1 | `BACKLOG` | — | — | 人工安排 | 真机与真实 Key 验收 |

**专题开发分支（获批后创建）**：`feat/wave-17-streaming-hit-anchor-version`（独立 worktree）

## 3. 质量门禁（Definition of Done）

1. `python tools/check-architecture.py` 5/5 0 违规；`python -m unittest discover -s tools -p "test_*.py"` 全绿；
2. `pytest backend/tests`、`pytest e2e -v -rs`（0 skip）、前端 `typecheck / test / build` 全绿；
3. 失败态：首次失败不展示半截正文；regenerate 失败保留上一版；主备切换无重复（attempt）；
4. 有效命中：`tools/eval`（Mock）`no_hit` 泄漏率降到 0，`single_hop` / `multi_hop` recall@5 不低于基线（0.963 / 0.812）；
5. 腾讯锚点：重连 / 恢复后结果时间单调且落在会议时间轴上；现有腾讯协议测试不回归；
6. 版本感知：评测中「期望版本排第 1」提升且 recall@5 不下降；显式版本查询优先；
7. 冻结冒烟 12/12；验收报告标注 Mock / Real 边界与 `NOT_EXECUTED`（真实腾讯 / LLM / Embedding 链路）。

## 4. 待人工裁决项与 CCR 清单

| CCR / OD | 主题 | 产品裁决 | 状态 |
|---|---|---|---|
| [CCR-015](ccr/CCR-015-explain-attempt-and-reset.md) | `explain.delta` / `done` / `error` 增加 `attempt` | `YES`（契约字段） | 已批准（2026-12-12） |
| [CCR-016](ccr/CCR-016-effective-hit-definition.md) | 解释链路「有效命中」定义 | `YES`（产品规则） | 已批准（2026-12-12） |
| `OD-036` | attempt / reset 契约 | — | CLOSED |
| `OD-037` | 有效命中定义与阈值归属 | — | CLOSED |
| `OD-038` | 版本偏好语义（显式版本优先 / 否则最高版本优先） | — | CLOSED |
| `OD-039` | 真机与真实 Key 验收排期 | — | OPEN（记录） |
| [CCR-017](ccr/CCR-017-lexical-hit-ratio.md) | 词法命中门槛随查询实词数伸缩 | `YES`（产品规则） | 草案，待 CTO 裁决（`OD-040`） |

## 5. 后续波次候选（仅登记，不在本波）

| 候选 | 前置 |
|---|---|
| 通用时间映射层 + VAD 门控 | CCR-011 正式条款 + 真实 Key 标定 |
| 本地 ASR 兜底档 / 本地只读 MCP / 日志滚动 + 诊断包 | CCR-012 / 013 / 014 裁决 |
| 会议结束全局声纹重聚类 | Schema v7 |
| 需求演进时间线 / 未决问题追踪 | 新表 + 新页面 |
| 引用条目「旧版本」标注 | CitationItem 契约字段 |
| 向量阈值 `θ_v` 标定 | 真实 Embedding 基线（`M17-QA-003`） |

## 6. 风险与回滚

| 风险 | 缓解 | 回滚 |
|---|---|---|
| 有效命中规则过严导致漏命中 | 评测集守 recall@5；阈值常量集中、可调 | revert |
| attempt 字段影响悬浮窗 / 历史回看 | 字段可选，缺省视为 1 | revert |
| 腾讯引擎时间语义未在真实链路验证 | 假 WS 单测覆盖重连 / 恢复；真实标定列入 `M17-QA-003` | revert |
| 版本加权挤掉跨族高相关片段 | 评测集守 recall；boost 幅度可调 | revert |
| 冻结冒烟新增项引入不稳定 | 超时参数化；可单独跳过 | 移除该检查 |
