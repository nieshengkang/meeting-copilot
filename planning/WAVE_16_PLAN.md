# Wave 16 研发计划（真流式解释 × 多格式导出 × 检索评测基线 × 静音门控验证）

- **状态**：`DONE`（2026-12-12 人工 CTO 批准本规划、CCR-009 与 CCR-010；五项开发与收口验收完成，改动在 worktree `wt-wave-16` / 分支 `feat/wave-16-streaming-export-eval`，已提交 PR #99；证据见 [ACCEPTANCE_REPORT.md](progress/2026-12-12/wave-16-acceptance/ACCEPTANCE_REPORT.md)）
- **基线版本**：`v1.9.0`（`main = develop = v1.9.0`，57 个历史 Issue 全绿收口，`OD-001 ~ OD-029` 全部关闭）
- **上位依据**：[SSOT §4.3 ~ §4.4](../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) · [PRD §5.5 / §5.9 / §5.10 / §9](../docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md) · [19 号增量裁决](../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)
- **契约与后端影响**：Contract 04 修订 1 处（`explain.delta` 语义澄清 + 超时口径）、Contract 05 新增转写导出接口与纪要导出 `format` 参数；**零 SQLite Schema 迁移**（保持 `SCHEMA_VERSION = 6`）、**零新增第三方依赖**
- **来源**：2026-12-12 本地代码盘点 + GitHub 同类项目对标（会议助手 16 / RAG 18 / ASR·声纹·桌面生态 32）；后续波次候选见 §5

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **真·流式解释与超时口径修正（`M16-BE-001`，P0）**
   - 现状：[explainer.py](../backend/app/domain/explain/explainer.py) 收齐 LLM 全量输出后才把四块各切 2 段发 `explain.delta`，PRD §2.1 G1「≤ 5 秒开始流式输出」与 §5.5「首 token ≤ 3 秒」在真实链路上不成立；[service.py](../backend/app/domain/explain/service.py) 用 15 秒**总墙钟**超时，与契约「15 秒无 token」不符（追问链路 [asker.py](../backend/app/domain/explain/asker.py) 已是 token 级真流式，解释是唯一例外）。
   - 目标：边收 token 边按区块增量推送；超时改为空闲超时；`explain.done` 仍为权威终稿。
2. **转写与纪要多格式导出（`M16-BE-002` / `M16-FE-001`，P0，需 CCR-010 裁决）**
   - 转写新增 `SRT / VTT / TXT / MD` 导出（当前完全无法导出）；纪要在 `.md` 之外新增 `docx / html`，PDF 走 Electron `printToPDF`。
3. **检索评测基线（`M16-QA-001`，P0）**
   - 合成 PRD 语料 + 30~50 条问答 golden set + recall@k / MRR / 引用覆盖率脚本；CI 以 Mock Embedding 跑接线回归，真实 Embedding 结果归档为证据。
4. **静音门控可行性验证（`M16-BE-003`，P1，Spike，零契约变更）**
   - 验证「引擎时间 → 会议时间」分段映射、三个 ASR provider 断流后的出句行为与费用下降幅度，产出报告后再决定是否提正式 CCR-011 条款。
5. **全量门禁回归与验收归档（`M16-QA-002`，P0）**

### Out of Scope（严禁越界）

- 不实现本地 ASR、MCP Server、日志滚动 / 诊断包、屏幕 OCR（均需新裁决，见 §4）；
- 不做 Rerank、文件夹导入、自定义 System Prompt、按块裁剪、PRD §10 产品内指标（19 号裁决仍然有效）；
- 不升 `SCHEMA_VERSION`；不触碰 `frontend/electron/{secretStore,backendManager,settingsTransfer,systemProxy}.ts` 安全红线；不修改 SSOT / PRD 原文；
- 不引入新第三方依赖（docx 用既有 `python-docx`，html 零依赖，PDF 走 Electron）；
- 不动工作区中与本波无关的在途改动（当前工作区已有 5 个后端文件的未提交修改与 `design-system/`、`planning/progress/2026-12-12/` 未跟踪目录，均不属于本波）。

## 2. 任务队列

| Issue | 角色 | 优先级 | 状态 | Allowed Modules | Forbidden Modules | 依赖 | 核心交付物 |
|---|---|---|---|---|---|---|---|
| [M16-BE-001](issues/wave-16/M16-BE-001.md) | Backend | P0 | `DONE` | `backend/app/domain/explain/{explainer,service,evidence}.py`、`backend/tests/test_explain_*.py`、`e2e/test_m4_*` | `backend/app/api/**` 契约字段、`frontend/**`、`docs/00-ssot/**`、`docs/01-prd/**`、`backend/app/domain/{kb,realtime,v1enh}/**` | CCR-009 批准 | 增量流式 + 空闲超时 + 时序测试 |
| [M16-BE-002](issues/wave-16/M16-BE-002.md) | Backend | P0 | `DONE` | `backend/app/api/routes_v1enh.py`、`backend/app/domain/v1enh/**`、`backend/app/storage/v1enh_repo.py`、`backend/tests/test_v1enh_*.py`、`e2e/test_m5_*` | `backend/app/domain/{kb,realtime,explain}/**`、`frontend/**` | CCR-010 裁决通过 | 转写导出接口 + 纪要 `format` 参数 |
| [M16-FE-001](issues/wave-16/M16-FE-001.md) | Frontend | P0 | `DONE` | `frontend/src/pages/HistoryPage.tsx`、`frontend/src/services/apiClient.ts`、`frontend/electron/{main,preload,types}.ts`（仅新增受控 `printToPDF` IPC） | `frontend/electron/{secretStore,backendManager,settingsTransfer,systemProxy}.ts`、`backend/**` | `M16-BE-002` | 导出菜单 + 本地 PDF |
| [M16-BE-003](issues/wave-16/M16-BE-003.md) | Backend | P1 | `DONE` | `scripts/acceptance/**`、`planning/progress/**`（实验脚本不进 `backend/app` 生产路径） | 任何默认开启的行为变更、契约文档、`backend/app/**` | 无 | Spike 报告 |
| [M16-QA-001](issues/wave-16/M16-QA-001.md) | QA | P0 | `DONE` | `tools/eval/**`、`e2e/**`、`.github/workflows/**`（非阻断 job） | `backend/app/**`、`frontend/src/**` | 无 | 评测脚本 + 基线报告 |
| [M16-QA-002](issues/wave-16/M16-QA-002.md) | QA | P0 | `DONE` | `planning/progress/<date>/wave-16-*/**` | 业务代码 | 前 5 项 | 门禁全绿 + 验收报告 |

