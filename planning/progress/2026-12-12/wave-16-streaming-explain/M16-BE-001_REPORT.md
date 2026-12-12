# M16-BE-001 任务报告：真·流式解释增量推送与空闲超时口径修正

- **执行者**：Backend Worker（`be001`），2026-12-12
- **Worktree / 分支**：`F:\chongwu\wt-wave-16` · `feat/wave-16-streaming-export-eval`（基线 `26c6307` = `origin/develop`）
- **依据**：[M16-BE-001](../../../issues/wave-16/M16-BE-001.md) · [CCR-009](../../../ccr/CCR-009-true-streaming-explain.md) · [Contract 04 §1.2 / §4.2 / §6](../../../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md)
- **状态**：代码与测试完成，门禁全绿；**未 commit / push**（按任务纪律），未改 `planning/` 台账
- **测试解释器**：`F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe`（workdir = worktree）

---

## 1. 改动文件（全部在 Issue Allowed Modules 内）

| 文件 | 改动摘要 |
|---|---|
| `backend/app/domain/explain/explainer.py` | 标记化 Prompt、`IncrementalSectionSplitter` 增量切块、逐 token 空闲超时、三条解析路径（标记 / 旧 JSON·Markdown / 纯文本）、非流式区块补发 |
| `backend/app/domain/explain/service.py` | `explain_timeout_ms` 语义改为**空闲超时**；新增 `explain_total_timeout_ms`（默认 `60000`，构造参数 + property + setter）；超时文案与失败 `latency_ms` 改为真实耗时 |
| `backend/tests/test_explain_segmenter_and_rag.py` | 新增 11 个单元 / 服务级测试 |
| `backend/tests/test_explain_api_and_ws.py` | 新增 1 个 REST + WS 集成测试 |
| `e2e/test_m4_mvp_explain_ask_smoke.py` | 3 处新增时序 / 覆盖断言（空知识库、带引用、简洁档位重生成） |

未触碰：`backend/app/api/**`、`backend/app/domain/{kb,realtime,v1enh}/**`、`backend/app/providers/**`（含 `mock.py`）、`frontend/**`、`docs/**`、任何 `planning/` 台账；无 Schema 变更、无新依赖、无新运行时开关。

## 2. 实现要点

### 2.1 `explainer.py`

1. **Prompt 改为标记化纯文本**：系统提示词要求按固定顺序输出 `<<<TALK>>> … <<<LOGIC>>> … <<<RELATION>>> … <<<QUESTIONS>>> …`（`concise` 档只要求 `TALK` + `QUESTIONS`），明确禁止 JSON / Markdown 标题 / 代码块围栏；反幻觉铁律原文保留。
2. **`IncrementalSectionSplitter`（新增类）**：
   - 逐 token `feed()`，识别到区块标记即开始推送该区块增量；标记被拆到多个 token 时先扣住后缀，直到标记完整或流结束；
   - 增量**不含区块首尾空白**（尾部空白先扣住），因此同一区块的增量拼接结果 == 该区块 `strip()` 后的终稿；
   - 首个标记前的短前言（≤ 512 字）被忽略；始终没有标记则退化为 `legacy` 模式，保留原文交给旧解析器。
3. **三条解析路径**：标记模式（真流式）→ 旧 JSON / Markdown 标题 / 纯文本解析（缓冲后解析，再按区块补发）→ Mock LLM（仍用确定性 `fallback_sections`）。反幻觉后处理、详略档位裁剪、`citations` 规则完全不变。
4. **空闲超时**：对 `stream_chat` 的每次 `__anext__()` 施加 `idle_timeout_ms`（缺省等于 `timeout_ms`），超时抛 `AppError(EXPLAIN_TIMEOUT)`；`finally` 中关闭底层异步生成器。
5. `explain.delta` 字段结构未变；`explain.done.sections` 仍为权威终稿。

### 2.2 `service.py`

- `explain_timeout_ms`（默认 `15000`）现在是**空闲超时**；`asyncio.wait_for` 的总时长兜底改用新增的 `explain_total_timeout_ms`（默认 `60000`，可注入）。
- `EXPLAIN_TIMEOUT` 判定、备用模型重试一次、`used_fallback` 标记、失败落库与 `error` 事件规则不变；仅超时文案改为 `idle: no token for Xms; total cap: Yms`，失败记录的 `latency_ms` 由“写死为超时值”改为真实耗时。
- 追问链路（`asker.py` / `_run_ask_worker`）未改。

## 3. Acceptance Criteria 对照

