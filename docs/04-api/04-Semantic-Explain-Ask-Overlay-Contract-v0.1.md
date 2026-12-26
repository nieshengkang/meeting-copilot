# 04 — Semantic Segment, RAG Explain, Follow-up Ask & Overlay Contract v0.1（M4 MVP 核心契约）

- **状态**：Approved（随 Wave 4 规划 PR 批准生效；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订，修订点见文末「修订记录」）
- **适用阶段**：Wave 4（M4 MVP：语义分段器、RAG 四块流式人话解释、PRD 出处点击高亮跳转、会中追问、置顶悬浮窗）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md §4.2~4.4](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-PRD-Meeting-Copilot-v1.0.md §5.4~5.5, §5.8, §5.11, §7.1, 附录 A](../01-prd/01-PRD-Meeting-Copilot-v1.0.md)

---

## 1. 核心业务规则（必须严格实现）

### 1.1 语义分段器（Segmenter）
- **输入**：M3 产生的 `transcript.final` 事件流。
- **过滤规则**：
  - `channel == "mic"`（「我」）的发言默认仅落转写，**不进入自动分段解释缓冲**（当 `settings.explain.explain_self == true` 时才纳入）；
  - 规范化后（去标点与空白）少于 `15` 个字符或命中常见寒暄词（如 `好的`、`收到`、`嗯嗯`、`能听到吗`、`看得到屏幕吗`、`下一页`、`没问题`）的碎句，在单独成段时**不自动触发解释**（保留在转写中；但用户显式调用 `explain_now` 手动触发时必须立即成段并解释）。
- **默认开关（2026-12-24，[CCR-023](../../planning/ccr/CCR-023-manual-explain-default-and-mcp-panel.md)）**：`settings.explain.auto_explain` 默认 **`false`**（默认暂停自动解释，仅不影响实时转写采集）。关闭时分段器仅累积未解释转写，不自动切段、不调度停顿定时器、不自动生成 `explain.delta`、不消耗 LLM 用量，会议/回放结束亦不自动冲刷。用户可在设置页「解释与分段」手动开启自动解释。
- **成段触发条件（满足任一即切出 `segment`）**：
  1. **停顿触发**（仅 `auto_explain == true`）：距当前缓冲最后一条 `utterance.end_ms` 停顿 ≥ `settings.explain.pause_seconds`（默认 `2.0s`）；
  2. **字数触发**（仅 `auto_explain == true`）：当前缓冲累计字符数 ≥ `settings.explain.max_chars`（默认 `150` 字）；
  3. **说话人切换触发**（仅 `auto_explain == true`）：新到达 `utterance.speaker_id` 与当前缓冲不同，且当前缓冲累计字符数 ≥ `90` 字（`DEFAULT_SPEAKER_SWITCH_MIN_CHARS=90`；后端可经 `settings.explain.speaker_switch_min_chars` 覆盖，默认设置与设置页未暴露该字段，仅 API 层可调）；围绕同一业务细节的短促多轮问答保留在同一语义段内；
  4. **时长上限触发**（仅 `auto_explain == true`）：当前缓冲 `last_end_ms - first_start_ms` ≥ `settings.explain.max_seconds * 1000`（默认 `45000ms`）；
  5. **手动立即触发**（始终可用）：收到 WS `control(action="explain_now")` 或 `POST /api/v1/meetings/{meeting_id}/explain-now`。未传 `utterance_id` / `text` 时，取**自上次解释以来的全部新增转写**（多人自动按剧本格式拼接）强制成段解释；若期间无新转写，REST 返回 `400 NO_UTTERANCE_TO_EXPLAIN`（`"暂无新内容可解释"`），WS 推送 `error` 事件（`code="NO_UTTERANCE_TO_EXPLAIN"`，`"暂无新内容可解释"`），不重复生成。
- **模拟回放自动冲刷**：仅在 `auto_explain == true` 时，在 `POST /api/v1/meetings/replay` 回放结束时自动 flush 缓冲成段并触发解释；默认 `auto_explain == false` 时回放结束不自动解释，等待用户手动触发 `explain_now`。

