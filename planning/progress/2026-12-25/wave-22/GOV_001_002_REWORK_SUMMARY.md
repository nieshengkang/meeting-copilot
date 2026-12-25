# Wave 22｜`M22-GOV-001 → M22-GOV-002` 独立复审整改与审签对照记录

- **日期**：2026-12-25
- **基准**：`chore/v1.13.3-release@1d3a557` / `origin/develop@7cdd843`
- **现行已发布运行基线**：`v1.13.3` / `SCHEMA_VERSION = 7` / `8` 个本地只读 MCP 工具（未变更）
- **目标契约状态**：`技术契约已按复审整改待终审`（**尚未实施 · 未授权开工 · S1～S13 全部 `NOT_EXECUTED`**）
- **授权依据**：人工 CTO 2026-12-25 批复（23 号裁决 `OD-044 CLOSED`：D-4 选 B，其余全部选 A；24 号裁决 `OD-045 CLOSED`：M-1～M-4 全部选 A；随审签方案 A：桌面核心不新增运行期开关，MCP 第 9 工具代码常量 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False` 禁环境变量覆盖；10 个触发器有限例外明文禁泛化）。

---

## 1. 变更与新增文件清单

### 1.1 `M22-GOV-001` 核心契约、限定保护基线与核心 7 卡
- 修改：[CCR-024](../../../ccr/CCR-024-structured-action-items-and-summary-templates-draft.md)
- 修改：[03-database/README.md](../../../../docs/03-database/README.md)
- 修改：[01-Local-Core-Contract-v0.1.md](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)（§1 / §2.3 / §3.5 / §5 GOV-001）
- 修改：[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)
- 修改：[03-企业级UI设计规范-v1.2.md](../../../../docs/02-architecture/03-企业级UI设计规范-v1.2.md)
- 修改：[07-testing/README.md](../../../../docs/07-testing/README.md)（§9 核心段 S1～S6/S8/S9/S10-A/S11～S13 及 L98–99 断链修复）
- 修改：[08-engineering/README.md](../../../../docs/08-engineering/README.md)（§5 / §7 CCR-024）
- 修改：[01-上线部署Runbook-v1.0.md](../../../../docs/09-deployment/01-上线部署Runbook-v1.0.md)（§3 / §4 / §7.2 / §10）
- 新增：[`M22-GOV-001.md`](../../../issues/wave-22/M22-GOV-001.md)、[`M22-BE-001.md`](../../../issues/wave-22/M22-BE-001.md)、[`M22-BE-002.md`](../../../issues/wave-22/M22-BE-002.md)、[`M22-BE-003.md`](../../../issues/wave-22/M22-BE-003.md)、[`M22-FE-001.md`](../../../issues/wave-22/M22-FE-001.md)、[`M22-OPS-001.md`](../../../issues/wave-22/M22-OPS-001.md)、[`M22-QA-001.md`](../../../issues/wave-22/M22-QA-001.md)

### 1.2 `M22-GOV-002` MCP 契约、共享基线与扩展 3 卡（承接 GOV-001 交接）
- 修改：[CCR-025](../../../ccr/CCR-025-mcp-readonly-action-items-draft.md)
- 修改：[01-Local-Core-Contract-v0.1.md](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)（§3.8.1 / §5 GOV-002）
- 修改：[02-本地只读MCP-Server配置指南-v1.0.md](../../../../docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md)（§7）
- 修改：[07-testing/README.md](../../../../docs/07-testing/README.md)（§9 `S10-B`）
- 修改：[08-engineering/README.md](../../../../docs/08-engineering/README.md)（§5 / §7 CCR-025）
- 新增：[`M22-GOV-002.md`](../../../issues/wave-22/M22-GOV-002.md)、[`M22-BE-004.md`](../../../issues/wave-22/M22-BE-004.md)、[`M22-QA-002.md`](../../../issues/wave-22/M22-QA-002.md)

### 1.3 计划、台账与归档记录
- 修改：[WAVE_22_PLAN.md](../../../WAVE_22_PLAN.md)
- 修改：[ISSUE_CATALOG.csv](../../../ISSUE_CATALOG.csv)
- 修改：[BLOCKED_QUEUE.md](../../../BLOCKED_QUEUE.md)
- 修改：[WORK_STATE.md](../../../../WORK_STATE.md)（`STATE_VERSION = 85.0`）
- 新增：本文件 `planning/progress/2026-12-25/wave-22/GOV_001_002_REWORK_SUMMARY.md`

> 未触碰：`backend/**`、`frontend/**`、`e2e/**`、`scripts/**`、`tools/**`、`.github/**`、`pyproject.toml`、`package.json`、`package-lock.json`、`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md`（保留本轮前既有改动零新增变动）及既有 3 份 `wave-22/*.md` 历史记录。

---

## 2. 复审缺陷逐条修复落点（3 Blocking + 6 High + 5 Medium + 2 Low）

| 编号 | 级别 | 修复摘要 | 精确文件路径与行号 |
|---|---|---|---|
| `REV-B-01` | Blocking | 建齐全部 10 张 Wave 22 Issue 卡（核心 7 + MCP 3），挂载 `WAVE_22_PLAN` 与 `ISSUE_CATALOG.csv` | `planning/issues/wave-22/M22-*.md`、`planning/WAVE_22_PLAN.md:30-39`、`planning/ISSUE_CATALOG.csv:111-120` |
| `REV-B-02` | Blocking | `action_item_requests` 增 4 列（`operation`/`owner_instance_id`/`created_at_ms`/`lease_expires_at_ms`）与部分唯一索引 `idx_action_item_requests_active_extract`（总显式索引 6→7）；15–30s 续租（≤300s），仅过期或确认本机旧实例退出才转 `unknown` | `CCR-024:45,93-105,284-285`、`03-database/README.md:196,240-254,386`、`Contract 05:106,120`、`WAVE_22_PLAN.md:67,86` |
| `REV-B-03` | Blocking | 冻结 MCP 第 9 工具 4 条硬契约：`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（禁环境变量覆盖）、`build_parser(allow_abbrev=False)`、`isolation_level=None` + `BEGIN`/`ROLLBACK` 单只读快照、共享紧凑序列化器（`separators=(",",":")`、`ensure_ascii=False`）硬断言 `<= 4000` | `CCR-025:8,23,26,62,91-94`、`Contract 01:336-337,348,395`、`MCP 配置指南:104`、`07-testing:131`、`08-engineering:66,79`、`WAVE_22_PLAN.md:22,135,138`、`M22-BE-004.md` |
| `REV-H-01` | High | `Database.initialize()` 改用 `isolation_level=None`，核验 `WAL` + `foreign_keys=ON` 后唯一一次 `BEGIN IMMEDIATE`，按序完成建表→v6/v7→v8→默认行→校验→登记→`COMMIT` | `CCR-024:39,409`、`03-database/README.md:184-185`、`Runbook:107`、`07-testing:121`、`WAVE_22_PLAN.md:67` |
| `REV-H-02` | High | `action_items` 加 `title = trim(title)`、`owner_name <= 120`、`due_text <= 120`；触发器 `length(trim(NEW.evidence_quote)) > 0`；3 个失效触发器刷新 `updated_at` | `CCR-024:57,59-60,136,151,163,166,186,197`、`03-database/README.md:206,208-209,273,288,300,303,323,334`、`07-testing:121` |
| `REV-H-03` | High | `complete_chat_response` 严禁复制 `RemoteProtocolError` `stale_retry` 重放；发送后异常淘汰坏连接即报，仅建连前错误可重试；单次 `min(60s, remaining_total_300s)` 与每窗前总预算 `504` | `CCR-024:231-232,412`、`Contract 01:258,394`、`Contract 05:78,452`、`07-testing:129`、`WAVE_22_PLAN.md:32,119` |
| `REV-H-04` | High | `/export` 非 GET 鉴权后直返 `405`（附 `Allow: GET`）；`format: str` 返 `400` 禁回显原值；`SecretRedactingFilter` 三出口全状态码剥离查询串；CSV 跳过 Unicode 空白与 `Cc`/`Cf`（含 BOM 与 `\u200b`）；MD 换行转空格并转义 `|\[]()<>` 与反引号 | `CCR-024:29,348,355,365,367`、`Contract 01:28,85,394`、`Contract 05:112,310,315,418-420`、`07-testing:125,128,130`、`WAVE_22_PLAN.md:95,113,129` |
| `REV-H-05` | High | 输入快照必含 `(speaker_id, name)`（`rename_speaker` 触发 `409 stale_input`）；`PATCH` 不调 LLM 降标 `unverified`；`task_span` 出现次数 ≠ 1 降标清三字段；`evidence_quote` ≤ 400 字不拼 `...`；最大 `20` 窗上限（`422`）与预估窗数告知 | `CCR-024:243,274-275,283,358`、`Contract 05:83,103,107,310,425`、`UI v1.2:92,149`、`07-testing:122-123`、`WAVE_22_PLAN.md:74,80-81` |
| `REV-H-06` | High | `POST /summary` 同事务写纪要与用量、部分失败与 `409` 结算已知消耗、删会 `404` 零补账；`SummaryGenerateRequest`/`SummaryUpdateRequest` `extra="forbid"`；彻底删除 `HistoryPage.tsx:926-941`（全 4 模板） | `CCR-024:320,364,414-415`、`Contract 05:35,61,114,134,150,452`、`UI v1.2:92,149`、`07-testing:126`、`WAVE_22_PLAN.md:36,101` |
| `REV-M-01` | Medium | `act_<32-hex>` 独立 ID；冻结 7 值 `details.reason` 枚举；不存在 `meeting_id` 列表与导出均返 `200` 空 | `CCR-024:344,347,357`、`Contract 05:307-308,314,380,418,452`、`07-testing:125,128`、`WAVE_22_PLAN.md:94,113` |
| `REV-M-02` | Medium | `McpServer.handle()` 拒非对象 `params`（带 `id` 统一 `-32602`、无 `id` 通知静默 `None`）；异常进 `server.py:172` 前截断零回显；`open_readonly` 路径 `?/#/%` URI 安全编码 | `CCR-025:8,24,63-64,92,94`、`Contract 01:338,348,395`、`07-testing:131`、`WAVE_22_PLAN.md:135,137` |
| `REV-M-03` | Medium | 修正 `Runbook §3 L37` 过期「日志不落盘」为 CCR-014 真实行为并补 `MC_LOG_FILE_ENABLED`；更新 `§7.2` v8 WAL 备份/裸 v7 写风险/物理恢复需单独授权 | `docs/09-deployment/01-上线部署Runbook-v1.0.md:37,50,99-118` |
| `REV-M-04` | Medium | 落实方案 A（桌面核心隔离专题分支全量验收后整体合入 `develop`，不新增桌面运行期开关），移除 S5/S11 悬空断言，移除 `BE-002` 中 `core/{feature_flags,config}.py` | `CCR-024:375,418`、`Contract 01:28,394`、`08-engineering:66`、`Runbook:221`、`07-testing:132`、`WAVE_22_PLAN.md:22,33,94,145` |
| `REV-M-05` | Medium | 固化 `MeetingRepository.apply_speaker_assignments` 4 步事务恢复顺序 | `CCR-024:221,410`、`03-database/README.md:361`、`07-testing:121`、`WAVE_22_PLAN.md:68` |
| `REV-L-01` | Low | `origin='ai'` 检查使用 `lower(provider)`，并在领域层统一规范化为小写 | `CCR-024:45,78-79`、`03-database/README.md:227-228`、`07-testing:121` |
| `REV-L-02` | Low | 手工 `POST` 带 `source_utterance_id` 取本句原文纯连续前缀（≤ 400 字、不拼 `...`），空白原句拒收 `422`，有效绑定初始 `verified` | `CCR-024:346,416`、`Contract 05:374,452`、`07-testing:123`、`WAVE_22_PLAN.md:80` |

### 2.1 第二轮独立对抗式复审整改对照（1 Blocking + 2 High + 3 Medium + 3 Low）

| 编号 | 级别 | 范围 | 修复摘要 | 落点文件 |
|---|---|---|---|---|
| `NEW-B-01` | Blocking | GOV-001 | `action_item_requests.state` 新增 `'joined'`；leader 写 `'pending'`（保留跨进程部分唯一索引），同进程 joiner 以各自 `request_id` 写 `'joined'` 绑定 `run_id`；提交/失败/过期回收原子更新全部 `('pending','joined')` | `CCR-024:96,284-287,409,411`、`03-database:245`、`Contract 05:106`、`07-testing:121,124`、`WAVE_22_PLAN.md:67,86`、`M22-BE-002.md:17,25` |
| `NEW-H-01` | High | GOV-001 | 移除 Starlette Path Converter 作为 405 替代方案（避免绕过 `Depends(require_auth_token)` 导致未鉴权先返 405 及 `errors.py:153-169` 丢 `Allow: GET`）；强制 `/export` 显式鉴权非 GET 处理器返回 `405` + `headers={"Allow": "GET"}`，并要求 `_handle_http_exception` 透传 `exc.headers` | `CCR-024:348`、`Contract 05:316`、`M22-BE-002.md:20` |
| `F-1` | High | GOV-002 | 保持 `MCP_ACTION_ITEMS_BUILD_ENABLED = False` 禁环境变量绕过，拆分 `S10-B` 为 Tier 1（默认 `False` 构建 fail-closed + 进程内构造注入 `S10-B #1–#4`）与 Tier 2（仅 CTO 单独授权隔离分支 `True` 构建测 `S10-B #5`，禁合入 `develop`） | `CCR-025:23,69,95`、`07-testing:131`、`WAVE_22_PLAN.md:135,139`、`M22-BE-004.md:39`、`M22-QA-002.md:19-24` |
| `NEW-M-01` / `F-2` | Medium | GOV-001 / 002 | 统一清除残留 `ARCHITECTURE APPROVED` / `技术契约已于 2026-12-25 获批` 状态表述为「技术契约已按复审整改待终审（尚未实施 · 未授权开工）」 | `03-database:7,35`、`OPEN_DECISIONS:50-51`、`WAVE_22_PLAN.md:133,212,216`、`CCR-024:26,313`、`CCR-025:83` |
| `NEW-M-02` | Medium | GOV-001 | `M22-BE-002` 明确补齐向 `M22-BE-003` 交接的 `v1enh_repo.py` 纪要仓储接口（`SummaryRecord` `template_id`/`revision`、原子 CAS `upsert_summary` + 同事务 `usage_records`、CAS `update_summary_content`） | `M22-BE-002.md:14,24,36` |
| `F-3` | Medium | GOV-002 | 非对象 `params` 统一锁定确定性错误码 `-32602`（顶层非对象 `message` 保持 `-32600`），并明确无 `id` 通知即使 `params` 非法亦静默返回 `None` | `CCR-025:63,94`、`Contract 01:348,395`、`07-testing:131`、`WAVE_22_PLAN.md:137`、`M22-BE-004.md:22,30`、`M22-QA-002.md:19` |
| `NEW-L-01` | Low | GOV-001 / 002 | `M22-GOV-001` 与 `M22-GOV-002` 的 `Allowed Modules` 补齐实际维护的计划与台账文件 | `M22-GOV-001.md:8`、`M22-GOV-002.md:8` |
| `NEW-L-02` | Low | GOV-001 | 补齐 3 条实现精度约束：`request.query_params` 显式拒绝 `/export` 与 `DELETE` 未知查询参数、日志查询串剥离覆盖可选尾斜杠及子路径、领域层先做全 Unicode `.strip()` | `CCR-024:346-347,367`、`M22-BE-002.md:18,20` |
| `F-4` | Low | GOV-002 | 修正 `CCR-025:96` 链接显示文本拼写 `[GOV_01_002_REWORK_SUMMARY.md]` → `[GOV_001_002_REWORK_SUMMARY.md]` | `CCR-025:96` |

---

## 3. `G1-01～G1-10`、`G1-DOC`、`G2-01～G2-05`、`G2-DOC` 对照表

| 项 | 落点文件与精确行号 |
|---|---|
| `G1-01` | `CCR-024:39,45-106,409`；`03-database/README.md:184-254` |
| `G1-02` | `CCR-024:47,124-221,410`；`03-database/README.md:136,264-361`；`08-engineering/README.md:79` |
| `G1-03` | `CCR-024:274-285,411`；`Contract 05:105-108` |
| `G1-04` | `CCR-024:231-232,412`；`Contract 01:258,394`；`Contract 05:78` |
| `G1-05` | `CCR-024:243,274-275,413`；`Contract 05:83,103` |
| `G1-06` | `CCR-024:291-294,320,414`；`Contract 05:57-62` |
| `G1-07` | `CCR-024:320,364,415`；`Contract 05:35,134,150`；`UI v1.2:92,100,149` |
| `G1-08` | `CCR-024:344-359,416`；`Contract 01:85,394`；`Contract 05:307-425` |
| `G1-09` | `CCR-024:364-367,417`；`Contract 01:28,394`；`Contract 05:111-114` |
| `G1-10` | `CCR-024:375,418`；`Runbook:37,50,99-118,221`；`08-engineering/README.md:66` |
| `G1-DOC` | `CCR-024:419`；上述 7 份核心保护基线文档及 `planning/issues/wave-22/M22-{GOV-001,BE-001,BE-002,BE-003,FE-001,OPS-001,QA-001}.md` |
| `G2-01` | `CCR-025:8,23,91`；`Contract 01:336,395`；`08-engineering/README.md:66,79` |
| `G2-02` | `CCR-025:24,26,92`；`Contract 01:337-338,395` |
| `G2-03` | `CCR-025:29-51,93`；`Contract 01:340-347` |
| `G2-04` | `CCR-025:62-64,94`；`Contract 01:348,395` |
| `G2-05` | `CCR-025:66-70,95`；`MCP 配置指南:104-155`；`07-testing:131` |
| `G2-DOC` | `CCR-025:96`；`Contract 01 §3.8.1/§5`、`MCP 配置指南 §7`、`07-testing §9 S10-B`、`08-engineering §5/§7` 及 `planning/issues/wave-22/M22-{GOV-002,BE-004,QA-002}.md` |

---

## 4. 未执行声明（`NOT_EXECUTED`）

- 未运行业务单元/集成/E2E 测试与前端构建，未运行 `tools/check-architecture.py`。
- 未连接、迁移或修改任何真实 SQLite 数据库。
- 未联网调用云端模型，未修改任何业务代码，未执行 `git commit` / `git push`。
- `S1～S13`（含 `S10-A` 与 `S10-B`）全部保持 `NOT_EXECUTED`。
- `M22-GOV-001` 与 `M22-GOV-002` 保持 `REVIEW`，等待下一轮独立对抗式复审通过后再提交人工 CTO 审批开工。
