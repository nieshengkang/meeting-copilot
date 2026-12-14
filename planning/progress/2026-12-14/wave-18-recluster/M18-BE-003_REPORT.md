> **未 commit / push**（工作区 `F:\chongwu\wt-wave-18`，分支 `feat/wave-18-observability-recluster-update`，基线 `develop@9e96ea9`；仅本地改动）

# M18-BE-003 重聚类建议 / 应用接口与声纹清理覆盖（CCR-018）

- 日期：2026-12-14
- Worker：`w18-be002`（Backend）
- 依赖：`M18-BE-002`（先完成，Schema v7 / 落库 / 聚类已就绪）
- 能力选择：已检查会话技能目录与 MCP/CLI 工具，本任务为 Python 后端编码，**无匹配技能，按 DIY 执行**

## 1. 改动清单

| 文件 | 类型 | 内容 |
|---|---|---|
| `backend/app/domain/realtime/service.py` | M | `suggest_recluster()`（`asyncio.to_thread` 中只读计算）、`apply_recluster()`（校验 → 单事务应用 → 广播）、`_ensure_meeting_reclusterable()`（404 / 409）、`_validate_recluster_assignments()`（422）、`_resolve_recluster_match_threshold()`；`clear_speaker_voiceprint` / `clear_all_speaker_voiceprints` 返回 `VoiceprintClearOutcome`（含逐句声纹清理条数）；`apply_recluster` docstring 写明空说话人移除的 fail-safe 规则 |
| `backend/app/storage/meeting_repo.py` | M | `apply_speaker_assignments()`：解析 / 新建说话人 → 更新 `utterances`（`speaker_confidence=1.0`）并同步 `utterance_voiceprints.speaker_id` → 派生段跟随首句说话人 → 按成员向量均值重算质心与 `sample_duration_ms` → 移除因此变空的未改名临时说话人（`_is_auto_generated_speaker_name()` 判定）；`clear_speaker_voiceprint` / `clear_all_voiceprints` 改为同事务清理新表并返回 `(speakers, utterance_vectors)` |
| `backend/app/api/routes_realtime.py` | M | `POST /api/v1/meetings/{meeting_id}/speakers/recluster`、`POST .../recluster/apply`；两个声纹清理接口响应补 `utterance_voiceprint_count` |
| `backend/app/api/schemas.py` | M | `ReclusterSuggestionResponse` / `ReclusterSuggestResponse` / `ReclusterAssignment` / `ReclusterApplyRequest` / `ReclusterApplyResponse`；`VoiceprintClearResponse` 增加 `utterance_voiceprint_count` |
| `backend/tests/test_recluster.py` | A | 接口契约测试（建议只读幂等、应用一致性、空说话人移除 fail-safe、409 / 404 / 422 / 401、清理覆盖、级联） |
| `e2e/test_wave18_recluster.py` | A | 跨进程冒烟：真实后端子进程 + 真实 WS 会话 |
| `docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md` | M | §4.2 清理响应、§4.2.1 新接口（含空说话人移除 fail-safe 规则）、§5.6 重聚类应用广播事件表与 `removed` 字段、修订记录 |

未修改 `backend/app/storage/database.py`（BE-003 Forbidden；Schema 变更在 BE-002 完成）。未触碰其他 Forbidden 模块。

## 2. 接口形状（已同步 `w18-fe`，前端按此实现 mock 契约）

- `POST /api/v1/meetings/{meeting_id}/speakers/recluster`
  - Response `200`：`{ meeting_id, cluster_count, utterance_count, match_threshold, suggestions: [{ utterance_id, current_speaker_id, current_speaker_name, suggested_speaker_id, suggested_speaker_name, is_new_speaker, confidence, text_snippet }] }`
  - 新说话人：`suggested_speaker_id = "new_<n>"`（占位 key，非 null），`suggested_speaker_name = "新说话人 n"`；`confidence ∈ [0,1]`；`text_snippet ≤ 60` 字符；`suggestions` 含全部有向量句，diff 用 `current_speaker_id !== suggested_speaker_id`
- `POST /api/v1/meetings/{meeting_id}/speakers/recluster/apply`
  - Request：`{ assignments: [{ utterance_id, speaker_id }] }`，`speaker_id` 为既有说话人 id 或 `new_<n>`（相同 key → 同一个新建说话人，后端创建，命名「他人 N」）
  - Response `200`：`{ meeting_id, applied, updated_count, created_speakers: [Speaker], removed_speaker_ids: [..], speakers: [Speaker] }`
  - 错误信封统一 `{ error: { code, message, details } }`：`409 MEETING_ALREADY_ACTIVE` / `404 MEETING_NOT_FOUND` / `422 VALIDATION_ERROR` / `401 UNAUTHORIZED`