| AC | 结果 | 证据（测试） |
|---|---|---|
| AC-1 首 delta ≤ 500ms（首 token 后） | 通过 | `test_stream_explanation_first_delta_arrives_within_500ms_of_first_token`（同时断言流总时长 > 500ms，缓冲式实现必然失败） |
| AC-2 区块顺序 + 增量随 token 到达 | 通过 | `test_stream_explanation_marked_output_streams_deltas_and_done_is_authoritative`（每区块 ≥ 2 条增量，且全部在流结束前发出） |
| AC-3 `done` 为权威终稿 + 反幻觉 | 通过 | 同上（delta 含编造引用，`done.relation` 被覆盖为「知识库中未找到相关内容」且 `citations == []`）；集成测试 `test_true_streaming_explain_delta_precedes_done_and_done_overrides_delta`（含落库一致性） |
| AC-4 空闲超时而非总墙钟 | 通过 | `test_explain_idle_timeout_does_not_cut_continuous_token_stream`（400ms 空闲窗、~2s 连续流不中断）、`test_explain_default_timeouts_and_20s_continuous_stream_is_not_cut`（默认窗口下 100ms × 200 token = 20s 不中断）、`test_explain_idle_timeout_without_fallback_marks_segment_failed`、`test_explain_total_timeout_cap_triggers_fallback_profile` |
| AC-5 JSON / Markdown / 纯文本兜底 | 通过 | `test_stream_explanation_legacy_json_markdown_and_plain_outputs_still_parse`、`test_incremental_splitter_without_markers_keeps_raw_for_legacy_parse`、`test_stream_explanation_missing_marker_uses_fallback_and_concise_filters_deltas` |
| AC-6 既有解释 / 追问 / 并发 / 背压 / 回退测试 | 通过 | 原有 34 项 explain 测试 + 全量后端套件全绿 |

## 4. 测试命令与真实结果（2026-12-12，worktree）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规**（67 / 25 / 12 / 12 / 68 文件） |
| 任务指定后端测试 | `pytest backend/tests/test_explain_api_and_ws.py backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_v1enh_api.py -q` | **52 passed**，1 warning，41.16s |
| 任务指定 E2E | `pytest e2e/test_m4_mvp_explain_ask_smoke.py -q` | **4 passed**，9.09s |
| 解释专项（附加） | `pytest backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_explain_api_and_ws.py -q` | **46 passed**（原 34 + 新增 12），35.55s |
| 后端全量（附加） | `pytest backend/tests -q` | **291 passed**，174.23s（含其他 Worker 在途新增用例） |

前端未改动，未跑前端门禁。

## 5. Mock / Real 边界

- **真实云端 LLM：`NOT_EXECUTED`**。所有流式时序测试使用测试内的非 Mock LLM 替身（`_TokenStreamLLMProvider`，`is_mock=False`，按固定间隔吐 token），只能证明“增量切块 + 立即推送 + 空闲/总时长超时”的逻辑与时序，**不能代表真实模型的 token 节奏、首 token 延迟或对标记格式的服从度**；未读取或使用任何用户密钥。
- E2E M4 为真实 Python 子进程 + Mock LLM / Mock Embedding（`is_mock=true`），新增断言验证 delta 早于 done、delta 拼接 == done（Mock 确定性）、简洁档位只推 `talk` / `questions`。
- 真实 Windows 声卡 / ASR、Electron 桌面悬浮窗与前端流式跟随滚动：`NOT_EXECUTED`（本任务未涉及前端与音频链路）。

## 6. 遗留与风险

1. **真实模型不按标记输出** → 自动退化为旧解析（缓冲后一次性补发，延迟等同改造前），不会报错；极端写法（如 `<<<  TALK  >>>` 双空格）当前不识别，同样走兜底。
2. **WS 事件量增加**：标记模式下基本按 token 粒度推送 `explain.delta`（此前每区块固定 2 条）。前端按区块追加并在 `done` 覆盖，逻辑未改；真实桌面 UI 的滚动 / 性能未在本任务验证。
3. **`explain.done.latency_ms` 仍是整段耗时**，未新增 `first_token_ms`（CCR-009 §4 已登记为遗留，需另提 CCR）。
4. **总时长兜底 60000ms**：持续出 token 但超过 60 秒的生成会被掐断并走备用模型（契约规定行为）。
5. 空闲超时只覆盖解释链路；追问链路仍沿用 provider 级 read timeout。
6. 失败时前端仅把 segment 置为 `failed` 并保留已推送的 sections，`ExplainCardStream` 无 `failed` 分支，半截正文仍以正常样式展示（独立 Reviewer 审查 H3 已确认，改造前失败卡片为空）；需前端跟进 Issue `M16-FE-002`（含 `attempt` / `explain.reset` 契约设计），本任务未改前端。
7. 独立 Reviewer 审查（PR #99，2026-12-12）后的修复：**H1** 标记扣留改为大小写不敏感（补 Title Case 跨 token 回归用例）；**H2** 无命中时不推送 `relation` 临时增量，改为在模型进入 `relation` 时直接推送一次权威无命中文案（更新两条回归断言）。

## 7. 回滚

- 单提交 revert `explainer.py` / `service.py` 及对应测试即可；无 Schema、开关、依赖或数据迁移，历史解释记录不受影响。
