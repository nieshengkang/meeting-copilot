# Wave29　9 张完整任务卡（CCR-036）

2026-12-29 · W1 送审 v0.1 · **全部处于 `BLOCKED`（待签审，未写入正式 `ISSUE_CATALOG.csv`）**

---

## Batch I — 基线锁定与 126 格夹具冻结（16 人时 · 8 条验收）

### 29.1　M29-GOV-001　明确版本角色与判断规则
- **角色 / 优先级 / 人时**：主控与契约审查 · P0 · 6 h · 前置 `M28-QA-002`（Wave 28 已收口基线 `3a2a16f`）
- **允许文件**：`planning/ccr/CCR-036/APPROVAL.md`、`planning/ccr/CCR-036/BASELINE.csv`
- **禁止**：一切业务代码、受保护基线文档、正式 `ISSUE_CATALOG.csv`
- **步骤**：① 核对 `develop@3a2a16f` 与 Wave 29 文件 blob；② 固化 `old_doc / meeting / new_doc` 角色互斥、弱线索上限、DSL 词表与签审记录；③ 跑自动清单校验。
- **验收**：`W29-01-01`..`W29-01-04`（缺授权阻断、同文件覆盖阻断、未确认前提不得立断言、共享文件无并发写手）。
- **否决**：缺签字却放行任一实施卡，或基线 SHA 漂移未报。

### 29.2　M29-QA-001　冻结三方材料与 126 格反例对照
- **角色 / 优先级 / 人时**：质量与独立复核 · P0 · 10 h · 前置 `M29-GOV-001`
- **允许文件**：`e2e/fixtures/w29/materials.json`、`e2e/fixtures/w29/transcript.jsonl`、`tools/eval/w29/gold/counterfactuals_126.json`、`tools/eval/w29/check_fixtures.py`
- **禁止**：产品源码与 UI 目录；答案不得位于产品可读路径
- **步骤**：① 构造 v1、24:58–26:02 原话、v3、v4 合成夹具（与真实用户资料零关联）；② 独立导出 126 格严格/假设/缺项金标与秒级边界；③ 实现变异检测脚本（改 1 格动作、交换问答、弱线索冒充旧值、注入脚本）。
- **验收**：`W29-02-01`..`W29-02-04`。
- **命令**：`python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations`
- **否决**：夹具与金标未分离，或任一变异未被检出。

---

## Batch II — 材料版本隔离与后端 `audit` 图（22 人时 · 8 条验收）

### 29.3　M29-FE-001　材料选择与版本隔离
- **角色 / 优先级 / 人时**：前端 · P0 · 10 h · 前置 `M29-GOV-001`
- **允许文件**：`frontend/src/agent/MaterialPicker.tsx`、`frontend/src/agent/snapshot.ts`、`frontend/tests/m29-fe-001.test.tsx`
- **禁止**：`frontend/src/review/sources.ts`（只读复用）、后端、Electron 壳层
- **步骤**：① 实现 `old_doc / meeting / new_doc` 三角色选择器（同库互斥，拒绝禁用/模拟/跨库/同文件覆盖）；② 单次读取并计算 `w29.1` SHA-256 规范摘要与预算校验；③ 实现 v3→v4 或同名同 ID 内容变更时的原子代次失效回调。
- **验收**：`W29-03-01`..`W29-03-04`。
- **命令**：`npm --prefix frontend test -- tests/m29-fe-001.test.tsx`
- **否决**：产生半份报告，或换版后残留旧摘要/草稿。

### 29.5　M29-BE-001　编排核查和人审分支
- **角色 / 优先级 / 人时**：后端 · P0 · 12 h · 前置 `M29-GOV-001`
- **允许文件**：`backend/app/agent/audit.py`、`backend/app/agent/tasks/audit.py`、`backend/app/agent/registry.py`、`backend/tests/test_m29_be_001.py`
- **禁止**：`backend/app/storage/**`、`backend/app/api/routes_agent.py`（除非单独补签扩展路由）、MCP、WS
- **步骤**：① 实现 `audit` 图节点（`validate_roles → classify_findings → human_review_interrupt → apply_decision`）；② 复用 `InMemorySaver` 与 `16` 次转移上限；③ 在 `registry.py` 受 `W29_AUDIT_BUILD` 保护注册 `kind="audit"` 与 `w29.1` 能力位；④ 覆盖冲突拒绝、超时、重放旧票、伪造引用、超限与普通包不注册。
- **验收**：`W29-05-01`..`W29-05-04`。
- **命令**：`pytest -q backend/tests/test_m29_be_001.py`
- **否决**：普通包暴露 `audit`、接受客户端 `verified` 为事实、或检查点存正文。

---

## Batch III — 条款拆分、三栏核查 UI 与受限推演引擎（44 人时 · 12 条验收）

