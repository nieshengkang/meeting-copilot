# Wave 31（CCR-039）独立对抗式只读评审与整改记录

- **工作树 / 分支**：`F:\chongwu-projects\meeting-copilot-w31-plan` · `docs/wave31-contract-planning`
- **规划基线**：`origin/develop@9f3cfaecabbf77bbe4a07b96afc4864be59f63ab`（`9f3cfae`，PR #185 合入 Wave 30 W3 台账，push CI `52675422915` `COMPLETED / SUCCESS`）
- **独立评审角色**：`Wave 31 Contract Reviewer`（未参与起草的只读 `research` 子智能体，`f557e5d8-b361-4ec4-bf3c-c94798c3e93c`）

---

## 一、Round 1 评审结论与逐项整改矩阵

- **Round 1 总体结论**：**`整改后复审`**（**2 Blocking / 5 High / 6 Medium / 4 Low**）
- **是否需要人工 CTO 先做额外产品 A/B 裁决**：否（按纯 Node.js/Electron 可验证边界收紧并诚实声明 `RESIDUAL_LIMIT`，无需新增产品 A/B 裁决；若后续强要求拦截 Win32 可移动盘/Hidden 属性，再另案审批原生/子进程例外）。

| 编号 | 级别 | 问题描述 | 整改位置与方式 | 状态 |
|---|---|---|---|---|
| `B-1` | Blocking | Rule 6（`DRIVE_FIXED`）与 Rule 7（Win32 `FILE_ATTRIBUTE_HIDDEN`）在零原生依赖/零子进程红线下纯 Node.js 不可判定 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.3、`CCR-039-wave31-impact-checks-draft.md` v0.2、`WAVE_31_PLAN.md` v0.2、`CARDS.md`、`ACCEPTANCE.csv` (`W31-03-03`)：收缩为 pure-Node 可验证边界（`^[A-Za-z]:\\` 且非 UNC/设备路径；`.` 前缀与点目录），并将 `GetDriveTypeW`/`FILE_ATTRIBUTE_HIDDEN` 诚实标为 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API` | CLOSED |
| `B-2` | Blocking | `desktop.build.mjs` 漏清裸 `tsc` 产出的 `agentMaterial.js*`、`main.js`/`decisionMemoryDialogPreload.js` 非 esbuild 目标，且 `W31+W28` 组合矩阵与浮窗隔离未明写 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.1、`CARDS.md` (`M31-DESK-001`)、`ACCEPTANCE.csv` (`W31-03-02`)：补齐精确 `{ J4, W28_WATCH, W31_FILES }` 三元组产物矩阵，始终删除裸 `agentMaterial.js*`/`w31MaterialBridge.js*`、未开时另删 `w31*`，明确浮窗 `main.ts:1652` 禁挂 `w31MaterialPreload.js` | CLOSED |
| `H-1` | High | `w31:material-match` 返回值缺失文件归属字段（`materialRef`/`displayName`） | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.2、`CARDS.md` (`M31-DESK-001`)、`ACCEPTANCE.csv` (`W31-03-01`)、`CCR-039` 主稿：改为按文件分组返回 `{ ok: true, files: [{ materialRef, displayName, matches }] }` | CLOSED |
| `H-2` | High | 敏感哨兵裸写 `sk-` 会大面积误杀 `task-id`/`disk-usage`/`ask-user`/`risk-level` 等正常源码 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.3、`CARDS.md` (`M31-DESK-001`)、`ACCEPTANCE.csv` (`W31-03-03`)：改为带词边界与最小长度正则 `(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}` / `sk-proj-...`，单测须覆盖正例不误杀 | CLOSED |
| `H-3` | High | `vite.config.ts` 中 `--mode w31-files` 与 `w31ValidationBuild` 依附关系自相矛盾，且缺失 `W28_WATCH_RELAY_BUILD` 组合说明 | `VALIDATION_HTTP.md` v0.2 §1、`CARDS.md` (`M31-INT-001`)：写出完整布尔推导式，明确 `w31ValidationBuild` 涵盖 `mode === 'w31' \|\| mode === 'w31-files'` 并级联 `w30/w29/w28`，显式保留 `W28_WATCH_RELAY_BUILD` 组合 | CLOSED |
| `H-4` | High | `runner.py` 11 处硬编码 `kind == "lineage"`（及 line `264`）未点明，且 `unregister` 实为进入任意终态时立即调用（`runner.py:473`）而非等 `30s` TTL | `VALIDATION_HTTP.md` v0.2 §1/§2、`CARDS.md` (`M31-BE-001`)：点明全部 11 行号（`778,878,960,963,1065,1123,1216,1226,1304,1397,1516`）与 line `264` 抽为 `in ("lineage", "validation")` 及类型联合扩充；修正 `unregister` 时机为进入终态即刻调用（purge `440`/shutdown `1708` 兜底） | CLOSED |
| `H-5` | High | 向后兼容矩阵漏列 `api.ts`/`registry.ts`/`apiClient.ts` 的关键改动点（`isAuditCapabilities`/`isLineageCapabilities`/`extractValidatedCandidateSlots`/`validateStatus`/`memoryBuild` 短路/`createAgentTask`/`submitAgentCandidates`） | `VALIDATION_HTTP.md` v0.2 §1、`CARDS.md` (`M31-INT-001`)：补齐逐文件函数/符号级必改清单，消除静默回退 `PREPARE_MAX_SLOTS=6` 与末尾 fallback 误归类风险 | CLOSED |
| `M-1` | Medium | `meeting_copilot_backend.spec` 漏写 `_write_isolated_build_flags`、缺依赖 `SystemExit`、`app.agent.guards` 独立拦截及对称 `hiddenimports`/`excludes` | `VALIDATION_HTTP.md` v0.2 §1、`CARDS.md` (`M31-BE-001`)：补全 5 处对称修改要求 | CLOSED |
| `M-2` | Medium | `guards.py` 挂点需在未启用 `404` 拦截之后，且缺 `\\?\` 与大小写不敏感/解码后匹配语义 | `VALIDATION_HTTP.md` v0.2 §3：明确仅在 `kind === "validation"` 分支（未启用 `404` 拦截后）执行，补齐 `\\?\` 与大小写不敏感说明 | CLOSED |
| `M-3` | Medium | `candidates` 缺引用数组内去重/`gap_codes` 唯一性、判定归属边界及 `POST /resume` 封闭 5 键响应 | `VALIDATION_HTTP.md` v0.2 §4/§5：补齐去重、`frontend` 语义判定 + `backend` 结构防矛盾边界及 `POST /resume` 5 键 `{task_id,generation,state,action,pending_slots}` | CLOSED |
| `M-4` | Medium | Windows Rule 5 漏 NTFS ADS（`:`）与 `8.3`/`subst` 绕过；Rule 14 漏 `powerMonitor` 注册/解绑位置 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.3、`CARDS.md` (`M31-DESK-001`)：补齐 ADS/`8.3`/`subst` 规范路径比对及 `app.whenReady()` 注册 / `will-quit` 解绑 | CLOSED |
| `M-5` | Medium | `routes_agent.py` `AgentRoutesMiddleware.__init__` 漏注 `validation_enabled` 参数与 `registry.validation_enabled` 读取 | `VALIDATION_HTTP.md` v0.2 §1、`CARDS.md` (`M31-BE-001`)：显式补充构造函数与三路分支改动 | CLOSED |
| `M-6` | Medium | 剧本 #3 与只读 `clauses.ts:141-142` 的正则匹配顺序耦合提醒 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §2：注明单测须同时覆盖「明确支付成功 + 回调延迟 → `paid`」与「仅回调延迟 → `payment_unknown`」双分支 | CLOSED |
| `L-1` | Low | `65,536 B` 上限与理论满配 `candidates` 体积差说明 | `VALIDATION_HTTP.md` v0.2 §4：已补注现实短 ID 远低于 `64 KiB`、理论满配提前返 `413` | CLOSED |
| `L-2` | Low | 只读上游文件省略完整目录前缀 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §2、`CARDS.md` (`M31-FE-001`)：已补齐完整 `frontend/src/review/agent/` 与 `frontend/src/agent/` 前缀 | CLOSED |
| `L-3` | Low | 既有台账历史表述小差异（`WORK_STATE.md:85` `6×3` vs `W3_CLOSEOUT_REVIEW.md` `6×2`，非 Wave 31 引入） | 保留历史收口证据原貌不擅改旧波次文件，仅在此记录备查 | 已知备查（非 Wave 31） |
| `L-4` | Low | `file:` 协议限制导致 `MC_RENDERER_URL=http://127.0.0.1:5173` 热更新模式下 `agentMaterial` 不可用 | `DESKTOP_MATERIAL_AND_CHECKS.md` v0.2 §1.1：已显式补注避免联调误判 | CLOSED |

---

## 二、Round 2 复审结果

- **Round 2 总体结论**：**`建议送审`**（`Blocking: 0` / `High: 0` / `Medium: 0` / `Low: 2` 非阻断实施期提示）
- **核销情况**：Round 1 全部 **17/17** 项发现中，**16 项已 100% 实质闭环**且与真实源码零冲突，`L-3`（既有 Wave 30 历史台账表述）保留旧证据原貌备查；零新增 `Blocking` / `High` / `Medium` 矛盾或回归。
- **非阻断实施期提示（供 Batch II 实施时顺手落实）**：
  - `L-R2-1`（`DESKTOP_MATERIAL_AND_CHECKS.md:28`）：实施 `desktop.build.mjs` 时，`W28=true && W31=true` 分支仍须正常产出 `w28WatchPreload.js`（供浮窗 `main.ts:1652` 加载），同时清理旧 `w28Main.js*` 避免残留。
  - `L-R2-2`（`VALIDATION_HTTP.md:54`）：实施 `backend/app/agent/runner.py` 联合类型扩充时，顺手一并更新 line `1190`（`_execute_resume` 的 `resume_graph_fn` 参数类型注解）。
