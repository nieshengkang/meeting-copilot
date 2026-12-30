# Wave 32 规划与 `CCR-040` 送审包独立对抗式只读评审记录

- **规划基线**：`origin/develop@3ffdbc33e1f10b3ea73f84446e9a13098a9fcf38`（`3ffdbc3`）
- **工作树与分支**：`F:/chongwu-projects/meeting-copilot-w32-plan` · `docs/wave32-contract-planning`
- **评审角色**：`Wave32 Contract Reviewer`（独立只读对抗式评审子代理）
- **最终结论**：**`建议送审`**（Round 2：**0 Blocking / 0 High / 0 Medium / 2 Low**，Round 1 全部 **11 项问题 `11/11 CLOSED`**）
- **人工 CTO 附加产品裁决需求**：**无需另立新案做前置产品 A/B 裁决**。`T40-1/2/4` 增量技术限制（复用既有 7 路由、`HandoffReceiptStore` 内存 `TTL=10s`、`断外网/无 MCP/无 Codex 不阻塞` 与 `本机 handoff 后端不可达时 fail-closed 禁确认复制`）均已纳入 `CCR-040 v0.2`（`涉及产品裁决 YES`），随 `OD-067` 呈人工 CTO 批复即可。

---

## 一、Round 1 对抗式评审与整改闭环（2 Blocking / 4 High / 4 Medium / 1 Low → 11/11 CLOSED）

Round 1 结论为 **`整改后复审`**，共提出 11 项问题。主控完成 `CCR-040 v0.2` 全套整改后，经 Round 2 独立逐项核验全部闭环：

| 编号 | 级别 | 发现摘要 | Round 2 核验结果 | 整改落点 |
|---|---|---|---|---|
| `B-1` | Blocking | `HandoffReceiptStore` HTTP 消费路径缺失、`DONE` 后 `cancel`/`release`/`on_delete(mid)` 漏吊销、`TERMINAL_TTL_MS=30s` 击杀 `60s` 许可及 `shutdown` 竞态 | **CLOSED** | `TTL` 回齐 `CCR-034/PROTOCOL.md:35,54` 的 `10s`（`< 30s`）；明确 `POST /resume` 为 HTTP 单次闸门、`HandoffReceiptStore` 为进程内账本；补全 `DONE` 态 `cancel`/`release` 吊销、独立 `meeting_id` 索引接 `main.py:275`、`close()` 关停防竞态与仅非 `DONE` 记录被 purge 吊销（`HANDOFF_HTTP.md`、`CCR-040.md`、`CARDS.md`、`ACCEPTANCE.csv`、`APPROVALS.csv`） |
| `B-2` | Blocking | `HANDOFF_HTTP.md` 漏列 `api.ts:validateCapabilities`（`417-553`）等核心契约改造点，运行时 `w32.1` 必报 `AgentContractError` | **CLOSED** | `HANDOFF_HTTP.md §1` 补全全部 15 个修改文件，显式纳入 `validateCapabilities`、`validateSubmitted`、`registry.ts` `requiredVersion`/`options`、`Workspace.tsx` `AgentPrepareWorkspaceProps`、`runner.py` `_TaskRecord.preview_digest`/`:316` 与 `apiClient.ts` `preview_digest` 校验 |
| `H-1` | High | `handoffSanitizer.ts` 哨兵 #1（禁止 `「...」`）与只读上游 `compare.ts` 输出自相矛盾 | **CLOSED** | `HANDOFF_DRAFT_AND_MCP.md §1.1–§1.3` 与 `CARDS.md` 明确禁止 `handoffDraft.ts` 透传 `compare.ts` 原始摘要进正文，仅由结构化字段按无引号业务规则模板重建 |
| `H-2` | High | `M32-FE-002` 与 `M32-INT-001`（`P1`）隐含硬编译耦合及 `McpGuide.tsx` 挂载职责冲突 | **CLOSED** | 明确 `HandoffPreview.tsx` 只收可选 `mcpGuide?: ReactNode` 插槽（不直连 `import McpGuide`），`Workspace.tsx` 于 Batch II 就绪时注入 `<McpGuide />`（若 `P1` 暂缓则省略静态导入仅留 `w32Props?.mcpGuide`），消除了 `TASKS.csv` / `CARDS.md` 冲突 |
| `H-3` | High | `spec` `_candidate_filter` 若不沿用 `globals().get(...)` 将破坏 `test_m30_be_001` / `test_m31_be_001` AST 单测 | **CLOSED** | `HANDOFF_HTTP.md §1` 与 `CARDS.md` 强约束 `_candidate_filter` 沿用 `bool(globals().get("w32_handoff_opt_in", False))`，`_write_isolated_build_flags` 保留默认 `w32_handoff_enabled: bool = False` |
| `H-4` | High | `HandoffPreview.tsx` 缺少 `create→submit→getAgentTaskStatus` 缓存 `pause_id` 时序，且后端不可达复制语义不清 | **CLOSED** | `HANDOFF_DRAFT_AND_MCP.md §2.1` 与 `CCR-040.md` 补全三步握手与未就绪禁用锁；明确断外网/无 MCP/无 Codex 不阻塞完整流程，仅本机 `handoff` 后端不可达时 `fail-closed` 禁确认复制仅留编辑预览 |
| `M-1` | Medium | 漏 `routes_agent.py` `registry is None` 级联与 `registry.py:is_runtime_available` 校验；`TTL=60s` 偏离未对照 | **CLOSED** | 补全 `routes_agent.py:150-177` 双分支与 `registry.py:176-185` `handoff_receipt_store` 非空校验；TTL 已对齐 `10s` |
| `M-2` | Medium | `app.mcp_server` / `review_mcp` 错误文案、`serverInfo.name`、无 `--db` 参数与总响应 `<=4,000` 约束偏差 | **CLOSED** | `HANDOFF_DRAFT_AND_MCP.md §3.1` 与 `ACCEPTANCE.csv:14` 精确对齐 `server.py:262`、`review_mcp.py:96,451,521-523,534` 与 `entry_packaged.py:31` |
| `M-3` | Medium | `guards.py` `sk-` 正则误杀含下划线合法 `_ID_RE` ID，且 `normalizeVerbatimText` 未先拦截孤立代理码元 | **CLOSED** | 正则收紧为 `(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`；`copyGuard.ts` 在编码与 SHA-256 前先拒 `\x00`、孤立代理及 `>16,384` |
| `M-4` | Medium | `HANDOFF_HTTP.md §1` 耦合表漏列 5 个 `M32-BE-001` 修改文件且多处行号与 `3ffdbc3` 实码偏移 | **CLOSED** | §1 耦合表补全全部 10 个后端 + 5 个前端修改文件，并校对 `main.py`、`spec`、`vite.config.ts`、`runner.py` 精确行号 |
| `L-1` | Low | `vite.config.ts` 行号注记、回归命令范围与文件名演化说明可更完备 | **CLOSED** | 行号对齐 `5-64`；`CARDS.md`/`TASKS.csv` 补 `test_m30_be_001.py` 与 `m28/m30-fe-001.test.tsx`；`CCR-040.md`/`G-DOC.md` 附文件拆耦注记 |