- 会议进行中（`active` / 正在监听）建议与应用均 `409`；`paused` / `ended` 可用
- WS 广播：每条被改归属的句 `utterance.speaker_updated`；新建 / 质心重算的说话人 `speaker.updated`；被移除的说话人 `speaker.updated` 且 `removed: true`
- 声纹清理响应新增附加字段 `utterance_voiceprint_count`（`cleared_count` 语义不变）

## 3. Acceptance Criteria 逐条结论

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 建议接口只读、幂等；返回结构符合 CCR-018 | **满足** | `test_suggest_is_read_only_and_idempotent`（两次 JSON 一致；调用前后 DB 快照不变；结构字段齐全）；E2E 第 6 步 |
| AC-2 应用后 `utterances`、派生段与说话人列表一致（无悬空 `speaker_id`）；质心按成员向量重算；广播 `speaker.updated` | **满足** | `test_apply_updates_utterances_segments_and_centroids`（归属 / 置信度 / 段说话人 / 质心 = 成员向量归一化均值 / `sample_duration_ms` / 无悬空引用 / `utterance.speaker_updated` × N + `speaker.updated`）；`test_apply_removes_empty_speakers_but_keeps_persistent_referenced_and_renamed`；E2E 第 8~10 步 |
| AC-3 会议进行中应用 `409`；不存在 `404`；非法 `assignments` `422`；无 Token `401` | **满足** | `test_recluster_error_contracts`（11 种非法 payload 全部 422 且不产生变更；`active` 会议建议与应用均 409；`paused` / `ended` 200；未知会议 404；无 Token 401）；E2E 第 2~5、7 步（409 针对真实 WS 监听会话） |
| AC-4 声纹清理接口覆盖新表（单说话人 / 全部）；清理后建议为空或仅剩无向量句 | **满足** | `test_voiceprint_clear_endpoints_cover_utterance_voiceprints`（单说话人清理 3 条、剩余 3 条仍可建议；全部清理后 `suggestions == []`、`utterance_count == 0`）；E2E 第 12 步 |

## 4. 真实命令与结果（裁决落实后重跑，证据归档于本目录）

```powershell
# 1) 相关单元测试
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" -m pytest backend/tests/test_recluster.py backend/tests/test_wave10_diarization.py -q
# → 44 passed, 1 warning in 10.74s   (01-backend-tests-recluster.log)

# 2) E2E
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" -m pytest e2e/test_wave18_recluster.py -q -rs
# → 1 passed in 5.05s   (02-e2e.log)

# 3) 架构门禁
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" tools/check-architecture.py
# → Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.  exit=0   (03-architecture.log)

# 4) 全量后端回归
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" -m pytest backend/tests -q
# → 389 passed, 1 warning in 91.80s   (04-backend-tests-full.log)
```

## 5. Mock / Real 边界

- **真实声纹模型：`NOT_EXECUTED`**。接口测试与 E2E 的逐句向量均为直接写入 SQLite 的合成 192 维向量；真实 sherpa-onnx CAM++ 下的建议质量、阈值校准未验证。
- E2E 为真实后端子进程（127.0.0.1 随机端口、独立 `MC_DATA_DIR`）、真实 HTTP 鉴权、真实 WebSocket 控制会话（Mock ASR，`MC_RUNTIME_PROFILE=development`）、真实 SQLite 事务与级联；未使用 Mock 服务替身。
- 未执行：真实 Windows 声卡、真实云端 ASR、前端联调（`w18-fe` 并行开发中）。

## 6. 实现决策

