# Wave 29 Batch III 独立代码评审与修复闭环归档报告（BATCH3_REVIEW）

- **日期**：`2026-12-29`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-b3`（`feat/wave29-batch3`）
- **基准提交（修复前）**：`2a375cf9927fec2ba2539fed7846daddba0beab7`（`2a375cf`）
- **修复提交（`B3_FIX_SHA`）**：`dcd8859f74e9de10fde6a1b9437b50271499e752`（`dcd8859`，`12 files changed, 1695 insertions(+), 114 deletions(-)`）
- **独立复审子智能体**：`w29-independent-reviewer`（只读独立复审，会话 ID `f4648a84-5b9d-40c0-acf9-2061d9bc946d`）
- **最终结论**：**`建议通过`**（Round 2：Blocking 0 / High 0 / Medium 0 / Low 0，Round 1 全部发现均已闭环）

## 1. 授权与范围边界

- **人工 CTO 裁决（2026-12-29）**：
  - `C1～C4` 全部确认选 A；
  - 授权在 `feat/wave29-batch3` 修复 Batch III 独审问题（`B3-H1 / B3-H2 / B3-M1 / B3-L1`），并追加授权修复 `U1 / U2 / U3`（限 `backend/app/main.py` 仅 audit 装配、`backend/app/agent/scope.py`、`frontend/src/agent/api.ts`、`frontend/src/services/apiClient.ts` 及对应测试）；
  - `U4`（`backend/app/agent/runner.py`）明确留待 Wave 29.5 处理，本轮未触碰；
  - 归档本报告后再签审 Wave 29 Stage 4（`DEV-IV`）并开工 Batch IV。
- **修改文件清单（严格限定 12 个文件）**：
  - 后端：`backend/app/main.py`、`backend/app/agent/scope.py`、`backend/tests/test_m29_be_001.py`
  - 前端：`frontend/src/agent/api.ts`、`frontend/src/services/apiClient.ts`、`frontend/src/agent/AuditFlow.ts`、`frontend/src/agent/EvidenceDialog.tsx`、`frontend/src/agent/Workspace.tsx`、`frontend/src/review/agent/compare.ts`
  - 前端测试：`frontend/tests/m29-fe-001.test.tsx`、`frontend/tests/m29-fe-002.test.tsx`、`frontend/tests/m29-fe-003.test.tsx`
- **默认开关与隔离红线**：
  - `W28_AGENT_BUILD`、`W28_WATCH_RELAY_BUILD`、`W29_AUDIT_BUILD` 默认均保持关闭（`fail-closed`）；
  - 主工作区 `F:/chongwu-projects/meeting-copilot`（`feat/wave23-agent-trust-core@719b2b6`）未改动；
  - 未操作真实用户数据库，未合并至 `develop`/`main`，未推送远端。

## 2. 问题整改与两轮复审闭环明细

### 2.1 Batch III 初审与 U1～U3 阻塞项

| 编号 | 类别 | 修复要点 | 复审状态 |
|---|---|---|---|
| `B3-B1` | Blocking | 对齐 Batch III 与契约边界、补齐回归用例 | 已闭环 |
| `B3-H1` | High | `AuditFlow.ts` `resumeAudit` 在全部 post-await 分支校验 `expectedTaskId`、`expectedTaskGen`、`expectedStateGen`，防迟到响应串态 | 已闭环 |
| `B3-H2` | High | `AuditFlow.ts` 引入 `loadingSnapshot` 标记区分 `loading` 与 `stale`；`EvidenceDialog.tsx` 在捕获阶段拦截 `Escape`（`preventDefault` + `stopPropagation` + `stopImmediatePropagation`），`Workspace.tsx` 检查 `ev.defaultPrevented` | 已闭环 |
| `B3-M1` | Medium | `compare.ts` 保持 `directNewRefs` 诚实（`v3` `item-stock-transition` 与未提及项 `item-unknown-retry` 为 `[]`），仅在三组 ref 全空时于 `toCandidates()` 内部提供结构化非空 `fallbackCandidateNewRefs` | 已闭环 |
| `B3-L1` | Low | `compare.ts` 以动态 `fmtRefLabels` 替换硬编码时间戳 | 已闭环 |
| `U1` | Upstreaming | `backend/app/main.py` 新增 `w29_audit_enabled: bool | None = None`（fail-closed，`w29=True` 且无 `w28=True` 抛 `ConfigError`，与 J4 `candidate`/`official` 互斥），仅在 `w29_enabled=True` 时懒加载装配 `ReadOnlyAuditScopeAdapter`、`create_audit_graph`、`probe_audit_runtime` | 已闭环 |
| `U2` | Upstreaming | `backend/app/agent/scope.py` 新增 `_extract_kbs()` 适配真实 `(list[KBSummaryView], ActiveEmbeddingInfo)` 元组与 `KBSummaryView.kb`（兼容 dict/list mock，不伪造 `enabled`/`is_mock`）；核验 `DocumentPreviewResult.document` 关键字段；`AppError(404)` 映射为 `422`（Step 2）/ `409 AGENT_STALE`（Steps 4 & 5） | 已闭环 |
| `U3` | Upstreaming | `frontend/src/agent/api.ts` 导出 `AgentTaskKind`，`validateStatus(raw, kind = 'prepare')` 区分 `1..6` 与 `1..120`，`validateAuditResumed` 校验严格递增唯一 `1..120`；`frontend/src/services/apiClient.ts` 维护有界 `agentTaskKinds`（上限 256）并在终态错误清理（保留 `429`）、在 6 个方法提交前断言回显字段、拒绝跨类型/代际不匹配的恢复调用 | 已闭环 |

### 2.2 Round 1 独审追加发现（Round 2 复核）

| 编号 | 级别 | 结论 |
|---|---|---|
| `H-1` | High | `AuditFlow.ts` 全部 3 个 `resumeAudit` post-await 分支已完整校验 `expectedTaskId` / `expectedTaskGen` / `expectedStateGen`，Round 2 验证 **已闭环** |
| `H-2` | High | `AuditFlow.ts` `onInvalidate` 已按 `this.loadingSnapshot ? 'loading' : 'stale'` 区分；`evidenceVerifySeq` 拦截过期 `openEvidenceWithReverify`；`STALE` 触发 `cleanupTaskBestEffort` + `sessionCtrl.invalidate()`，Round 2 验证 **已闭环** |
| `M-1` | Medium | `compare.ts` `directNewRefs` 与 `fallbackCandidateNewRefs` 边界已分离且在 `newDoc.chunks` 为 `[]` 时安全，Round 2 验证 **已闭环** |
| `M-2` | Medium | 对应测试（`test_m29_be_001.py` / `m29-fe-001..003.test.tsx`）已覆盖错误码、代际竞争、跨类型拦截与 `newDoc.chunks=[]`，Round 2 验证 **已闭环** |
| `L-1` | Low | 动态 `fmtRefLabels` 已清理硬编码时间戳，Round 2 验证 **已闭环** |
| `L-2` | Low | J4 互斥、零导入探测、`503` 与 scope 错误映射测试通过，Round 2 验证 **已闭环** |

Round 2 新增问题：`Blocking 0 / High 0 / Medium 0 / Low 0`，独立结论：**`建议通过`**。

## 3. 验证命令与结果证据

所有验证均在 `F:/chongwu-projects/meeting-copilot-w29-b3` 实测通过（零 skip）：

| 验证项 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python -X utf8 tools/check-architecture.py` | `PASSED: 5 checked rule(s), 0 skipped, 0 violations`（`EXIT=0`） |
| 夹具与变异检测 | `python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations` | `ok: true`，`12/12` mutations detected（`EXIT=0`） |
| 后端 pytest（Python 3.13 candidate） | `F:/chongwu-projects/.w28-b1-scratch/venvs/cp313-candidate/Scripts/python.exe -m pytest -q backend/tests/test_m29_be_001.py backend/tests/test_m28_be_003.py -rs` | `26 passed in 14.37s`，`0 skipped`（`EXIT=0`） |
| 后端 pytest（Python 3.11 candidate） | `F:/chongwu-projects/.w28-b1-scratch/venvs/cp311-candidate/Scripts/python.exe -m pytest -q backend/tests/test_m29_be_001.py -rs` | `9 passed in 16.92s`，`0 skipped`（`EXIT=0`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | `EXIT=0` |
| 前端单元测试 | `npm --prefix frontend test -- tests/m29-fe-001.test.tsx tests/m29-fe-002.test.tsx tests/m29-fe-003.test.tsx tests/m29-fe-004.test.tsx tests/m28-fe-001.test.tsx` | `5 passed (5) / 39 passed (39)`（`EXIT=0`） |

> 非阻断日志备注：`m29-fe-003.test.tsx` 的 `B3-H2` 用例有 1 条 React `act(...)` 警告（用例通过）；`m28-fe-001.test.tsx` 有 1 条 `vite.config.ts` 加载提示（用例通过）。部分前端文件有 Git LF→CRLF 提示。

## 4. 诚实边界与遗留事项

1. **合成验证边界**：本轮全部夹具、126 格金标、单测与变异检测均属合成工程验证，**不计入 `CCR-030 B3` / `B3_HOLDOUT_PLAN.md` 真实留出质量评测**，未触达任何真实用户资料或数据库。
2. **默认关闭**：`W29_AUDIT_BUILD` 与后端 `w29_audit_enabled` 默认均为关闭（`fail-closed`），未启用生产开关。
3. **遗留项 `U4`**：`backend/app/agent/runner.py` 相关改造按 CTO 裁决继续留待 Wave 29.5 处理。
4. **运行环境**：系统默认 Python 缺 `soxr`，主仓 `backend/.venv` 缺可选 `langgraph`；后端测试须使用同时具备两者的 `cp313-candidate` / `cp311-candidate` 虚拟环境执行。