---

## 二、Round 2 复审新增提醒（0 Blocking / 0 High / 0 Medium / 2 Low，不阻断送审）

Round 2 未发现任何阻断、高风险或中风险缺陷；以下 2 条 Low 级实现施工提示记录于此，供 Batch II `M32-BE-001` 执行时顺带对齐（不改动已复审契约结构）：

1. **`L-2`（`agent_schemas.py` 函数命名惯例）**：`HANDOFF_HTTP.md §1` 表述“扩展 `parse_candidates_payload` / `parse_resume_payload`”；因现有 `agent_schemas.py:714,761` 中这两函数专用于 `prepare`、`audit`/`lineage`/`validation` 均各自独立提供 `parse_<kind>_candidates_payload` / `parse_<kind>_resume_payload`，`M32-BE-001` 实施时应按既定惯例新增独立的 `parse_handoff_candidates_payload` 与 `parse_handoff_resume_payload`（保持 `prepare` 解析器零改动并仍对非 `handoff` 种类拒收 `preview_digest`）。
2. **`L-3`（`main.py` 回调初始化顺序与 1 行区间微差）**：`main.py:273-280` 的 `on_delete(mid)` 位于 `HandoffReceiptStore` 创建（`397-439`）之前，`M32-BE-001` 应沿用同页 `w30_tracker_holder` 的延迟引用模式（`w32_receipt_holder: list[Any] = []`）注入 `on_delete(mid)`；另 `spec:126-160`、`_execute_resume (1230-1472)` 及 `e2e/w32_mcp_compat.py` 位于 `CCR-034/W32.md:89` 等 1 行文本差异已在施工笔记标明，不影响文件白名单与逻辑施工。

---

## 三、基线保护、零越界与门禁核验

- **零越界**：`docs/**`、`AGENTS.md`、`planning/ccr/CCR-034/**`、`planning/ISSUE_CATALOG.csv`、全部 `backend/**` / `frontend/**` / `tools/**` / `e2e/**` / `scripts/**` 均为 0 修改；旧工作树 `f:\chongwu-projects\meeting-copilot` 维持原始 69 项未动状态。
- **G0 与四表一致性**：`TASKS.csv` 7 卡（69 人时，关键路径 49 人时，DAG 无环，全 `BLOCKED`）、`ACCEPTANCE.csv` 28 条（1:2 映射 `CCR-034/ACCEPTANCE.csv` 14 组，全 `NOT_EXECUTED`）、`FILES.csv` 36 个唯一路径（21 拟新增 + 15 限域修改，0 多写手，15 个修改文件 Blob 与 `origin/develop@3ffdbc3` 精确一致）、`APPROVALS.csv` 18 条待签/已确认记录（含 `无 G3` 与 `OD-067` 阻断）。
- **仓内门禁（于 `v0.2` 终稿后实测）**：
  - `python -X utf8 tools/check-architecture.py`：`5/5` 规则通过（`0` 违规）；
  - `python -m unittest discover -s tools -p "test_*.py" -v`：`Ran 56 tests OK`（`0` 失败、`0` 跳过）。
- **盲区与边界**：Wave 32 仍为纯文档草案（`7/7 BLOCKED`、`28/28 NOT_EXECUTED`），尚无实现代码可跑 `pytest backend/tests` / `vitest` / `e2e` 实测；一切合成演练不代替真实留出、真实登录态外部客户端或发布验收。
