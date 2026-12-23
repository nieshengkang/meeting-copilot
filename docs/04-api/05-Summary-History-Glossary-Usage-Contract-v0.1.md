# 05 — Summary, History Search, Glossary & Usage Contract v0.1（M5 V1.0 增强收官契约）

- **状态**：Approved（随 Wave 5 规划 PR 批准生效；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订，修订点见文末「修订记录」）
- **适用阶段**：Wave 5（M5 V1.0 收官：会后一键纪要与 `.md` 导出、历史会议回看与跨会议全文搜索、术语表自动抽取/会中高亮/热词同步、本地用量与费用估算）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-PRD-Meeting-Copilot-v1.0.md §5.7, §5.9, §5.10, §9](../01-prd/01-PRD-Meeting-Copilot-v1.0.md)

---

## 1. 核心业务规则

### 1.1 会后一键纪要与 `.md` 导出（PRD §5.9）
- **固定 7 块 Markdown 结构**：
  1. `## 1. 会议信息`（主题、开始时间、时长、参会说话人列表）
  2. `## 2. 议题列表`（按时间顺序）
  3. `## 3. 核心结论`
  4. `## 4. 需求变更点`（相对历史 PRD 的新增/修改/删除，附 `📎 文档名 › 章节` 出处；无检索出处时如实写明，严禁编造）
  5. `## 5. 待确认问题`（会上未明确点 + 解释卡片「你可以问」中尚未在会中追问回答的问题）
  6. `## 6. Action Items`（负责人按说话人推断 + 待办事项）
  7. `## 7. 风险与依赖`
- **长会议 Map-Reduce**：当待汇总的 `utterances` + `segments` 总字符数超过阈值（默认 `6000` 字符，支持测试注入缩短阈值）时，按时间窗切分多批先生成阶段摘要（Map），再汇总输出最终 7 块纪要（Reduce），响应字段标明 `used_map_reduce: true`。
- **可编辑与导出**：支持人工修改并保存 `PUT /api/v1/meetings/{id}/summary`，以及 `GET /api/v1/meetings/{id}/summary/export` 直接下载 `.md` 文件。

### 1.2 历史会议与跨会议全文搜索（PRD §5.10）
- 列表返回所有历史会议（按 `started_at DESC` 排序），包含 `speaker_count`、`utterance_count`、`segment_count`、`has_summary`；
- 跨会议全文搜索同时检索 `utterances.text` 与 `explanations.content_md`，返回匹配类型（`utterance` / `explanation`）、高亮上下文片段、`start_ms`、对应 `meeting_id`、`utterance_id` / `segment_id`；
- 删除会议时级联删除该会议下的 `utterances`、`segments`、`explanations`、`meeting_qas`、`summaries` 与 `usage_records`（若会议正在进行中返回 `409 MEETING_ALREADY_ACTIVE`）。

### 1.3 术语表、会中高亮与热词同步（PRD §5.7）
- 每个知识库维护独立术语表 `kb_terms`（`term`, `definition`, `source_chunk_id`, `source_doc_id`, `source_doc_name`, `source_heading_path`）；
- 支持手动增删改及一键自动抽取 `POST /api/v1/kbs/{kb_id}/terms/extract`（Mock 模式基于业务词/括号释义/标题规则确定性抽取并标 `is_mock: true`，云端模式调用 LLM 抽取）；
- 同库同名术语（忽略大小写与首尾空白）不允许重复（返回 `409 TERM_CONFLICT`）；
- 当 `settings.asr.hotwords_enabled == true` 时，开会建连按优先级聚合去重热词：① 启用术语表词条 → ② 当前会议标题核心专有词 → ③ 当前会议关联启用知识库的文档标题与 `heading_path` 核心专有词（上限 100 词，单条 2~32 字符，严禁外发知识库正文），聚合规则详见 Contract 03 §2.7；`GET /api/v1/terms/active` 仍返回当前生效术语与 `hotwords` 列表，供前端在转写面板与解释卡片中实时高亮与悬浮释义。

