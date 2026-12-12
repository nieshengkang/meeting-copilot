# CCR-009 真·流式解释与超时口径修正（True Streaming Explain）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M16-BE-001](../issues/wave-16/M16-BE-001.md)（Wave 16）
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2、§4.2、§4.3
- **发现的问题**（人话）：
  1. **解释不是流式的。** [explainer.py](../../backend/app/domain/explain/explainer.py) 先把大模型整段输出收齐、解析成四块，再把每块切成 2 段调用 `on_delta`。用户实际看到的是「卡住 5~10 秒 → 整张卡片一次出现」，PRD §2.1 G1「发言结束后 ≤ 5 秒开始流式输出」与 §5.5「首 token 延迟目标 ≤ 3 秒」在真实链路上不成立。对比追问链路 [asker.py](../../backend/app/domain/explain/asker.py) 已是 token 级真流式，解释是唯一例外。
  2. **超时口径与契约不符。** 契约写「单次解释流式生成超时（默认 `15000ms` **无 token**）」，实现是 [service.py](../../backend/app/domain/explain/service.py) 用 `asyncio.wait_for` 对整次生成做 15 秒总墙钟超时：详细档位或较慢模型即使一直在出 token，也会在 15 秒被掐断并触发备用模型。
- **是否已有 SSOT / PRD 支撑**：`YES`——PRD §5.5「结构化流式解释」「首 token 延迟目标 ≤ 3 秒」、SSOT §4.4「解释最多同时 2 路流式输出」、Contract 04 §4.2「按区块流式输出」。本 CCR 是对已封板规则的实现偏差修正与契约澄清，不新增产品能力。
- **建议变更**：
  1. **输出格式**：解释 Prompt 由「整段 JSON」改为「按固定顺序、带显式区块标记的纯文本」（`<<<TALK>>> … <<<LOGIC>>> … <<<RELATION>>> … <<<QUESTIONS>>> …`）；保留对 JSON 与 Markdown 标题两种旧格式的兼容解析作为兜底。
  2. **增量切块**：`stream_generate_explanation` 边收 token 边识别区块边界，识别到区块起点即开始推送该区块增量，遇到下一标记或流结束时 flush；不再等全量。
  3. **契约澄清（Contract 04 §4.2）**：`explain.delta` 为**临时增量（provisional）**，前端按区块追加渲染；`explain.done.sections` 为**权威终稿**，前端以 `done` 覆盖。反幻觉后处理（无命中强制文案、缺失 `[#1]` 时补出处）只在 `done` 生效，允许 `delta` 与 `done` 存在尾部差异。
  4. **超时口径（Contract 04 §1.2）**：改为契约原文的「连续 `15000ms` 无 token」空闲超时；另加总时长兜底（默认 `60000ms`，测试可注入）。`EXPLAIN_TIMEOUT` 触发条件同步更新；备用模型重试规则不变。
  5. Mock LLM 保持确定性分段输出，测试语义不变。
- **影响范围**：
  - 模块影响：`backend/app/domain/explain/explainer.py`、`backend/app/domain/explain/service.py`（`asker.py` 已是真流式，本 CCR 不改）；
  - API 影响：无字段变更；
  - Schema / DB 影响：无（`SCHEMA_VERSION = 6`）；
  - Event / 异步任务影响：`explain.delta` 由「每块 2 条」变为「每块多条、随 token 到达」，时序提前；`explain.done` 不变；
  - 前端 / 客户端影响：无需改代码——[meetingStore.ts](../../frontend/src/stores/meetingStore.ts) 已按区块追加 `delta`，并在 `explain.done` 用终稿覆盖；
  - 测试影响：`backend/tests/test_explain_api_and_ws.py`、`backend/tests/test_explain_segmenter_and_rag.py`、`e2e/test_m4_mvp_explain_ask_smoke.py` 增加三类断言（首 delta 早于 done、done 覆盖 delta、空闲超时而非总时长超时）。
- **是否涉及产品裁决**：`NO`

---

## 1. 审批

- **契约审核人**：`@nieshengkang` / 人工 CTO（操作者）——**2026-12-12 批准**。
- **保护基线变更**：`docs/04-api/04-...md` §1.2 超时口径、§4.2 `explain.delta` 语义、§6 修订记录。

## 2. 验证（待 `M16-BE-001` 完成后补全）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| 后端 | `pytest backend/tests -q` | 291 passed |
| 契约冒烟 | `pytest e2e -q -rs` | 30 passed，0 skip |
| 前端 | `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` | PASS（typecheck + 48 files / 219 passed + build） |

真实云端 LLM 的首 token 延迟需在 Windows 真机用真实 Key 实测并归档；Mock 只能证明时序逻辑，不能冒充真实延迟。

## 3. 回滚方案

- 单提交 revert；无 Schema / 开关 / 数据迁移，回滚不影响历史解释记录。

## 4. 遗留

- `explain.done.latency_ms` 当前为整段生成耗时；真流式后建议在契约中补 `first_token_ms` 字段（另提 CCR，不在本 CCR 范围）。
- 独立 Reviewer 审查（PR #99，2026-12-12）后修复：H1 标记扣留大小写不敏感；H2 无命中时不推送 `relation` 模型原文增量（见 Contract 04 §4.2）。复审另指出 `done` 路径残留（模型在无命中文案后追加编造尾巴会被整段保留），已改为无命中时终稿无条件等于权威文案并补回归用例。
