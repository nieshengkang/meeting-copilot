# 10 · Wave 31 研发影响与测试设计接口与桌面文件代理合同（v0.1）

- **状态**：已获 `OD-066` 授权（`G2` + `G3` 固化，默认编译开关 `MC_W31_VALIDATION_BUILD` / `__W31_VALIDATION_BUILD__` / `W31_LOCAL_FILES_BUILD` 全部关闭 `fail-closed`）
- **上游来源与 UTF-8 LF SHA-256 指纹**：
  - `planning/ccr/CCR-039/VALIDATION_HTTP.md`：`fa5353432ad482f5c05f30cfd87b665e4036ae4babb60d4a469db861ae372cc2`
  - `planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md`：`28ae5ef7853d3e649e91d176107d20d93ac33cce09a8ba07e761688f782b9894`
- **增量关系**：在 [07 · Wave 28 合同](./07-Wave28-Prepare-Contract-v0.1.md)、[08 · Wave 29 合同](./08-Wave29-Audit-Counterexample-Contract-v0.1.md) 与 [09 · Wave 30 合同](./09-Wave30-Lineage-Coach-Contract-v0.1.md) 之上向后兼容扩展 `kind="validation"`，复用 Wave 29.5 共用单锁 `AgentTaskRunner`、`SelectionDependencyTracker` 与既有 7 个 `/api/v1/agent/*` 端点；**零新增端口、零新增 WS 事件、零 SQLite Schema 迁移（维持 `v8`）、零新增模型调用、零持久化学习/代码结果、零 J4 读写、零代码与路径进后端**。

## 1. 能力探测与双层门禁（`GET /api/v1/agent/capabilities`）

- **编译门禁链（`fail-closed`）**：
  - 后端：`MC_W31_VALIDATION_BUILD`（隔离 PYZ `_w31_build_flags`，默认 `False`），强制依赖 `MC_W28` + `MC_W29_AUDIT_BUILD=true` + `MC_W30_LINEAGE_BUILD=true`，与 J4 严格互斥（组合抛 `ConfigError`/`SystemExit`）；`meeting_copilot_backend.spec` 逐级排除 `app.agent.guards`、`app.agent.tasks.validation`、`_w31_build_flags`。
  - 前端：`__W31_VALIDATION_BUILD__` 与独立子门禁 `__W31_LOCAL_FILES_BUILD__` 在 `production`/`j4` 下强锁 `false`，`--mode w31-files` 自动开启 `w31ValidationBuild` 并级联 W28/W29/W30，与 `J4_BUILD_ENABLED` 互斥抛错，显式保留 `W28_WATCH_RELAY_BUILD` 组合而不向浮窗注入文件桥。
- **能力矩阵**：普通包 `404`；仅 W28/W29/W30 分别维持 `w28.1`/`w29.1`/`w30.1` 且请求 `kind="validation"` 在 `parse_create_payload` 前拦截返 `404 NOT_FOUND`；W28+W29+W30+W31 隔离候选返回 **14 字段（不含桌面 `local_files`）**：
  `{"version":"w31.1","prepare":true,"watch":true,"max_topics":6,"audit":true,"audit_max_clauses":120,"audit_max_weak_clues":3,"lineage":true,"coach":true,"lineage_max_meetings":8,"lineage_max_slots":64,"checks":true,"impact":true,"validation_max_cases":64}`。
- **向后兼容**：`prepare` 兼容 `w28.1..w31.1`、`audit` 兼容 `w29.1..w31.1`、`lineage`/`coach` 兼容 `w30.1..w31.1`、`checks`/`impact` 要求 `__W31_VALIDATION_BUILD__ === true` 且 `w31.1`；桌面代码匹配控件另行要求 `__W31_LOCAL_FILES_BUILD__ === true && Boolean(window.copilotBridge?.agentMaterial)`。

## 2. 创建纯业务验收核验任务（`POST /api/v1/agent/tasks`，`kind="validation"`）

- 封闭请求体：`request_id`（32-hex）、`kind: "validation"`、`generation`（正整数）、`scope: { kb_id, old_doc: { doc_id, version }, meeting: { meeting_id, offset }, new_doc: { doc_id, version } }`、`snapshot`（64-hex 小写 SHA-256）。
- 资格与预算：同启用非模拟 KB、`old_doc.doc_id !== new_doc.doc_id`、两文档就绪启用非模拟、主会为已结束 `live` 非模拟且 `utterance_count >= 1`、`offset` 为 `50` 非负整数倍且 `<= 2_147_483_600`（创建期资格不符独立返 `422 VALIDATION_ERROR`）。读前预算 `old_chunk_count + new_chunk_count <= 400` 且 `utterance_count <= 6,000`，读后转写 UTF-16 `<= 240,000`、三方材料总 UTF-16 `<= 600,000`（超限返 `413 AGENT_TOO_LARGE`）。
- `w31.1` 规范摘要：`["w31.1", kb_id, old_doc_proj, meeting_proj, new_doc_proj]`，其中 `meeting_proj` 采用 7 元组 `[meeting_id, offset, title, started_at, ended_at, row_count, rows]`（`started_at`/`ended_at` 归一化为 UTC ISO-8601 毫秒串 `YYYY-MM-DDTHH:MM:SS.sssZ`，读前后校验 `meta_before == meta_after`），复读漂移返 `409 AGENT_STALE`。
- 依赖失效联动：注册 `SelectionDependencyTracker` 联动 `main.py` `on_delete(mid)`，进入任意终态立即调用 `_unregister_dependency(rec.task_id)`（purge/shutdown/C4 兜底）。

