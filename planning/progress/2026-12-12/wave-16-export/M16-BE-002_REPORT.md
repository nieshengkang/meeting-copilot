# M16-BE-002 任务报告：转写 SRT/VTT/TXT/MD 导出与纪要 DOCX/HTML 导出

- **Issue**：[planning/issues/wave-16/M16-BE-002.md](../../../issues/wave-16/M16-BE-002.md)
- **分支 / worktree**：`feat/wave-16-streaming-export-eval` @ `F:\chongwu\wt-wave-16`（基线 `26c6307`）
- **执行角色**：Backend（`be002`）
- **日期**：2026-12-12
- **状态**：`DONE`（AC-1 ~ AC-6 全部满足；人工目检导出物为 `NOT_EXECUTED`）
- **依据**：[20 号增量裁决](../../../../docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) · [CCR-010](../../../ccr/CCR-010-transcript-and-summary-export.md) · [Contract 05 §3.1 / §3.2 / §3.5 / §4](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)

---

## 1. 改动文件（全部在 Issue 的 Allowed Modules 内）

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/domain/v1enh/export.py` | 新增 | 纯本地渲染器：转写 `srt / vtt / txt / md`、纪要 `docx / html`、`ExportArtifact`、文件名构造、极简 Markdown 块解析器 |
| `backend/app/domain/v1enh/service.py` | 修改 | `export_summary(meeting_id, *, format="md")` 返回 `ExportArtifact`（原 `tuple[str, str]`，唯一调用方为路由，已同步）；新增 `export_transcript(meeting_id, *, format, channel="all")` |
| `backend/app/api/routes_v1enh.py` | 修改 | 新增 `GET /api/v1/meetings/{meeting_id}/transcript/export`；纪要导出新增 `format` 查询参数；抽取 `_attachment_response()`（ASCII 兜底 + `filename*=UTF-8''`） |
| `backend/app/core/errors.py` | 修改 | 新增 `ErrorCode.TRANSCRIPT_NOT_FOUND` |
| `backend/tests/test_v1enh_unit.py` | 修改 | 新增 4 个单元测试（生成器 / docx / html / 文件名） |
| `backend/tests/test_v1enh_api.py` | 修改 | 401 列表补新接口；新增 1 个集成测试（多格式 + 渠道过滤 + 错误码） |
| `e2e/test_m5_v1_enhancements_smoke.py` | 修改 | 新增 1 个跨进程冒烟测试 + 3 个辅助函数 |

未改动：`SCHEMA_VERSION`（仍为 6）、`backend/app/api/schemas.py`、`backend/app/storage/**`、`planning/` 台账、任何 `frontend/**`、任何 `docs/**`。

## 2. 最终接口行为

### 2.1 转写导出（新增）

`GET /api/v1/meetings/{meeting_id}/transcript/export?format=srt|vtt|txt|md&channel=all|loopback|mic`

- `format` 必填；`channel` 默认 `all`。
- 一条 utterance 一个字幕 cue，时间轴取 `utterances.start_ms / end_ms`；序号连续；保证 `end > start`（退化行 `end_ms <= start_ms` 时 `end = start + 1`，不丢内容）。
- cue 文本为 `说话人名：文本`（换行折叠为单行）；`txt` 为 `[HH:MM:SS] 说话人名：文本`；`md` 为 `# 会议转写：{标题}` + 列表。
- `Content-Type`：`text/plain; charset=utf-8`（`vtt` 为 `text/vtt; charset=utf-8`）。
- `Content-Disposition`：`attachment; filename="{meeting_id}-transcript.{ext}"; filename*=UTF-8''{UTF-8 百分号编码}`，UTF-8 文件名为 `{清洗后的会议标题}-会议转写.{ext}`。
- 错误码：非法 `format` / `channel` → `400 VALIDATION_ERROR`（先于会议存在性校验）；会议不存在 → `404 MEETING_NOT_FOUND`；过滤后无转写 → `404 TRANSCRIPT_NOT_FOUND`；缺 `format` → `422 VALIDATION_ERROR`（FastAPI 必填参数校验）；无 Token → `401 UNAUTHORIZED`。

### 2.2 纪要导出（扩展，向后兼容）

`GET /api/v1/meetings/{meeting_id}/summary/export?format=md|docx|html`（默认 `md`）

- `md`：与改动前完全一致（`text/markdown; charset=utf-8`，同一文件名与响应体）。
- `docx`：`application/vnd.openxmlformats-officedocument.wordprocessingml.document`；用既有 `python-docx` 渲染标题层级（`#`→Heading 1 … `######`→Heading 6）、无序 / 有序列表、围栏代码块（等宽字体）、引用、GFM 表格（Table Grid + 表头加粗）、行内 `**粗体**` / `*斜体*` / `` `代码` ``。
- `html`：`text/html; charset=utf-8`；零依赖自包含文件（内联 CSS、无外链 / 无脚本 / 无 `url()` / 无 `@import`）；**正文全部 HTML 转义**后再做受限行内标记；链接与图片不渲染为外链。
- 错误码：非法 `format` → `400 VALIDATION_ERROR`；纪要未生成 → `404 SUMMARY_NOT_FOUND`；会议不存在 → `404 MEETING_NOT_FOUND`；无 Token → `401`。

## 3. 测试命令与真实结果

环境：`F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe`，workdir `F:\chongwu\wt-wave-16`。

| # | 命令 | 结果 |
|---|---|---|
| 1 | `python tools/check-architecture.py` | **5/5 PASS，0 违规**（`NO_WILDCARD_BIND` 67 / `NO_CROSS_DOMAIN_IMPORT` 25 / `NO_API_DIRECT_SQLITE` 12 / `NO_PROVIDER_IMPORT_API` 12 / `NO_RENDERER_NODE_IMPORT` 68 文件） |
| 2 | `pytest backend/tests/test_v1enh_api.py backend/tests/test_v1enh_unit.py -q` | **17 passed**，1 warning（Starlette TestClient 弃用提示），8.00s |
| 3 | `pytest e2e/test_m5_v1_enhancements_smoke.py -q -rs` | **4 passed**（原 3 + 新增 1），0 skip，8.37s |
| 4 | `pytest backend/tests -q`（额外全量回归） | **279 passed**（基线 274 + 新增 5），1 warning，65.07s |

新增测试覆盖：

- 单元：SRT / VTT / TXT / MD 生成器（含多行文本折叠、零时长兜底、空输入）；docx 渲染（Heading 1 + 7 个 Heading 2、List Bullet / List Number、代码块、表格、脚本内容保持字面文本）；html 自包含与转义（`&lt;script&gt;`、`&amp;`、`&quot;`，无 `http(s)://` / `<link` / `<script` / `@import` / `url(`）；文件名清洗与扩展名。
- 集成：四格式下载与 `Content-Disposition`（ASCII 兜底 + UTF-8 解码校验）、SRT 时间轴与 `GET /utterances` 逐条一致、`channel` 过滤、纪要 `md` 默认与显式一致 / `docx` OOXML / `html` 转义、`400` / `404 MEETING_NOT_FOUND` / `404 TRANSCRIPT_NOT_FOUND` / `404 SUMMARY_NOT_FOUND` / `422`（缺 `format`）、401 列表含新接口。
- E2E（真实 Python 子进程 + 127.0.0.1 + 临时 `MC_DATA_DIR`）：上述链路跨进程复验，并含无 Token `401`、以及用「仅 loopback 的回放会议 + `channel=mic`」验证 `404 TRANSCRIPT_NOT_FOUND`。

### 3.1 导出物样本核验（自动结构核验）

用合成数据在系统临时目录生成 6 个样本并做结构校验（未写入仓库）：`transcript.srt` 319 B、`transcript.vtt` 329 B、`transcript.txt` 246 B、`transcript.md` 305 B、`summary.html` 2,355 B、`summary.docx` 37,237 B。

- SRT / VTT：时间戳正则全部匹配，3 个 cue，`end > start`（退化行 6000 → 6001 ms）。
- DOCX：用 `python-docx` 重新打开，1 个 Heading 1 + 7 个 Heading 2、1 张 2 行表格，`<script>alert(1)</script>` 以字面文本存在。
- HTML：解析后标签集合仅 `blockquote body h1 h2 head html li main meta ol p style table tbody td th thead title tr ul`，无 `script / link / img / iframe`，无 `src` / `href` 外链属性。

**人工目检（Word / WPS / 浏览器打开）`NOT_EXECUTED`**，留待人工验收。

## 4. Mock / Real 边界

- 全部测试使用 Mock LLM、Mock Embedding 与 Replay provider（`is_mock == true`）；未使用真实云端 Key、真实声卡。
- 导出渲染为纯本机计算（`python-docx` + 标准库），无任何网络调用；本任务不涉及音频、ASR、LLM、Embedding 真实链路。
- Electron 桌面端下载与 PDF 本地打印属 `M16-FE-001` 范围，本任务 `NOT_EXECUTED`。

## 5. 与裁决 / 契约的一致性

- 20 号裁决第 1、2 项（转写四格式、纪要 docx / html）已实现；第 3 项 PDF 交由前端；第 4 项「不导出解释卡片与追问记录」严格遵守。
- 硬约束：零新增第三方依赖、零 Schema 迁移、零外发、导出接口仍受 `X-MC-Token` 保护。
- Contract 05 §3.1 / §3.2 / §3.5 已由主控按 CCR-010 修订，本实现与之一致。

## 6. 遗留与风险

1. **退化时间轴**：`end_ms <= start_ms` 的 utterance 以 `+1ms` 兜底以保证字幕语法合法，与原始 `end_ms` 有 1ms 差异（仅退化行）。
2. **校验顺序**：非法 `format` / `channel`（400）先于会议存在性（404）；缺 `format` 为 422 而非 400（FastAPI 必填参数校验）。
3. **Markdown 子集**：docx / html 仅覆盖标题、段落、无序 / 有序列表、围栏代码块、引用、GFM 表格；任务列表 `- [ ]`、嵌套缩进、链接、图片按文本保留；无分隔行的管道行按普通段落处理。
4. **文件名加固**：ASCII 兜底文件名新增白名单清洗（`[^A-Za-z0-9._-]` → `_`），正常 `mtg_*` ID 行为不变；这是对既有纪要导出头的轻微加固，防止路径参数污染响应头。
5. **返回类型变更**：`V1EnhService.export_summary` 由 `tuple[str, str]` 改为 `ExportArtifact`；仓库内唯一调用方（路由）已同步，若未来有外部调用方需一并调整。
6. **体积**：docx 体积随内容线性增长（样本 37 KB），超长会议未做分卷或流式写出。
7. **人工目检未执行**：见 §3.1。
