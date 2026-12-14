> **未 commit / push**（工作区 `F:\chongwu\wt-wave-18`，分支 `feat/wave-18-observability-recluster-update`，基线 `develop@9e96ea9`；仅本地改动）

# M18-BE-002 逐句声纹存储与会议结束全局重聚类建议（CCR-018 / Schema v7）

- 日期：2026-12-14
- Worker：`w18-be002`（Backend）
- 依赖：CCR-018 已批准（2026-12-14）
- 能力选择：已检查会话技能目录与 MCP/CLI 工具，本任务为 Python 后端编码，**无匹配技能，按 DIY 执行**

## 1. 改动清单

| 文件 | 类型 | 内容 |
|---|---|---|
| `backend/app/storage/database.py` | M | `SCHEMA_VERSION = 7`；新增 `_apply_schema_v7()`（`utterance_voiceprints` 表 + `idx_utterance_voiceprints_meeting`，`CREATE ... IF NOT EXISTS` 幂等）；`initialize()` 在 v6 补丁后调用 v7；`schema_migrations` 登记改为 `1..SCHEMA_VERSION`（原写法 `(1,2,3,4,5,SCHEMA_VERSION)` 在 7 下会漏登 6） |
| `backend/app/storage/meeting_repo.py` | M | 新增 `UtteranceVoiceprintRecord`、`SpeakerAssignmentResult`、`UTTERANCE_VOICEPRINT_BYTES`；`create_utterance_voiceprint` / `list_utterance_voiceprints` / `count_utterance_voiceprints` / `clear_utterance_voiceprints_for_speaker` / `clear_all_utterance_voiceprints`；`reassign_utterance` 同步 `utterance_voiceprints.speaker_id`；`apply_speaker_assignments`（单事务，供 BE-003 使用） |
| `backend/app/domain/realtime/diarizer.py` | M | `DiarizedChunk` 增加可选 `embedding: bytes \| None`；`_embedding_to_blob()`（仅接受有效 192 维、L2 归一化、768 字节）；`_classify_chunk` 三处算出向量的分支把向量挂到 chunk |
| `backend/app/domain/realtime/recluster.py` | A | 纯 numpy 平均链接（UPGMA）余弦聚类（NN-chain + 树切割，阈值 `1 − match_threshold`，不引入 scipy）；簇→说话人映射（持久声纹优先）；建议输出；模块 docstring 写明应用侧空说话人移除的 fail-safe 规则 |
| `backend/app/domain/realtime/service.py` | M | `_on_transcript` 在 `create_utterance` 之后条件落库（仅 loopback 真实音频且算出了向量；mic / Mock / 回放 / 无向量句不落库；不存音频） |
| `backend/tests/test_recluster.py` | A | 32 个测试（算法 / 建议 / 迁移 / 级联 / 接口契约 / 命名规则） |
| `backend/tests/test_wave10_diarization.py` | M | 迁移断言升级到 v7（表 / 索引 / 列 / 版本登记）；新增落库条件测试 |
| `backend/tests/test_v1enh_unit.py`、`backend/tests/test_wave14_usage_insights.py` | M | 仅把 `SCHEMA_VERSION == 6` 断言更新为 `7`（否则全量套件失败） |
| `docs/03-database/README.md` | M | Schema v7：表清单、§2.15、ER、§4.2、隐私与清理 |
| `docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md` | M | §3 持久化模型 v7；§4.2.1 重聚类建议 / 应用；§5.6 广播事件表；修订记录 |

未触碰任何 Forbidden 模块（`frontend/**`、`backend/app/core/{logging,config}.py`、`backend/app/main.py`、`backend/app/api/routes_diagnostics.py`、`backend/app/domain/diagnostics/**`、`docs/00-ssot/**`、`docs/01-prd/**`）。`git status` 中其他文件的改动来自并行 Worker，非本任务。