### 1.4 本地用量与费用估算（PRD §9 成本 & Wave 14 17 号增量裁决）
- 仅在本地 SQLite 统计，绝不上报任何遥测；
- 每次回放/监听、解释、追问、纪要生成、术语抽取、向量化记录一条 `usage_records`（记录 `asr` 音频毫秒数、`llm`/`embedding` 估算输入/输出 token 数与参考估算费用 CNY，并标注 `is_mock`；Mock 模式下 `estimated_cost_cny == 0.0` 但保留估算 token/时长便于评估真实用量）；
- **Wave 14（`CCR-006` / 17 号增量裁决）**：
  - 后端内置按 `(kind, provider, model 前缀)` 匹配的参考单价表（更新日期 `2026-12-11`，仅作用于新写入记录，不回算历史），未命中回退通用参考单价并标 `basis = generic`；现行条目与官方来源见 [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md)；
  - 实时会议结束时按实际启用的每一路独立 ASR 通道分别记账（双路各记 1 条，单路/回放记 1 条）；
  - 新增 `GET /api/v1/usage/by-provider` 与 `GET /api/v1/usage/daily` 两个纯本地聚合只读接口，按本地时区自然日分桶、空日补零、默认隔离 Mock（`include_mock = false`）。

### 1.5 架构解耦铁律（防 `NO_CROSS_DOMAIN_IMPORT` 违规）
- 新增领域包 `backend/app/domain/v1enh/`（含 `summary.py`、`glossary.py`、`usage.py`、`service.py`），**严禁**导入 `app.domain.kb` / `app.domain.realtime` / `app.domain.explain` / `app.domain.session_state`；
- 所有跨领域协作与仓储注入统一在 `backend/app/main.py` 组装。

### 1.6 会议沉淀回知识库（历史纪要页）
- 历史纪要详情页「沉淀到知识库」将当前纪要 `content_md` 以 `.md` 文件上传至用户选定的已启用知识库（仅 1 个启用库时默认使用该库；存在 ≥ 2 个启用库时先弹窗让用户选择目标库）；复用 Contract 02 §4.2 上传接口，无新增 REST / WS 契约；
- 默认以 **`conflict_policy=ask`** 提交；若目标库已存在同名文档（返回 `409 DOC_CONFLICT`），弹出冲突确认对话框由用户明确选择「覆盖旧文档」（`overwrite`）、「作为新版本保留」（`keep_new_version`）或「取消」，**严禁未经用户确认静默覆盖同名文档**（2026-12-23，[CCR-021](../../planning/ccr/CCR-021-summary-deposit-collision-policy.md)）；
- 无启用知识库、读取库列表失败或处于演示/离线态时降级为复制 Markdown 到剪贴板并给出准确反馈（不可用/拒绝/成功分别提示）；上传失败时弹窗显示原因并保留重试/复制/取消入口。

---

## 2. SQLite 持久化模型（Schema v6，`backend/app/storage/` 唯一管理）

- `summaries`：`meeting_id` (PK), `content_md`, `model`, `provider`, `is_mock` (bool), `used_map_reduce` (bool), `updated_at`, `created_at`
- `kb_terms`：`id`, `kb_id`, `term`, `definition`, `source_chunk_id`, `source_doc_id`, `source_doc_name`, `source_heading_path`, `created_at`, `updated_at`（唯一约束 `(kb_id, lower(term))`）
- `usage_records`：`id`, `meeting_id`, `kind` (`asr|llm|embedding`), `provider`, `model`, `is_mock` (bool), `audio_ms`, `input_tokens`, `output_tokens`, `estimated_cost_cny`, `created_at`（索引：`idx_usage_records_meeting`、`idx_usage_records_kind`、`idx_usage_records_created_at`）

---

## 3. REST 接口清单（全部需 `X-MC-Token` 鉴权）

### 3.1 会后纪要
- `POST /api/v1/meetings/{meeting_id}/summary` — Request: `{ "force_regenerate"?: false }` → Response `200`:
  ```json
  {
    "meeting_id": "mtg_xxx",
    "content_md": "# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n...",
    "model": "mock-gpt",
    "provider": "mock",
    "is_mock": true,
    "used_map_reduce": false,
    "created_at": "...",
    "updated_at": "..."
  }
  ```