**专题开发分支（获批后创建）**：`feat/wave-16-streaming-export-eval`（按协议在独立 worktree 开发，不与当前工作区在途改动混在同一分支）

## 3. 质量门禁（Definition of Done）

1. `python tools/check-architecture.py` 5/5 0 违规；`python -m unittest discover -s tools -p "test_*.py"` 全绿；
2. `pytest backend/tests`、`pytest e2e -v -rs`（0 skip）、前端 `typecheck / test / build` 全绿；
3. 解释流式：新增「首个 `explain.delta` 早于 `explain.done`」「`done` 覆盖 `delta`」「15 秒无 token 才超时」三类断言；
4. 导出：SRT / VTT 时间轴与 `utterances.start_ms / end_ms` 一致、`Content-Disposition` 与鉴权 401 覆盖、docx / html 可打开且无原始 HTML 注入；
5. 评测：Mock 接线回归 + 真实 Embedding 一次基线（标注 provider、模型、日期）；
6. 验收报告显式标注 Mock / Real 边界与 `NOT_EXECUTED` 范围；无未披露的契约 / Schema / 开关变更。

## 4. 待人工裁决项与 CCR 清单

| CCR | 主题 | 产品裁决 | 状态 |
|---|---|---|---|
| [CCR-009](ccr/CCR-009-true-streaming-explain.md) | 真流式解释 + 超时口径 | `NO`（已封板规则的实现偏差） | 已批准（2026-12-12） |
| [CCR-010](ccr/CCR-010-transcript-and-summary-export.md) | 转写 / 纪要多格式导出 | `YES`（新增能力） | 已批准（2026-12-12，20 号裁决） |
| [CCR-011](ccr/CCR-011-vad-gated-asr.md) | 静音门控（正式条款） | `YES` | 草案，待 `M16-BE-003` Spike 结论 |
| [CCR-012](ccr/CCR-012-local-asr-fallback-draft.md) | 本地 ASR 兜底档 | `YES`（SSOT M6） | 草案，待 CTO 裁决 |
| [CCR-013](ccr/CCR-013-local-mcp-server-draft.md) | 本地只读 MCP Server | `YES` | 草案，待 CTO 裁决 |
| [CCR-014](ccr/CCR-014-observability-reentry-draft.md) | 日志滚动 + 脱敏诊断包重新入范围 | `YES`（19 号裁决 #1 / #2） | 草案，待 CTO 裁决 |

对应待裁决台账：`OD-030 ~ OD-035`（见 [OPEN_DECISIONS.md](OPEN_DECISIONS.md)）。

## 5. 后续波次候选（仅登记，不在本波）

| 候选 | 对标 | 价值 | 前置 |
|---|---|---|---|
| 本地 ASR 兜底档 | 12/14 会议助手项目具备 | 断网 / 隐私 / 费用归零 | CCR-012 裁决 + 模型体积与逐字时间戳能力验证 |
| 本地只读 MCP Server | 6/14 会议助手、17/18 RAG 项目 | 让 Claude / Cursor / Codex 读会议与知识库 | CCR-013 裁决 |
| 日志滚动 + 脱敏诊断包 | 运维刚需 | 排障与验收 | CCR-014 裁决 |
| 屏幕截图 OCR 上下文 | 5/14 | 补齐共享屏幕信息 | 与 OD-008 划界裁决 |
| 会议结束全局声纹重聚类 | pyannote / diart / senko | 多人分离准确率 | Schema v7（加表） |
| 需求演进时间线 / 未决问题追踪 | Graphiti / Vexa | 领域差异化 | 新表 + 新页面 |
| 版本感知检索 / 相邻块合并 / 二次检索 | WeKnora / Onyx | 引用质量 | 无（纯检索策略） |

## 6. 风险与回滚

| 风险 | 缓解 | 回滚 |
|---|---|---|
| 模型不按区块标记输出 | 保留 JSON / Markdown 标题兜底解析；解析失败时整段作为 `talk` | revert 提交 |
| 增量与终稿不一致 | 契约明确 `done` 为权威，前端已覆盖渲染 | revert |
| 导出接口被误用为数据外泄通道 | 仅本机 `127.0.0.1` + `X-MC-Token`；不新增任何外发 | 关闭路由 |
| Spike 实验影响现有链路 | 实验脚本放 `scripts/acceptance/`，不改 `backend/app` | 删除脚本 |
| 与工作区在途改动冲突 | 获批后在独立 worktree / 分支开发 | — |