## 2. Acceptance Criteria 逐条结论

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 `SCHEMA_VERSION = 7`，新表与索引幂等创建；v6 库升级无数据丢失 | **满足** | `test_schema_v5_to_v6_idempotent_migration_preserves_data`（v5 旧库 → v7，旧数据保留）、`test_schema_v6_to_v7_migration_is_idempotent_and_preserves_data`（模拟 v6 库后重复 `initialize()` 两次） |
| AC-2 每条算出向量的 loopback 句落库 1 条 768 字节记录；mic / 回放 / 无向量句不落库 | **满足** | `test_utterance_voiceprint_persisted_only_for_real_loopback_vectors`（真实 loopback 1 条 768B 且 L2 归一化；mic / Mock / 回放 / 短句无向量均不落库；表只有向量与元数据列，无音频列） |
| AC-3 建议只读且幂等；持久声纹优先；空输入返回空建议 | **满足** | `test_suggest_is_read_only_and_idempotent`（两次响应 JSON 完全一致；调用前后 utterances / speakers / embeddings / 声纹行数不变）、`test_persistent_voiceprint_takes_priority_over_meeting_speaker`、`test_empty_input_returns_empty_suggestions` |
| AC-4 `N ≤ 3000` 句建议计算 < 2s（纯 numpy，不引入 scipy） | **满足** | `test_performance_3000_utterances_under_two_seconds`；实测 `N=3000`：`build_recluster_result` **0.33~0.35s**（`05-performance.log`） |
| AC-5 删除会议级联清除新表；文档同步 | **满足** | `test_voiceprint_row_cascades_on_utterance_and_meeting_delete`、`test_meeting_delete_cascades_utterance_voiceprints`；`03-database` 与 Contract 03 已更新 |

## 3. 真实命令与结果（裁决落实后重跑，证据归档于本目录）

```powershell
# 1) 相关单元测试（PowerShell 需自行展开通配符，等价于 bash 的 test_*diariz*.py）
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" -m pytest backend/tests/test_recluster.py backend/tests/test_wave10_diarization.py -q
# → 44 passed, 1 warning in 10.74s   (01-backend-tests-recluster.log)

# 2) 架构门禁
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" tools/check-architecture.py
# → Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.  exit=0   (03-architecture.log)

# 3) 全量后端回归
& "F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe" -m pytest backend/tests -q
# → 389 passed, 1 warning in 91.80s   (04-backend-tests-full.log)
```

E2E（与 BE-003 合并验证）见 `M18-BE-003_REPORT.md` 与 `02-e2e.log`。性能实测见 `05-performance.log`（Python 3.13.14 / numpy 2.5.5）。

## 4. Mock / Real 边界

- **真实声纹模型（sherpa-onnx `pyannote-segmentation-3.0` + `3dspeaker_speech_campplus`）：`NOT_EXECUTED`**。本任务全部测试使用合成 192 维向量与 `FakeDiarizationProvider`；真实模型下的向量质量、阈值校准、误合并率均未验证。
- SQLite、FastAPI 路由、事务、级联、WS 广播均为真实代码路径（非 Mock）；E2E 启动真实后端子进程。
- 未执行：真实 Windows 声卡采集、真实云端 ASR、真实多人会议样本。

## 5. 实现决策

1. **落库条件**：按 AC-2 字面执行——只要在线聚类为该句算出了有效 192 维向量就落库，包括 `500ms ≤ 有效语音 < 1s` 的短句。`duration_ms = end_ms − start_ms`。
2. **回放不落库**：除 `event.is_mock` 外额外以 `self._source_mode != "replay"` 排除回放会议（即便回放走真实 ASR 且算出了向量）。
3. **聚类算法**：NN-chain（平均链接可约，合并互为最近邻的簇等价于贪心全局最小合并）+ 合并树按阈值切割；复杂度 O(N²) 时间。`N ≤ 4000` 用稠密距离矩阵（64MB 上限），更大时自动切到向量和（O(N·d) 内存）实现；两种实现在测试中与 O(N³) 贪心参考实现逐标签一致。
4. **持久声纹优先**：簇质心与候选说话人质心相似度 `≥ match_threshold` 的候选中，只要有持久声纹说话人（`is_persistent=1`）就选其中最相似者，否则选当场说话人；都不满足则标记新说话人。允许多个簇映射到同一说话人（建议由用户确认）。
5. **建议列表**包含全部有向量句（含无需变更的），`utterance_count` 为参与聚类的有效向量句数；非法向量（维度 / 非有限 / 零范数）被跳过。
6. **`match_threshold`** 实时读取 `settings.audio.diarization_match_threshold`（clamp 到 `[0.40, 0.75]`，默认 0.54），与在线聚类同源。
7. **409 判定**：建议与应用接口在会议 `status=active` 或实时会话正在监听该会议时均返回 `409 MEETING_ALREADY_ACTIVE`；`paused` / `ended` 可用（与 M18-FE-002「已结束或暂停时可用」一致；暂停时内存时间轴已清空，CCR-018 §5 的歧义顾虑不成立）。该口径已同步 `w18-fe`。

