# CCR-010 转写与纪要多格式导出（Transcript & Summary Export）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M16-BE-002](../issues/wave-16/M16-BE-002.md) / [M16-FE-001](../issues/wave-16/M16-FE-001.md)（Wave 16）
- **当前 Contract**：[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §1.1、§3.1、§3.2；[03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §4.2
- **发现的问题**（人话）：会议结束后只能导出纪要 `.md`；**转写完全无法导出**（没有任何接口）；纪要无法直接发给不装 Markdown 阅读器的人。GitHub 同类项目 6/14 支持多格式导出（如 buzz / vibe 导出 SRT / VTT / PDF / DOCX）。
- **是否已有 SSOT / PRD 支撑**：部分——PRD §5.9「支持导出 `.md`、一键复制」已实现；**转写导出与 docx / html 属新增能力**。
- **建议变更**：
  1. **新增** `GET /api/v1/meetings/{meeting_id}/transcript/export`
     - Query：`format=srt|vtt|txt|md`（必填）、`channel=all|loopback|mic`（默认 `all`）；
     - `srt`：序号 + `HH:MM:SS,mmm --> HH:MM:SS,mmm` + `说话人名：文本`，一条 utterance 一个 cue；
     - `vtt`：`WEBVTT` 头 + `HH:MM:SS.mmm` 时间轴；
     - `txt`：`[HH:MM:SS] 说话人名：文本`；
     - `md`：`# 会议主题` + 按时间排序的列表；
     - 响应：`text/plain; charset=utf-8`（`vtt` 为 `text/vtt; charset=utf-8`）+ `Content-Disposition: attachment`（沿用现有 ASCII 兜底 + `filename*=UTF-8''` 模式）。
  2. **扩展** `GET /api/v1/meetings/{meeting_id}/summary/export`：新增 `format=md|docx|html`（默认 `md`，**完全向后兼容**）；
     - `docx`：用既有 `python-docx` 渲染（`#` → Title、`##` → Heading 2、`###` → Heading 3、列表项 → 项目符号段落、代码块 → 等宽段落）；
     - `html`：零依赖自包含文件（内联 CSS、无外链资源），仅渲染标题 / 段落 / 列表 / 代码块子集，**所有正文做 HTML 转义**。
  3. **PDF 不走后端**：由前端 Electron `webContents.printToPDF` 基于导出 HTML 本地生成（零新依赖）。
  4. **错误码**：会议不存在 `404 MEETING_NOT_FOUND`；纪要未生成 `404 SUMMARY_NOT_FOUND`；无转写 `404 TRANSCRIPT_NOT_FOUND`（新增）；格式 / 通道不支持 `400 VALIDATION_ERROR`。
- **影响范围**：
  - 模块影响：`backend/app/api/routes_v1enh.py`、`backend/app/domain/v1enh/{service,export}.py`（新增 `export.py`）、`backend/app/core/errors.py`（新增 `TRANSCRIPT_NOT_FOUND`）；
  - API 影响：新增 1 个只读接口 + 现有纪要导出新增 1 个可选查询参数；
  - Schema / DB 影响：无（`SCHEMA_VERSION = 6`）；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：历史纪要页新增「导出」下拉菜单（保留既有 `data-testid="history-export-summary-btn"` 默认行为为 `.md`）；主进程新增受控 `printToPDF` IPC；
  - 测试影响：`backend/tests/test_v1enh_api.py`、`e2e/test_m5_v1_enhancements_smoke.py`、前端历史页与 preload 测试。
- **是否涉及产品裁决**：`YES`（新增能力；须先由人工 CTO 裁决并记入 `docs/01-prd/` 增量裁决补充，再落契约）

---

## 1. 审批

- **人工 CTO**：**2026-12-12 批准纳入 V1**（采纳 §2 建议裁决条款，记入 [20 号增量裁决](../../docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md)）。
- **保护基线变更**：`docs/04-api/05-...md` §3.1（新增 `format` 参数）、§3.2（新增转写导出接口）、§3.5（新增错误码）、§4 修订记录。

## 2. 建议裁决条款（草案，供 20 号增量裁决采纳）

> 确认「转写与纪要多格式导出」纳入 V1 范围：转写支持 `SRT / VTT / TXT / MD`，纪要在 `MD` 之外支持 `DOCX / HTML`，PDF 由客户端本地打印生成；全部在本机生成，不外发、不新增第三方依赖、不升 Schema；不改变「默认不保存原始音频」与既有删除级联规则；导出内容仍受 `X-MC-Token` 鉴权保护。

## 3. 验证（待 `M16-BE-002` / `M16-FE-001` 完成后补全）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| 后端 | `pytest backend/tests -q` | 291 passed |
| 契约冒烟 | `pytest e2e -q -rs` | 30 passed，0 skip |
| 前端 | `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` | PASS（typecheck + 48 files / 219 passed + build） |
| 导出物人工核验 | docx / html / srt / vtt 各打开一次 | `NOT_EXECUTED`（自动结构核验已通过；人工目检与桌面真机 PDF 留待发布前） |

## 4. 回滚方案

- 移除新增路由与 `format` 分支即可；无 Schema / 数据迁移，历史纪要与转写不受影响。

## 5. 遗留

- 导出文件不含解释卡片与追问记录（保持「纪要 + 转写」两类导出，避免范围膨胀）；是否导出解释由后续裁决决定。
- docx 渲染仅覆盖 Markdown 常用子集，复杂表格按纯文本段落输出。