- `GET /api/v1/meetings/{meeting_id}/summary` — 返回已生成纪要（未生成返回 `404 SUMMARY_NOT_FOUND`）
- `PUT /api/v1/meetings/{meeting_id}/summary` — Request: `{ "content_md": "..." }` → Response `200`（人工编辑保存）
- `GET /api/v1/meetings/{meeting_id}/summary/export` — Response `200`（`Content-Type: text/markdown; charset=utf-8`，`Content-Disposition: attachment; filename="..."`）
  - 新增可选 Query `format=md|docx|html`（默认 `md`，完全向后兼容）：`docx` 返回 `application/vnd.openxmlformats-officedocument.wordprocessingml.document`，`html` 返回零依赖自包含 `text/html; charset=utf-8`（正文全部 HTML 转义）；PDF 由客户端本地打印生成，不经后端（2026-12-12，[20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)）

### 3.2 历史会议与全文搜索
- `GET /api/v1/meetings` — Query: `limit=50&offset=0` → Response `200`:
  ```json
  {
    "items": [
      {
        "id": "mtg_xxx",
        "title": "会员积分V3评审",
        "status": "ended",
        "source_mode": "replay",
        "started_at": "...",
        "ended_at": "...",
        "duration_s": 120,
        "speaker_count": 2,
        "utterance_count": 12,
        "segment_count": 4,
        "has_summary": true
      }
    ],
    "total": 1
  }
  ```
- `GET /api/v1/meetings/search` — Query: `q=<keyword>&limit=30` → Response `200`:
  ```json
  {
    "query": "滚动12个月",
    "items": [
      {
        "meeting_id": "mtg_xxx",
        "meeting_title": "会员积分V3评审",
        "started_at": "...",
        "hit_type": "utterance | explanation",
        "utterance_id": "utt_xxx",
        "segment_id": null,
        "speaker_name": "他人",
        "start_ms": 1200,
        "snippet": "...积分过期改成滚动12个月..."
      }
    ]
  }
  ```
- `DELETE /api/v1/meetings/{meeting_id}` — 级联删除整场会议（进行中会议返回 `409 MEETING_ALREADY_ACTIVE`） → Response `200` `{ "deleted": true, "meeting_id": "mtg_xxx" }`

- `GET /api/v1/meetings/{meeting_id}/transcript/export` — Query: `format=srt|vtt|txt|md`（必填）、`channel=all|loopback|mic`（默认 `all`）；Response `200`（`text/plain; charset=utf-8`，`vtt` 为 `text/vtt; charset=utf-8`，`Content-Disposition: attachment`）；按 `utterances.start_ms / end_ms` 生成时间轴，一条 utterance 一个字幕 cue（2026-12-12，[20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)）
  - 错误码：会议不存在 → `404 MEETING_NOT_FOUND`；无转写 → `404 TRANSCRIPT_NOT_FOUND`；非法 `format` / `channel` → `400 VALIDATION_ERROR`

### 3.3 术语表与生效热词
- `GET /api/v1/kbs/{kb_id}/terms` → `{ "kb_id": "...", "items": [TermItem] }`
- `POST /api/v1/kbs/{kb_id}/terms` — Request: `{ "term": "滚动12个月", "definition": "每笔积分自获得起满12个月过期", "source_chunk_id"?: null }` → `201`
- `PATCH /api/v1/terms/{term_id}` — Request: `{ "term"?: "...", "definition"?: "..." }` → `200`
- `DELETE /api/v1/terms/{term_id}` → `200` `{ "deleted": true, "term_id": "..." }`
- `POST /api/v1/kbs/{kb_id}/terms/extract` — 自动从知识库已解析分块抽取术语并入库（跳过已存在同名术语）→ `200` `{ "kb_id": "...", "extracted_count": 5, "skipped_count": 1, "is_mock": true, "items": [...] }`
- `GET /api/v1/terms/active` — Query: `kb_ids=default,kb_2`（省略则取所有启用知识库）→ `200` `{ "items": [TermItem], "hotwords": ["滚动12个月", "..."] }`