### 1.2 人话解释（RAG Explainer）与反幻觉铁律
- **上下文组装**：
  - 当前段文本、说话人名称、会议主题（`meeting.title`）；
  - 会议滚动上下文最多 11 段、含标签和换行 ≤600 字符。先保证最近 3 段中的最新发言，再补更早 8 段摘要。超长单句标前文截断。只取存储的原段内容，重生不读未来。当前目标段原文独立于预算。
  - 知识库混合检索 Top-`5`：调用 M2 检索能力（每次执行解释、`regenerate` 或追问时实时读取当前会议最新持久化的 `kb_ids`——支持经 `PUT /api/v1/meetings/{meeting_id}/kb-scope` 在会中更新；若 `kb_ids` 为空数组则检索所有 `enabled == true` 的知识库，带上 `meeting.title` 扩写；已完成与正在流式输出的段落不追溯改写）。
- **固定四块结构与详略档位（`settings.explain.verbosity`）**：
  - `standard` / `detailed` 输出全部 4 块：
    - `talk`（对应标题 `### 🗣 他在说什么`）
    - `logic`（对应标题 `### 🧩 业务逻辑`）
    - `relation`（对应标题 `### 📚 和以往需求的关系`）
    - `questions`（对应标题 `### ❓ 你可以问`）
  - `concise`（简洁档位）仅输出 `talk` 与 `questions` 两块（`logic` 与 `relation` 置空字符串 `""`）。
- **反幻觉与出处铁律（SSOT §4.3）**：
  - 当关联知识库无任何已启用文档，或混合检索命中 `0` 条有效片段时，`relation` 区块**必须**输出包含 `知识库中未找到相关内容` 的明确说明（知识库为空时附引导 `知识库中未找到相关内容（导入 PRD 可获得历史对比）`），且 `citations` 数组必须为空 `[]`，**严禁编造历史 PRD 章节**；
  - **知识库检索故障与正常无结果严格区分（`M21-INT-002`）**：仅在知识库确为空或检索成功返回 `0` 条有效命中时输出上述无命中文案。检索抛出异常（`KB_REINDEX_REQUIRED`、超时、网络不可达、存储异常等）时严禁伪装成无命中、严禁调用 LLM 生成历史结论或复用上一段引用；解释与追问均标记为失败（若为重生成失败且已有历史解释，则保留原解释并仅附告警），通过通用 `error` 事件附可选字段 `source: "kb_search"` 与 `kb_fault_kind`（`reindex_required | kb_not_found | timeout | unreachable | storage_error`）通知客户端，不泄漏密钥、内部地址或原文，亦不误报 ASR 失败； 显式范围的缺库先报错。有效分块应有向量索引却缺表时提示重建，不以零命中掩盖故障。
  - **有效命中定义（2026-12-12，[CCR-016](../../planning/ccr/CCR-016-effective-hit-definition.md)）**：解释 / 追问链路的检索结果需至少满足其一才算「有效命中」——① 向量得分 `vector_score ≥ 0.60`（[CCR-020](../../planning/ccr/CCR-020-vector-threshold-calibration.md)，2026-12-23 批准，基于 `text-embedding-v4` 真实评测由 `0.28` 校准）；② 词法命中：查询实词（去停用词后长度 ≥ 2 的中文词或字母数字串）在片段中命中数 `≥ max(2, ceil(0.25 × 查询实词数))`（[CCR-017](../../planning/ccr/CCR-017-lexical-hit-ratio.md)，2026-12-13 批准）且 `bm25_score ≥ 0.35 × 候选最高 bm25 得分`。无有效命中即按「命中 0 条」处理。阈值以代码常量集中管理（`backend/app/domain/kb/relevance.py`），不开放设置项；知识库检索测试页不受此过滤影响；
  - **Wave 23 · [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md)** 取代 CCR-022 的缺号补第一条规则。按实际送模的标题及截取正文窗口逐事实核对编号、主体、动作、条件、边界、否定、单位、日期、版本与表格行列。每个断言须有直接依据，缺号、越界、无明证或冲突的断言整体替换为“引用校验未通过，待核对”。冲突版本需分别引证并提示人工确认。不得用窗口外全文或界面摘要补证。
  - 当检索命中片段时，返回结构化 `citations: CitationItem[]`（含 `citation_index, chunk_id, doc_id, kb_id, doc_name, version, heading_path, snippet, score`），前端展示为可点击的 `📎 {doc_name} › {heading_path}`，点击后直接打开右侧 `DocumentPreviewDrawer` 并高亮 `chunk_id`。