1. **应用校验顺序**：404（会议不存在）→ 409（进行中）→ 422（assignments）。`utterance_id` 不属于该会议、重复、未知 `speaker_id`（且非 `new_<n>`）、空列表、请求体缺字段均为 `422 VALIDATION_ERROR`。
2. **新建说话人**：`role=other`、`meeting_id=本会议`、`is_persistent=0`、命名「他人 N」（沿用 `next_other_speaker_index`）、调色板取色；应用事务内创建，随后按成员向量写质心。
3. **派生段**：段的说话人跟随该段 `utterance_ids_json` **首句**的新说话人（与 `SemanticSegmenter` 的 `first.speaker_id` 规则一致），同步 `speaker_name` / `speaker_color`；**不改写 `raw_text`**（合并段内的 `[名字]：` 文本保持原样）。
4. **质心重算**：对本次受影响的说话人（失去或获得句子的、以及新建的）按其**全部已存储成员句向量**的 L2 归一化均值重算，`sample_duration_ms` = 成员 `duration_ms` 之和；无任何已存储成员向量时保持原质心不变。
5. **移除空说话人（fail-safe，主控裁决 2026-12-14）**：仅移除同时满足以下全部条件的说话人——`role=other`、`meeting_id=本会议`、`is_persistent=0`、非 `spk_self` / `spk_other`、在本次应用中失去最后一句转写、无任何 `utterances` / `segments` 引用、**且名称仍为代码默认命名**（`我` / `他人` / `他人 N`，即 `^他人 \d+$` 或默认名）。**被用户改过名的说话人即使变空也保留**；持久声纹说话人与仍被段引用的说话人同样保留。判定函数 `_is_auto_generated_speaker_name()` 在 `meeting_repo.py`，规则同时写入 `recluster.py` 模块 docstring、`service.apply_recluster` docstring 与 Contract 03 §4.2.1。
6. **无变更的 assignment**（目标即当前说话人）不改 `speaker_confidence`、不计入 `updated_count`、不广播。
7. **声纹清理**：单说话人清理删除 `speaker_id` 等于该说话人或其转写句归属该说话人的全部逐句向量（跨会议）；全部清理清空整表。

## 7. 遗留与风险

- 误应用风险：接口不做自动应用，由用户显式触发；已应用可用「单句改归属」逐条修正（`PATCH /meetings/{id}/utterances/{uid}/speaker`）。
- 命名判定为启发式（按代码默认命名规则）：若用户恰好把说话人改名为「他人 3」这类默认形式，该说话人会被视为未改名、变空时仍可能被移除；`说话人 N` 等非代码默认命名一律视为已改名并保留。
- 持久声纹说话人的质心重算只基于 v7 之后存储的成员向量，v7 之前会议贡献的 EMA 历史会被替换（仅当其有已存储成员向量时）；无已存储向量时保持原值。
- 合并段（`is_merged=1`）的 `raw_text` 内嵌说话人名不会随应用更新（不改写转写文本），段主说话人字段会更新。
- 契约增量（已在 Contract 03 披露）：`speaker.updated` 附加 `removed: true`；声纹清理响应附加 `utterance_voiceprint_count`；应用接口额外广播 `utterance.speaker_updated`。
- 内部签名变更（无外部调用方）：`MeetingRepository.clear_speaker_voiceprint` / `clear_all_voiceprints` 返回元组；`RealtimeService.clear_*` 返回 `VoiceprintClearOutcome`。
- 真实模型阈值校准未做（见 BE-002 报告）。
- **BLOCKER：无。**

## 8. 裁决落实（主控 2026-12-14）

| # | 裁决 | 状态 | 落实位置 |
|---|---|---|---|
| 1 | 409 口径维持 | 已落实，无改动 | `service._ensure_meeting_reclusterable`；Contract 03 §4.2.1 |
| 2 | 建议字段维持（`new_<n>` 占位 key + 名称、全部有向量句） | 已落实，无改动 | Contract 03 §4.2.1 |
| 3 | 契约增量接受；确认 Contract 03 事件表已列 | 已落实 | Contract 03 §5.6 新增「重聚类应用广播事件表」（4 行：改归属句 → `utterance.speaker_updated`；新建 / 质心重算 / 被移除说话人 → `speaker.updated`，被移除时 `removed: true`），并注明 `removed` 为可选 boolean |
| 4 | 空说话人移除改为 fail-safe | **已调整** | `meeting_repo._is_auto_generated_speaker_name()` + `apply_speaker_assignments` 第 5 步；docstring（`recluster.py` / `service.apply_recluster` / `apply_speaker_assignments`）与 Contract 03 §4.2.1；新增单测与 E2E 覆盖 |
| 5 | 短句向量维持落库 | 已落实，无改动 | BE-002 报告 §7 遗留说明 |

裁决 4 的测试覆盖（改名的空说话人保留；未改名的空说话人移除；持久声纹与仍被段引用的说话人继续受保护）：
- `test_apply_removes_empty_speakers_but_keeps_persistent_referenced_and_renamed`
- `test_default_speaker_name_predicate`
- `test_apply_empty_speaker_removal_follows_default_naming`（8 组参数）
- E2E：新增 `spk_e2e_named`（「开发-李工」），应用后变空但保留；`removed_speaker_ids == ["spk_e2e_temp"]`（未改名）

裁决落实后重跑结果（真实命令见 §4）：相关单测 **44 passed**、E2E **1 passed**、架构门禁 **PASSED / 0 violations**、全量后端回归 **389 passed**。仍未 commit / push。