### 3.4 本地用量与费用估算
- `GET /api/v1/usage/summary` — Query: `meeting_id?` → `200`:
  ```json
  {
    "meeting": {
      "meeting_id": "mtg_xxx",
      "asr_duration_s": 120.0,
      "llm_input_tokens": 1800,
      "llm_output_tokens": 650,
      "embedding_tokens": 300,
      "estimated_cost_cny": 0.0,
      "has_mock_usage": true
    },
    "total": {
      "meeting_count": 3,
      "asr_duration_s": 360.0,
      "llm_input_tokens": 5200,
      "llm_output_tokens": 1900,
      "embedding_tokens": 2400,
      "estimated_cost_cny": 0.0,
      "has_mock_usage": true
    }
  }
  ```
- `GET /api/v1/usage/by-provider`（Wave 14 `CCR-006`）— Query: `range=30d|month|all`（默认 `30d`）, `tz_offset_minutes=-720..840`（默认 `0`）, `include_mock=false|true`（默认 `false`） → `200`:
  ```json
  {
    "window": {
      "range": "30d",
      "from": "2026-11-06T16:00:00Z",
      "to": "2026-12-06T16:00:00Z",
      "tz_offset_minutes": 480
    },
    "pricing_updated_at": "2026-12-11",
    "items": [
      {
        "kind": "asr",
        "provider": "volcengine",
        "model": "seedasr_twopass",
        "is_mock": false,
        "record_count": 24,
        "audio_s": 51960.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_cny": 14.43,
        "unit_price_ref": {
          "basis": "provider_table",
          "label": "¥1.00 / 小时",
          "unit": "hour",
          "cny_per_unit": 1.0,
          "input_cny_per_1k": null,
          "output_cny_per_1k": null,
          "updated_at": "2026-12-11"
        }
      }
    ],
    "total": {
      "record_count": 250,
      "asr_duration_s": 59760.0,
      "llm_input_tokens": 581200,
      "llm_output_tokens": 195400,
      "embedding_tokens": 124800,
      "estimated_cost_cny": 18.38,
      "has_mock_usage": false
    }
  }
  ```
- `GET /api/v1/usage/daily`（Wave 14 `CCR-006`）— Query: `range=7d|30d|month`（默认 `7d`）, `tz_offset_minutes=-720..840`（默认 `0`）, `include_mock=false|true`（默认 `false`） → `200`:
  ```json
  {
    "window": {
      "range": "7d",
      "from": "2026-11-29T16:00:00Z",
      "to": "2026-12-06T16:00:00Z",
      "tz_offset_minutes": 480
    },
    "days": [
      {
        "date": "2026-11-30",
        "asr_audio_s": 0.0,
        "llm_input_tokens": 0,
        "llm_output_tokens": 0,
        "embedding_tokens": 0,
        "estimated_cost_cny": 0.0,
        "has_mock_usage": false
      }
    ]
  }
  ```

### 3.5 M5 新增标准错误码
| Code | HTTP Status | 含义 |
|---|---|---|
| `SUMMARY_NOT_FOUND` | 404 | 该会议尚未生成纪要 |
| `TERM_NOT_FOUND` | 404 | 术语不存在 |
| `TERM_CONFLICT` | 409 | 同知识库内已存在同名术语 |
| `TRANSCRIPT_NOT_FOUND` | 404 | 该会议没有可导出的转写 |

---

## 4. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 状态 `Draft` → `Approved`；§1.3 热词规则由「仅术语表」更新为 Wave 12 三级聚合并指向 Contract 03 §2.7；新增 §1.6 会议沉淀回知识库（复用 Contract 02 上传接口） | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-11 | §1.4 与 §3.4 的单价表更新日期 `2026-12-06` → `2026-12-11`，并指向 [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md) 的现行条目与官方来源 | [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-12 | §3.1 纪要导出新增 `format` 参数（`md` / `docx` / `html`）；§3.2 新增转写导出接口；§3.5 新增 `TRANSCRIPT_NOT_FOUND` | [20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)（人工 CTO 2026-12-12 批准） |
| 2026-12-23 | §1.6 纪要沉淀改为支持选择目标已启用知识库，默认 `conflict_policy=ask`，同名 `409 DOC_CONFLICT` 时弹窗询问覆盖 / 另存新版本 / 取消，禁止静默覆盖 | [CCR-021](../../planning/ccr/CCR-021-summary-deposit-collision-policy.md) / `M21-FE-005 B` |