- **并发限制、背压合并与超时降级（SSOT §4.4 & PRD §5.5）**：
  - 同一会议最多同时进行 **`2` 路**流式解释；
  - 同会只有尚未开始的新段参与背压合并，超过 3 段时合并并标记 `is_merged`。重生成任务共享两路上限但独立排队，同段单飞，不删除原段、不混入后续发言、不重复创建段。重生失败保留原解释和反馈。
  - 单次解释流式生成超时（默认 `15000ms` 无 token，支持测试注入缩短）：若已配置 `settings.llm.fallback_profile_id` 且备用档案可用，自动切换备用模型重试一次（标记 `used_fallback: true`）；否则将该段状态置为 `failed`，并通过通用 `error` 事件推送（`payload` 含 `code`、`message`、`segment_id`、`meeting_id`；不存在独立的 `explain.error` 事件类型）。**超时口径为空闲超时：连续 `15000ms` 无 token 即判定超时；另设总时长兜底（默认 `60000ms`，支持测试注入），持续出 token 的生成不会在 15 秒空闲窗口被掐断；超过 60 秒总时长兜底仍会被掐断并走备用模型**（2026-12-12，[CCR-009](../../planning/ccr/CCR-009-true-streaming-explain.md)）。
  - **Wave 23-R1** 解释及重生成仅在超时、空答、输出未完整结束（缺段或已输出后流不完整）时允许向已配置的另一档案再发送一次相同输入。鉴权、串区、格式校验、未知及内部错误禁止切换。查历史无备用，按有效内容计算空闲时限，心跳与空白不续期。跨会议必须先解除旧来源，合并段替代其覆盖的待处理新段。
  - 引用必须保留相邻限制、章节状态和表格联合条件。同项异版冲突不得因单位写法或语序差异而单取一侧。其他区块禁止挪用历史引用。浮窗沿用现有 IPC，必传 `meeting_id`、`segment_id` 或 `ask_id` 二选一、`kb_id`、`version`、`doc_id`、`chunk_id`。无正文。主窗不得用当前候选猜测旧载荷版本。

### 1.3 会中追问（Follow-up Q&A）
- 输入：`question`（必填）、可选 `selected_text`、可选 `segment_id`；
- 检索与上下文：以 `question + selected_text` 检索关联知识库 Top-`5` 片段 + 所在段原文 + 会议滚动摘要；
- 通过 WS 流式推送 `ask.delta` → `ask.done`（带 `citations[]` 与 `is_mock`），并持久化至 SQLite `meeting_qas` 表。
- 原卡提问只附原卡 segment_id，划词才附 selected_text 和可确认来源，独立输入不绑定段，切换来源清旧值。追问没有自动备用，不能确认请求未送达时不自动重复发送。保留正式模型前检。
- 查历史空库、零有效命中在本地返回 §1.2 对应固定文案，单次安全增量后完成，终稿和 GET 的 `provider="local_rule"`、`model=""`、空引用，模拟/回放或模拟检索不得隐藏。检索失败按 §1.2 报错。确有候选但无依据用待核对提示。计量见契约 05 §1.4。

### 1.4 架构解耦铁律（防 `NO_CROSS_DOMAIN_IMPORT` 违规）
- 新增领域包 `backend/app/domain/explain/`（含 `segmenter.py`、`explainer.py`、`asker.py`、`service.py`）；
- **严禁**在 `backend/app/domain/explain/**` 中 `import app.domain.kb` 或 `import app.domain.realtime` 或 `import app.domain.session_state`！
- 跨领域协作统一在 `backend/app/main.py`（或 `api/` 层）通过**回调函数 / Protocol 依赖注入**连接（例如：向 `ExplainService` 注入 `kb_search_fn` 与 `ws_broadcast_fn`，在 `RealtimeService` 定稿 `utterance` 时通过回调通知 `ExplainService`）。