## 3. 零代码 / 零路径守卫与提交/人审（`guards.py` & `validation` 图）

- **守卫边界（仅 `validation` 分支、在未启用 `404` 拦截之后执行）**：命中任一直接返 `422 VALIDATION_ERROR`（固定安全文案、空 `details: {}`、零输入回显）：
  1. 拒收未知键（含 `code`/`snippet`/`source_code`/`file_path`/`path`/`local_path`/`grant_id`/`material_ref`/`command`/`script`/`shell`）；
  2. 对解析后全部递归字符串值大小写不敏感拦截 `[A-Za-z]:\\`、`[A-Za-z]:/`、`\\\\`、`\\.\`、`\\?\`、`file://`、`/Users/`、`/home/`、`/etc/`、`/var/`、`/proc/`、```` ``` ````、`rm -rf`、`powershell `、`cmd.exe`、`subprocess`、`os.system`、`eval(`；
  3. 每条 `gap_code` 须唯一且匹配 `^[a-z][a-z0-9_]{1,63}$`（单槽上限 `8` 项）。
- **提交与图分流**：`candidates` 限 `items` 长度 `1..64`、`slot` 从 `1` 递增、`category: positive|boundary|exception|pending`、至少一类非空引用（单类 `<=32` 条严禁重复）；`determinable === true` 且满足 `four_tuple_complete === false || category === "pending" || len(gap_codes) > 0` 返 `422 VALIDATION_ERROR`；未判定或有缺口槽强制进 `human_review_interrupt`。`POST /resume` 仅允许 `reselect`/`cancel`/`keep_pending`，返回封闭 5 键 `{task_id, generation, state, action, pending_slots}`。

## 4. 受控桌面只读文件代理合同（`G3` · `W31_LOCAL_FILES_BUILD`）

- **沙箱专包与三层主窗独占**：`desktop.build.mjs` 默认锁定 `W31_LOCAL_FILES_BUILD='false'`，始终删除裸 `tsc` 产出的 `agentMaterial.js*`/`w31MaterialBridge.js*`（未开时另删 `w31MaterialPreload.js*`/`w31Main.js*`），断言普通 `preload.js`/`decisionMemory*`/`main.js` 含 `0` 处 `w31:material-`。仅 `createMainWindow` 挂载 `w31MaterialPreload.js`（浮窗与启动窗零桥接），`preload.ts` 校验 `W31_LOCAL_FILES_BUILD && materialBridge && process.isMainFrame && location.protocol === 'file:' && !new URLSearchParams(location.search).has('window')`，主进程 `acceptsMainWindow` 校验 exact URL、mainFrame 与窗口聚焦（除 `revoke` 外）。
- **4 条封闭 IPC（单请求 `<= 8,192 B`，渲染层零路径入参）**：
  - `w31:material-pick`：`{ scopeSnapshot, purpose: 'impact_check' }` → 原生 `openFile`/`multiSelections`/`dontAddToRecent`（禁 `openDirectory`），返 `pickToken`、`expiresInMs <= 60_000`、`files`（无目录/绝对路径）与 `rejected`；
  - `w31:material-authorize`：`{ pickToken, scopeSnapshot, approvedPreviewIds }` → 原子消费一次性 `pickToken`，核 `fstat`/`lstatSync`/`realpathSync.native` 及严格 UTF-8（禁 `\x00`），返 `{ grantId, scopeSnapshot, files: [{ materialRef, displayName, lineCount, contentSha256 }] }`；
  - `w31:material-match`：`{ grantId, scopeSnapshot, categories }` → 每次匹配前重核磁盘元数据与 UTF-8 SHA-256（漂移返 `{ ok: false, code: 'stale' }`），按文件分组返回 `{ ok: true, files: [{ materialRef, displayName, matches: [{ category, lineNumber, startLine, endLine, snippet, inCommentOrString }] }] }`（每文件 `<= 3` 处、上下各 `<= 3` 行、单片段 `<= 1,200` 字符）；
  - `w31:material-revoke`：`{ grantId? }` → 幂等全清并使旧引用返 `{ ok: false, code: 'revoked' }`。
- **硬配额与 14 类必拒矩阵**：`5` 文件 / `256 KiB` / `1 MiB` / `.ts,.tsx,.js,.py,.java`；覆盖取消、路径/未知键/超长、目录、链接/Junction、UNC/设备名/保留设备名/ADS/`8.3`/`subst`、非本地盘符格式（`GetDriveTypeW` 标 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API`）、点前缀/点目录（Win32 `FILE_ATTRIBUTE_HIDDEN` 标 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API`）、敏感文件与带词边界私钥正则（不误杀 `task-id`/`disk-usage`）、二进制/非 UTF-8、超配额、非白名单后缀、TOCTOU、浮窗/跨窗/非聚焦重放、导航/隐藏/崩溃/关闭与 `powerMonitor` `lock-screen`/`suspend` 全量撤销。

## 5. 前端四要素用例与研发影响呈现边界

- 全部用例固定 `executionStatus='not_executed'`（「未执行」，严禁「测试通过 / 已执行」）；五条基准样例为 `3` 可判定 / `2` 待补；同目的去重后分开报告可判定率与四要素齐全率；零改 `CounterExample.tsx` 回跳同一订单。
- 研发影响并列展示「规则依据 / 看到了什么 / 还要验证什么」（固定提示「代码行存在不证明已在生产被调用」），注释/字符串命中或同名无关文件一律降级弱提示/未定位；`ValidationFlow` 全程锁定 `v4`（禁退回 `v3`），撤权/换版/`stale` 立即清零代码片段与行号。