## 6. 遗留与风险

- 阈值 `1 − match_threshold` 未经真实会议样本校准（CCR-018 §5 遗留）；只读建议 + 用户确认兜底。
- `N > 4000` 的超长会议走向量和实现，更慢（实测 `N=3000` 约 1.3~1.6s，`N=5000` 约 6s），超出 AC 范围但功能正确、在工作线程中执行。
- 向量属生物特征数据：仅本机 SQLite，不入诊断包、不外发；已纳入声纹清理与会议删除级联。
- 落库失败只记 warning、不阻断转写（设计取舍）；测试通过行数断言覆盖。
- **BLOCKER：无。**

## 7. 裁决落实（主控 2026-12-14）

| # | 裁决 | 状态 | 落实位置 |
|---|---|---|---|
| 1 | 409 口径维持（`active` / 监听中 → 建议与应用都 409；`paused` / `ended` 可用） | 已落实，无改动 | `service._ensure_meeting_reclusterable`；Contract 03 §4.2.1 |
| 2 | `new_<n>` 占位 key + 附带名称、suggestions 含全部有向量句 | 已落实，无改动 | `recluster.build_recluster_result`；Contract 03 §4.2.1 |
| 3 | 契约增量（`speaker.updated` 带 `removed: true`、apply 额外广播 `utterance.speaker_updated`） | 已落实 | Contract 03 §5.6 新增「重聚类应用广播事件表」（触发 → 事件 → payload），并写明 `removed` 为可选 boolean，仅移除空说话人时出现 |
| 4 | 空说话人移除改为 fail-safe：改过名的当场说话人变空也必须保留 | **已调整** | `meeting_repo._is_auto_generated_speaker_name()` + `apply_speaker_assignments` 第 5 步；规则写入 `recluster.py` 模块 docstring、`service.apply_recluster` docstring、`apply_speaker_assignments` docstring 与 Contract 03 §4.2.1；新增单测（见下） |
| 5 | 短句向量（500ms–1s）维持落库，报告写明质量未验证 | 已落实，无改动 | 本报告 §6 补充说明见下 |

裁决 4 的判定规则：仅名称仍为代码默认命名的说话人视为「未改名」——`我`、`他人`、`他人 N`（`^他人 \d+$`，在线聚类与重聚类应用创建临时说话人时使用的命名）。其余名称一律视为用户改名，永不移除；持久声纹说话人、`spk_self` / `spk_other`、仍被 `utterances` / `segments` 引用的说话人继续受保护。

裁决 4 新增 / 扩展的测试：
- `test_apply_removes_empty_speakers_but_keeps_persistent_referenced_and_renamed`：未改名的空说话人「他人 1」被移除；改名的空说话人「开发-李工」、持久声纹说话人、仍被段引用的说话人均保留。
- `test_default_speaker_name_predicate`：默认命名判定。
- `test_apply_empty_speaker_removal_follows_default_naming`（8 组参数）：`他人 1` / `他人 12` / `他人` 移除；`开发-李工` / `产品-周云` / `他人1` / `他人 1号` / `说话人 1` 保留。
- E2E `e2e/test_wave18_recluster.py`：新增改名说话人 `spk_e2e_named`（「开发-李工」），应用后变空但保留，`removed_speaker_ids` 仅含未改名的 `spk_e2e_temp`。

裁决 5 遗留说明：`500ms ≤ 有效语音 < 1s` 的短句向量已按 AC-2 落库，其向量质量与对重聚类建议的影响**未经真实声纹模型验证**（真实模型 `NOT_EXECUTED`）。

裁决落实后重跑结果（真实命令见 §3）：相关单测 **44 passed**、E2E **1 passed**（`02-e2e.log`）、架构门禁 **PASSED / 0 violations**、全量后端回归 **389 passed**。仍未 commit / push。