---

## 2. SQLite 持久化模型（Schema v6，`backend/app/storage/` 唯一管理）

- `segments`：`id`, `meeting_id`, `seq_num`, `speaker_id`, `speaker_name`, `speaker_color`, `start_ms`, `end_ms`, `raw_text`, `utterance_ids_json`, `is_merged` (bool), `status` (`pending|streaming|done|failed`), `created_at`
- `explanations`：`segment_id` (PK), `meeting_id`, `verbosity` (`concise|standard|detailed`), `talk_md`, `logic_md`, `relation_md`, `questions_md`, `content_md`, `citations_json`, `model`, `provider`, `is_mock` (bool), `used_fallback` (bool), `latency_ms`, `feedback` (`-1|0|1`), `error_message`, `updated_at`
- `meeting_qas`：`id`, `meeting_id`, `segment_id`, `selected_text`, `question`, `answer_md`, `citations_json`, `model`, `provider`, `is_mock` (bool), `status` (`streaming|done|failed`), `error_message`, `created_at`

Wave 10 起，`utterances.speaker_confidence` 与 `speakers` 声纹字段参与语义分段/解释输入；`segments` 表结构本身不变。

### 2.1 多说话人剧本化 `raw_text`（Wave 10）
- 当同一 `SegmentDraft` 聚合 `>= 2` 个不同 `speaker_id` 时，`raw_text` 按连续同说话人归并为多行剧本：
```text
[产品-周云]：那你就说这个还是要加到特殊证券类别里。
[他人 2]：这个就是说加到哪里？加到我们的表里是吧？
[产品-周云]：对，加呀，更新立案调查的时候这个就要更新了。
```
- 单一说话人段落保持原有纯文本拼接格式不变（100% 兼容既有单人场景与单测）。
- `explainer.py` / `asker.py` / `summary.py` 提示词必须先辨析「谁提出疑问/诉求、谁给出确认/解答、哪些仍未决」，再输出结构化区块；`relation` 区块的反幻觉铁律保持不变。

---

## 3. REST 接口清单（全部需 `X-MC-Token` 鉴权）

### 3.1 获取会议的语义段与人话解释列表
- `GET /api/v1/meetings/{meeting_id}/segments`
- Response `200`:
```json
{
  "meeting_id": "mtg_xxx",
  "items": [
    {
      "segment_id": "seg_xxx",
      "meeting_id": "mtg_xxx",
      "seq_num": 1,
      "speaker_id": "spk_other",
      "speaker_name": "他人",
      "speaker_color": "#2563eb",
      "start_ms": 0,
      "end_ms": 2500,
      "raw_text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
      "utterance_ids": ["utt_1"],
      "is_merged": false,
      "status": "done",
      "explanation": {
        "segment_id": "seg_xxx",
        "verbosity": "standard",
        "sections": {
          "talk": "积分有效期从每年底统一清零，改成每笔积分从获得之日起满12个月过期。",
          "logic": "- 每笔积分需独立记录获取时间与过期时间\n- 抵扣时优先消耗最早过期的积分",
          "relation": "对比历史 PRD 为规则修改：原规定为自然年清零 [#1]。",
          "questions": "1. 存量老积分如何迁移？\n2. 退款退回的积分过期时间怎么算？"
        },
        "content_md": "### 🗣 他在说什么\n...",
        "citations": [
          {
            "citation_index": 1,
            "chunk_id": "chk_xxx",
            "doc_id": "doc_xxx",
            "kb_id": "default",
            "doc_name": "01-PRD-Meeting-Copilot-v1.0.md",
            "version": "V1.0",
            "heading_path": "积分体系 V2 › 3. 规则 › 3.2 过期策略",
            "snippet": "V2 规定积分按自然年清零...",
            "score": 0.0325
          }
        ],
        "model": "mock-gpt",
        "provider": "mock",
        "is_mock": true,
        "used_fallback": false,
        "latency_ms": 45,
        "feedback": 0,
        "error_message": null
      }
    }
  ]
}
```