### 29.4　M29-FE-002　条款拆分和证据归属
- **角色 / 优先级 / 人时**：前端 · P0 · 16 h · 前置 `M29-QA-001`、`M29-FE-001`
- **允许文件**：`frontend/src/review/agent/clauses.ts`、`frontend/src/review/agent/compare.ts`、`frontend/tests/m29-fe-002.test.tsx`
- **禁止**：`frontend/src/review/decisions.ts`（只读复用）
- **步骤**：① 按六维模型拆分旧稿/会议/新稿断言；② 实现成对证据归属（24:58+25:14 时限、25:47 先查支付、26:02 待补）；③ 强约束「并释放」不推立即、弱线索每条 ≤3 且与直接旧值隔离。
- **验收**：`W29-04-01`..`W29-04-04`。
- **命令**：`npm --prefix frontend test -- tests/m29-fe-002.test.tsx`
- **否决**：错挂证据、外推立即释放或弱线索超预算。

### 29.6　M29-FE-003　核对清单与原文定位
- **角色 / 优先级 / 人时**：前端 · P0 · 14 h · 前置 `M29-FE-002`、`M29-BE-001`
- **允许文件**：`frontend/src/agent/AuditView.tsx`、`frontend/src/agent/EvidenceDialog.tsx`、`frontend/src/agent/AuditFlow.ts`、`frontend/src/agent/registry.ts`、`frontend/tests/m29-fe-003.test.tsx`
- **禁止**：`frontend/src/stores/meetingStore.ts`、持久化存储、Electron 主进程
- **步骤**：① 并列三栏展示旧稿/会议/新稿，支持疑似扩大/遗漏/已体现/待核筛选与明暗主题；② 原文弹窗复读失败即隐藏内容；③ 局部可编辑建议不写回 PRD、不替换判定；④ 在 `registry.ts` 受双门禁控制接入 `audit`。
- **验收**：`W29-06-01`..`W29-06-04`。
- **命令**：`npm --prefix frontend test -- tests/m29-fe-003.test.tsx`
- **否决**：v3→v4 切换残留旧条目、复读失败仍显示原话或写入业务库。

### 29.7　M29-FE-004　受限规则与差异判定
- **角色 / 优先级 / 人时**：前端 · P0 · 14 h · 前置 `M29-FE-002`
- **允许文件**：`frontend/src/review/agent/evaluate.ts`、`frontend/src/review/agent/scenarios.ts`、`frontend/tests/m29-fe-004.test.tsx`
- **禁止**：动态代码执行（`eval`/`Function`）、网络请求、外部规则库依赖
- **步骤**：① 实现白名单 AST 求值器（字段/比较符/单位 `s,min`/显式起点）；② 实现严格结果、显式假设试算、缺失条件三列输出；③ 覆盖 126 格对照与 15/30 min 秒级边界及异常注入负例。
- **验收**：`W29-07-01`..`W29-07-04`。
- **命令**：`npm --prefix frontend test -- tests/m29-fe-004.test.tsx`
- **否决**：未知支付关单、已付未保护、假设混入严格列或接受脚本。

---

## Batch IV — 交互推演与独立验收（22 人时 · 8 条验收）

### 29.8　M29-FE-005　交互推演与提纲
- **角色 / 优先级 / 人时**：前端 · P1 · 10 h · 前置 `M29-FE-003`、`M29-FE-004`
- **允许文件**：`frontend/src/agent/CounterExample.tsx`、`frontend/src/agent/AgendaDraft.ts`、`frontend/tests/m29-fe-005.test.tsx`
- **禁止**：持久化存储、自动发送请求、修改 Wave 28 会中状态机
- **步骤**：① 滑杆（0/15/18/30/35 分钟）、订单类与支付态联动，键盘可达且深色高对比；② 展示区分两种解释的最优追问，手动去重加入临时提纲（零网络请求）。
- **验收**：`W29-08-01`..`W29-08-04`。
- **命令**：`npm --prefix frontend test -- tests/m29-fe-005.test.tsx`
- **否决**：切换未知后残留旧冲突、重复加入提纲或发起网络请求。

### 29.9　M29-QA-002　三方核查独立验收
- **角色 / 优先级 / 人时**：质量与独立复核 · P0 · 12 h · 前置 `M29-FE-005`
- **允许文件**：`e2e/w29_gate.py`、`tools/eval/w29/verify/check_results.py`、`tools/eval/w29/verify/check_isolation.py`
- **禁止**：修改业务源码；必须由未参与实现的独立角色执行签审
- **步骤**：① 端到端校验 126 格差分、两版材料、六业务场景与两张深色状态审计；② 故障注入（缺证、跨对象、全拒答、全放行、换版并发、默认开关关闭）；③ 重跑全仓架构/后端/前端门禁并归档证据。
- **验收**：`W29-09-01`..`W29-09-04`。
- **命令**：`python -X utf8 e2e/w29_gate.py --all`
- **否决**：任一硬错误、漏检变异、默认包暴露 `audit` 或伪造真实环境结论。