### 3.2 手动立即触发分段与解释
- `POST /api/v1/meetings/{meeting_id}/explain-now`
- Request: `{ "utterance_id"?: "optional_specific_utterance_id", "text"?: "optional_override_text" }`
- Response `202`: `{ "segment_id": "seg_xxx", "meeting_id": "mtg_xxx", "is_merged": false, "status": "pending" }`

### 3.3 重新生成某段解释
- `POST /api/v1/segments/{segment_id}/regenerate`
- 同一段已在执行或排队时重复请求不另起任务。沿用原段身份，等候中的重生成不参与新段背压。 重生成复用同一 `segment_id` 的 `segment.created` 通知两窗重置本轮增量与尝试序号，按段更新。原解释和反馈保留至成功替换，失败或取消时恢复。
- Request: `{ "verbosity"?: "concise | standard | detailed" }`
- Response `202`: `{ "segment_id": "seg_xxx", "status": "streaming" }`

### 3.4 解释卡片点赞 / 点踩反馈
- `PATCH /api/v1/segments/{segment_id}/feedback`
- Request: `{ "feedback": 1 | -1 | 0 }`
- Response `200`: `{ "segment_id": "seg_xxx", "feedback": 1 }`

### 3.5 发起会中追问与查询追问列表
- `POST /api/v1/meetings/{meeting_id}/ask`
  - Request:
  ```json
  {
    "question": "和老逻辑有啥区别？对开发意味着什么？",
    "selected_text": "滚动12个月",
    "segment_id": "seg_xxx"
  }
  ```
  - Response `202`:
  ```json
  {
    "ask_id": "ask_xxx",
    "meeting_id": "mtg_xxx",
    "segment_id": "seg_xxx",
    "selected_text": "滚动12个月",
    "question": "和老逻辑有啥区别？对开发意味着什么？",
    "status": "streaming",
    "is_mock": true
  }
  ```
- `GET /api/v1/meetings/{meeting_id}/qas`
  - Response `200`: `{ "meeting_id": "mtg_xxx", "items": [ { "ask_id", "meeting_id", "segment_id", "selected_text", "question", "answer_md", "citations": [...], "model", "provider", "is_mock", "status", "error_message", "created_at" } ] }`

### 3.6 M4 新增标准错误码
| Code | HTTP Status | 含义 |
|---|---|---|
| `SEGMENT_NOT_FOUND` | 404 | 语义段不存在 |
| `ASK_NOT_FOUND` | 404 | 追问记录不存在 |
| `NO_UTTERANCE_TO_EXPLAIN` | 400 | 当前会议尚无可用于解释的发言 |
| `EXPLAIN_TIMEOUT` | 504 | LLM 解释生成超时（且无可用备用模型或备用模型亦超时） |

---

## 4. WebSocket 事件协议扩展（`/ws/events`）

### 4.1 `segment.created`（BE → FE）
```json
{
  "type": "segment.created",
  "ts_ms": 1763620003000,
  "seq": 10,
  "payload": {
    "segment_id": "seg_xxx",
    "meeting_id": "mtg_xxx",
    "seq_num": 1,
    "speaker_id": "spk_other",
    "speaker_name": "他人",
    "speaker_color": "#2563eb",
    "start_ms": 0,
    "end_ms": 2500,
    "raw_text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
    "utterance_ids": ["utt_1"],
    "is_merged": false,
    "status": "streaming"
  }
}
```

### 4.2 `explain.delta`（BE → FE，按区块流式输出）
```json
{
  "type": "explain.delta",
  "ts_ms": 1763620003100,
  "seq": 11,
  "payload": {
    "segment_id": "seg_xxx",
    "meeting_id": "mtg_xxx",
    "section": "talk | logic | relation | questions",
    "attempt": 1,
    "delta": "积分有效期从每年底统一清零...",
    "is_mock": true
  }
}
```

> **增量语义（2026-12-12，[CCR-009](../../planning/ccr/CCR-009-true-streaming-explain.md)）**：`explain.delta` 为**临时增量（provisional）**——同一区块可有多条增量，前端按区块追加渲染；`explain.done.sections` 为**权威终稿**，前端以 `done` 覆盖。历史关系与查历史回答按完整事实核验后逐条输出，支持跨包编号及尾随引用。单元超 1,200 字符只发一次待核对提示，丢弃该单元余文。其他区块维持真流式。等待闭合期间上游内容仍计入空闲时钟。**无命中（`citations` 为空）时不推送 `relation` 的模型原文增量**：后端在模型进入 `relation` 区块时直接推送一次权威无命中文案，模型原文不进入增量；终稿 `relation` 亦无条件等于该权威文案，模型在文案后追加的内容一律丢弃（独立 Reviewer 审查 H2 及复审）。**尝试序号 `attempt`（2026-12-12，[CCR-015](../../planning/ccr/CCR-015-explain-attempt-and-reset.md)）**：`explain.delta` / `explain.done` 与带 `segment_id` 的 `error` 事件 payload 含可选整数 `attempt`（主模型 `1`、备用模型重试 `2`、`regenerate` 重新从 `1` 开始，同一段内单调递增）；前端收到 `attempt` 大于已记录值时先清空该段增量再渲染，缺省视为 `1`。

**Wave 23** 受保护的 relation、ask 增量与各自 done 加可选 `citation_policy="checked_v1"`（§4.2～4.4 共用）。客户端无法识别标识时隐藏受保护增量，旧终稿及历史回读不标新核验。以会议、请求、连接代次隔离，终稿整体替换正文和引用，不按长度混用。迟到 202、增量或重连旧快照不覆盖终态。先于 202 的同会错误也须处理，首次失败清残片。

### 4.3 `explain.done`（BE → FE，单段解释完成并已持久化）
```json
{
  "type": "explain.done",
  "ts_ms": 1763620003500,
  "seq": 15,
  "payload": {
    "segment_id": "seg_xxx",
    "meeting_id": "mtg_xxx",
    "attempt": 1,
    "verbosity": "standard",
    "sections": {
      "talk": "...",
      "logic": "...",
      "relation": "...",
      "questions": "..."
    },
    "content_md": "...",
    "citations": [
      {
        "citation_index": 1,
        "chunk_id": "chk_xxx",
        "doc_id": "doc_xxx",
        "kb_id": "default",
        "doc_name": "01-PRD-Meeting-Copilot-v1.0.md",
        "version": "V1.0",
        "heading_path": "...",
        "snippet": "...",
        "score": 0.0325
      }
    ],
    "model": "mock-gpt",
    "provider": "mock",
    "is_mock": true,
    "used_fallback": false,
    "latency_ms": 45
  }
}
```

### 4.4 `ask.delta` & `ask.done`（BE → FE，追问流式回答）
- `ask.delta` payload：`{ "ask_id": "ask_xxx", "meeting_id": "mtg_xxx", "delta": "...", "is_mock": true }`
- `ask.done` payload：`{ "ask_id": "ask_xxx", "meeting_id": "mtg_xxx", "question": "...", "selected_text": "...", "segment_id": "seg_xxx", "answer_md": "...", "citations": [...], "model": "mock-gpt", "provider": "mock", "is_mock": true }`

---

## 5. Electron 置顶悬浮窗契约（`window.copilotBridge` 扩展）

在 `frontend/electron/preload.ts` 与 `frontend/src/types/bridge.ts` 中向后兼容扩展悬浮窗控制接口（Renderer 仍严禁直接导入 `electron`）：
- `FloatingWindowState`：`{ open: boolean; opacity: number; alwaysOnTop: boolean; contentProtection?: boolean; collapsed?: boolean }`
- `FloatingWindowOptionsPatch`：`{ open?: boolean; opacity?: number; alwaysOnTop?: boolean; contentProtection?: boolean; collapsed?: boolean; focusMain?: boolean }`
- `toggleFloatingWindow(): Promise<FloatingWindowState>`（默认全局快捷键 `Alt+Shift+M`，保留 `Ctrl+Shift+M` 兼容别名；可在「系统设置 → 外观与快捷键」自定义）
- `setFloatingWindowOptions(opts: FloatingWindowOptionsPatch): Promise<FloatingWindowState>`（透明度范围 `0.5 ~ 1.0`，默认 `0.92`；`contentProtection` 默认 `true`（防共享隐身）；`collapsed` 切换折叠胶囊；`focusMain !== false` 时聚焦主窗口）
- `getFloatingWindowState(): Promise<FloatingWindowState>`
- 窗口尺寸：展开默认 `400×540`，最小 `340×320`；折叠态收敛为 `260×44` 胶囊条（不可缩放，展开后恢复原尺寸）。
- 悬浮窗加载同一前端入口并带路由查询参数 `?window=floating`，与主窗口共享同一个本地后端 REST + WebSocket 实时事件流。

---

## 6. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 状态 `Draft` → `Approved`；§1.1 说话人切换阈值「可配置」限定为 API 层；§1.2 解释失败事件由 `explain.error` 更正为通用 `error`；§5 悬浮窗契约按 Wave 8 实现更新（`Alt+Shift+M` 默认快捷键、`contentProtection` / `collapsed` / `focusMain`、尺寸与透明度默认值） | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-12 | §1.2 超时口径明确为「连续 `15000ms` 无 token」空闲超时 + `60000ms` 总时长兜底；§4.2 明确 `explain.delta` 为临时增量、`explain.done.sections` 为权威终稿 | [CCR-009](../../planning/ccr/CCR-009-true-streaming-explain.md)（2026-12-12 批准） |
| 2026-12-12 | §1.2 措辞与实现对齐（60 秒总兜底仍会掐断并走备用模型）；§4.2 补充「无命中时不推送 `relation` 模型原文增量，终稿无条件等于权威文案」 | PR #99 独立 Reviewer 审查（High H1 / H2 / Medium 2） |
| 2026-12-12 | §1.2 新增「有效命中」定义；§4.2 / §4.3 新增可选 `attempt` 字段与复位语义 | [CCR-015](../../planning/ccr/CCR-015-explain-attempt-and-reset.md) / [CCR-016](../../planning/ccr/CCR-016-effective-hit-definition.md)（人工 CTO 2026-12-12 批准） |
| 2026-12-13 | §1.2 词法命中门槛改为随查询实词数伸缩 max(2, ceil(0.25 × 实词数)) | [CCR-017](../../planning/ccr/CCR-017-lexical-hit-ratio.md)（人工 CTO 2026-12-13 批准） |
| 2026-12-23 | §1.2 向量相似度门槛 `θ_v` 由 `0.28` 校准至 `0.60`（基于真实 `text-embedding-v4` 58 问评测；换用其他模型需重跑标定） | [CCR-020](../../planning/ccr/CCR-020-vector-threshold-calibration.md)（人工 CTO 2026-12-23 批准） |
| 2026-12-23 | §1.2 明确引用编号绑定规则（已有合法 `[#2]` 不再强制追加 `[#1]`）及知识库检索故障与正常无结果严格区分（`error` 可选 `source` / `kb_fault_kind` 字段） | [CCR-022](../../planning/ccr/CCR-022-citation-binding-without-forced-ref1.md) / `M21-BE-007` / `M21-INT-002` |
| 2026-12-24 | §1.1 新增 `settings.explain.auto_explain`（默认 `false`），默认暂停自动解释；手动 `explain_now` 改为解释自上次解释以来的全部新增转写，无新转写返回 `NO_UTTERANCE_TO_EXPLAIN`（`"暂无新内容可解释"`） | [CCR-023](../../planning/ccr/CCR-023-manual-explain-default-and-mcp-panel.md)（用户 2026-12-24 确认） |
| 2026-12-26 | 证据、短路、流式、来源、队列隔离及错误脱敏 | [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) 第一批 |
