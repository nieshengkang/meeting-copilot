# M21-BE-002 纪要覆盖所有有效转写 — 执行报告（2026-12-22）

- 任务卡：[M21-BE-002](../../../../issues/wave-21/M21-BE-002.md) · P0 · 工作组 A · Backend
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- 候选状态：工作区未提交改动（按任务卡不 commit / 不 push；无候选 SHA）
- 上游：M21-BE-001 的未提交改动已在同一工作区（`backend/app/domain/v1enh/summary.py` 的 `_validate_summary_sections` 等），未回退，本卡改动叠加其上
- 结论：**AC-1 / AC-2 / AC-3 自动化验证通过（本地内存桩模型 + 临时 SQLite）**

## 1. 改动文件（本卡）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/v1enh/summary.py` | `_WindowItem` 增加 `utterance_id` / `segment_id` 两个关联字段（均有默认值）。重写 `_collect_window_items`：以最终转写 `utterances` 为事实骨干，每条有效 `utterance_id` 恰生成一个 window item，按 `(start_ms, created_at, 原列表序号)` 稳定时间排序；用 `segment.utterance_ids` 把语义段映射回覆盖的 utterance，仅把该段的 explanation 字段与 citations 作为补充挂到段覆盖的首个 utterance（anchor）上，其余被覆盖 utterance 只保留 `segment_id` 关联，不再用 `seg.raw_text` 二次重复正文；`speaker_name` 取最终 `utterance.speaker_name`（重聚类后以转写为准）。`utterances` 为空（无转写旧记录）时仍走原有 segments 回退分支。 |
| `backend/tests/test_wave21_be002_summary_coverage.py` | 新增 17 项 M21-BE-002 回归测试：AC-1 的混合双路/有段/无段/仅本人/短确认/同毫秒/重聚类/合并段/引用补充/旧记录回退/无效 id 场景；AC-2 短会一次请求、长会 Map 全量输入+Reduce 首中尾承诺、6000 字 Contract 05 边界；AC-3 开关默认值、无发言不虚构、人工编辑与导出。全部用唯一 `M21BE002-*` 标记断言**实际发送给桩模型的 messages**。 |

未改 `service.py`（`V1EnhService.generate_summary` 已原样把 `list_utterances` / `list_segments` / `list_qas` 传入 `generate_meeting_summary`，无需改动）。
未改契约、Schema、开关、版本号、受保护基线或台账；未 commit / push。同工作区另有其他任务未提交改动，不在本卡文件列表内（含 `backend/tests/test_wave21_dual_channel_timeline.py`，见 §4 说明）。

## 2. 原问题复现与修复机制

**原问题（旧 `_collect_window_items`）**：`summary.py:89` 的 `if segments:` 为真时只遍历 `segments`，完全不读 `utterances`。默认 `explain_self=False` → mic（本人）发言被自动分段过滤，没有 segment，于是本人的交付承诺永远进不了纪要提示词。

**复现（旧版，RED）**：构造 远端议题（loopback，有段）+ 本人的交付承诺（mic，无段）+ 远端测试安排（loopback，有段）三句带唯一 `M21BE002-*` 标记的转写，`generate_meeting_summary` 的桩模型收到的消息里只有前、后两个段的文本，`M21BE002-PROMISE` 出现 0 次。`RED_BEFORE.txt` 中 8 个失败正是这一批核心断言（旧实现 `_WindowItem` 无 `utterance_id`，且未覆盖的 mic 句不在消息里）。

**修复机制**：
1. `_WindowItem` 增 `utterance_id: str = ""`、`segment_id: str = ""`，把「最终转写 ID → 事实记录」的对应关系显式化。
2. `_collect_window_items` 先按稳定时间顺序排 `utterances`：`(int(start_ms), created_at or "", enumerate index)`（同毫秒由 `created_at`、再按原列表/rowid 顺序兜底，稳定不依赖 dict/set 迭代）。
3. 用 `segment.utterance_ids` 建 `segment_by_utterance`（按 `seq_num`、`start_ms`、`segment_id` 排序后 `setdefault`，同 id 重复只认第一段）；每个 segment 的第一个被覆盖 utterance 作为 anchor，`explanation_talk/relation/questions` 与 `citations` 只挂 anchor 一次，其余同段 utterance 只带 `segment_id`；`text` 只用 `utterance.text`，不用 `seg.raw_text` 二次拼接 → “同一发言重复进入正文”被消除。
4. `speaker_name` 用 `utterance.speaker_name`（重聚类后是最终名；不读可能过时的 `seg.speaker_name`）。
5. 无 `utterances` 的旧记录走原有 segments 回退分支（保留 `seg.raw_text` 与全部 explanation），旧记录可读。
6. `compute_meeting_char_count`、`DEFAULT_MAP_REDUCE_CHAR_THRESHOLD=6000`、七区块 `SUMMARY_SECTION_HEADINGS`、`update_summary`/导出路径均未改；`explain_self` 开关默认 `False` 未动。

## 3. AC-1 ~ AC-3 逐条实际观察 / 结论

### AC-1 — PASS

`backend/tests/test_wave21_be002_summary_coverage.py`（17 passed，`TARGETED_TEST_AFTER.txt`）：

- **混合双路 / 有段 / 无段**：3 条 `utterances`（loopback 有段 2 条 + mic 无段 1 条），旧版只发 2 段文本、`M21BE002-PROMISE` 0 次；新版 `_collect_window_items` 返回 `[utt_topic, utt_promise, utt_plan]` 且实际消息 3 个 marker 各恰好 1 次、顺序 `TOPIC < PROMISE < PLAN`（`test_ac1_collect_window_items_uses_utterance_id_backbone_and_stable_time_order`、`test_ac1_mixed_dual_channel_message_contains_every_utterance_id_exactly_once`）。
- **仅本人**：全 mic 无 segment，2 条 marker 各一次，`我: ...` 名称正确（`test_ac1_only_self_meeting_survives_without_any_segment`）。
- **短确认**：有 segment 时 `M21BE002-CONFIRM-A/B` 两句短确认仍进消息各一次（`test_ac1_unsegmented_and_short_confirmation_utterances_survive_with_segments`）。
- **同毫秒**：`[late, early, middle]` 乱序输入按 `start_ms→created_at→输入序号` 排回 `early→middle→late`；完全同刻时保持输入行序（`test_ac1_same_millisecond_utterances_keep_stable_time_order`）。
- **重聚类**：转写 `speaker_name=客户部-张敏` vs segment 旧名 `他人 1`，消息用最终名且旧名不出现（`test_ac1_reclustered_speaker_names_come_from_final_utterance_not_stale_segment`）。
- **合并段**：`is_merged=True` 覆盖 3 条 utterance → 3 个 item 各一次、无重复；explanation 只挂 1 个 anchor，3 个 item 均 `segment_id=seg_merged`（`test_ac1_merged_segment_utterances_each_once_and_explanation_attached_once`）。
- **引用补充**：`citations` 仅 anchor 有 1 条，消息中 `📎 积分规则PRD.md › 3. 过期规则` 恰 1 次（`test_ac1_segment_citations_are_attached_to_anchor_utterance_once`）。
- **有段不重复**：3 条 utterance 的 segment `raw_text` 是拼接文本，消息每个 `M21BE002-SEG-*` 仍只 1 次，证明没有把 `seg.raw_text` 重复并进正文（`test_ac1_segmented_utterance_text_is_not_repeated_by_segment_raw_text`）。
- **旧记录兼容**：`utterances=[]` 时 `_collect_window_items` 返回原 segment 文本/explanation，仍可读（`test_ac1_legacy_record_without_utterances_falls_back_to_segments`）。
- **无效 segment id**：`seg.utterance_ids=['utt_missing']` 不产 ghost item（`test_ac1_unknown_segment_utterance_ids_do_not_create_ghost_facts`）。
- 结论：AC-1 自动化 PASS（每条有效 `utterance_id` 在事实输入恰好一次，名称与顺序正确）。

### AC-2 — PASS

- **短会一次请求**：`test_ac2_short_meeting_sends_exactly_one_llm_request` → `used_map_reduce is False`、`len(llm.calls) == 1`、两条 `M21BE002-SHORT-1/2` 各一次。
- **长会全部 Map 输入 + Reduce**：`test_ac2_long_meeting_all_map_inputs_and_reduce_carry_first_mid_last_promises` → 9 条长会转写（阈值 600）产生 `len(llm.calls) >= 3`；全部 9 个 `M21BE002-L00..L08` 在 `llm.calls[:-1]`（全部 Map user 消息）各 1 次；`M21BE002-PROMISE-FIRST` 落在第 1 个 Map、`MIDDLE` 在中间独立 Map、`LAST` 在最后 Map，且三者均进入最后 Reduce 消息（桩 Map 回应回声了输入 marker 验证链路）。`used_map_reduce is True`。
- **6000 字边界按 Contract 05 计数**：`test_ac2_6000_char_boundary_uses_contract_05_count` → `DEFAULT_MAP_REDUCE_CHAR_THRESHOLD == 6000`；`compute_meeting_char_count == 6000` 时 `used_map_reduce is False` 且恰 1 次调用，`6001` 时 `True` 且 ≥2 次；还验证该计数含 `seg.raw_text` + `explanation.content_md`（3000+2000+1000=6000 / 6001）。
- 结论：AC-2 自动化 PASS（真实模型是否提取承诺由 QA-002 抽检，NOT_EXECUTED）。

### AC-3 — PASS

- **开关不变**：`test_ac3_explain_self_default_switch_is_unchanged` → `default_settings_dict()['explain']['explain_self'] is False`、`ExplainSettingsConfig().explain_self is False`（未改任何设置/开关代码）。
- **无发言不虚构结论**：`test_ac3_empty_meeting_does_not_fabricate_conclusions` → `used_map_reduce is False`、1 次请求、用户消息为 `（无发言记录）`、`_collect_window_items([], []) == []`。
- **旧记录可读**：见 AC-1 `test_ac1_legacy_record_without_utterances_falls_back_to_segments`。
- **编辑和导出不丢字段**：`test_ac3_manual_edit_and_export_keep_all_fields` → 真 SQLite/V1EnhService：生成后 `update_summary(content_md=原文+人工)` 返回 `content_md==edited` 且 `model/provider/is_mock/used_map_reduce` 同原值；`export_summary(format='md').content.decode() == edited_md` 含 `M21BE002-MANUAL`；七区块仍全。
- 结论：AC-3 自动化 PASS。

## 4. 测试命令 / 退出码 / 结果

均从仓库根 `F:\chongwu-projects\meeting-copilot` 执行，Python 为 `backend\.venv\Scripts\python.exe`（3.13.14），`$env:PYTHONUTF8='1'`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be002_summary_coverage.py -q -rs`（**修复前 RED，17 项） | 1 | **8 failed, 9 passed, 1 warning in 1.15s** — 红测：`utterance_id` AttributeError / `M21BE002-PROMISE` 0 次（`RED_BEFORE.txt`） |
| 同上（**修复后**） | 0 | **17 passed, 1 warning in 0.36s**（`TARGETED_TEST_AFTER.txt`） |
| `... -m pytest backend/tests/test_wave21_be002_summary_coverage.py backend/tests/test_v1enh_unit.py backend/tests/test_v1enh_api.py backend/tests/test_wave21_be001_empty_response_isolation.py -q -rs` | 0 | **63 passed, 1 warning in 12.89s**（`RELATED_TESTS_AFTER.txt`） |
| `... -m pytest backend/tests -q -rs --ignore=backend/tests/test_wave21_dual_channel_timeline.py` | 0 | **538 passed, 1 warning in 187.85s**（`FULL_TEST_AFTER_EXCL_CONCURRENT.txt`） |
| `... -m pytest backend/tests -q -rs`（共享工作区原样） | 1 | **7 failed, 540 passed, 1 warning in 150.69s**（`FULL_TEST_AFTER.txt`）——7 条全部来自并行任务的未提交红测 `backend/tests/test_wave21_dual_channel_timeline.py`（`RealtimeService` 无 `_channel_sent_ms` 等），非本卡文件、未触碰；排除该文件 538 passed。 |
| `... -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests in 3.982s, OK（`TOOLS_UNITTEST_OUTPUT.txt`） |
| `... tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations, PASSED（`ARCH_OUTPUT.txt`） |
| `... -m py_compile backend/app/domain/v1enh/summary.py backend/tests/test_wave21_be002_summary_coverage.py` | 0 | compile OK |

> 说明：`FULL_TEST_AFTER.txt` 的 7 个失败是 14:20 由另一并行任务新写入的 `backend/tests/test_wave21_dual_channel_timeline.py` 及其 `backend/app/domain/realtime/service.py` 未提交改动所致（不是本卡文件）；本卡未改那两文件。本卡基线为 BATCH1 复验的 521 passed + 本卡新增 17 = 538，`FULL_TEST_AFTER_EXCL_CONCURRENT.txt` 恰为 538 passed。
> 1 warning 全为既有 `StarletteDeprecationWarning`（非本波引入）。

## 5. 真实组件 / 模拟组件 / 未执行项及未验证项

- 组件：`Database` 临时 SQLite 真实读路径（服务层 `V1EnhService.generate_summary` 的 edit/export 仅此一处）；核心 summary 用例是真实 `generate_meeting_summary` 代码 + 进程内 `_RecordingLLM`（`LLMProvider` 非 Mock 子类，记录真实 `stream_chat` 收到的 messages，不是 `MockLLMProvider`）**MOCK 桩**。**无真实云端 LLM**。
- 未执行（NOT_EXECUTED）：真实云端 LLM 提取承诺（QA-002 抽检）；真实 Windows 桌面/Electron/E2E/PyInstaller；前端 typecheck/build（本卡 Backend 范围未碰前端）；独立 Reviewer 复核。
- 未验证项：以上 NOT_EXECUTED 项全部未验证，不得以本卡自动化 PASS 代替；本卡自动化范围内无剩余未验证项。

## 6. 回滚 / 数据兼容 / 遗留风险 / 待 Reviewer 核验

- 回滚：仅回退本卡 `summary.py` 的 `_WindowItem` 两字段与 `_collect_window_items` 两个改动块（恢复原 `if segments` 分支）并删 `backend/tests/test_wave21_be002_summary_coverage.py`；不触碰原始转写、既有纪要、人工编辑纪要，不做批量重写。回滚后旧行为恢复（含原缺陷），数据无迁移。
- 数据兼容：纯读输入构造，无 Schema/字段/API 变更；`utterances` 为空旧记录走原 segments 分支可读。
- 遗留风险：若 segment 的 `utterance_ids` 含未知 id（无对应 utterance）该段不会被采用（已有 `test_ac1_unknown...`）；若多段同 id 只采排前的段（`seq_num` 优先）。anchor 为段内按稳定时间第一条有效 utterance，其余覆盖项的 `explanation_*`/`citations` 被有意不重复。请 Reviewer 核验该取舍是否影响非均匀段（可补充证据）。
- 待 Reviewer：独立复跑 RED_BEFORE/ TARGETED_TEST_AFTER；核验 6000 边界计数；确认 `explain_self` 未被改动；核对共享工作区其他任务改动不纳入本卡。

## 7. 证据文件

`RED_BEFORE.txt` · `TARGETED_TEST_AFTER.txt` · `RELATED_TESTS_AFTER.txt` · `FULL_TEST_AFTER.txt` · `FULL_TEST_AFTER_EXCL_CONCURRENT.txt` · `ARCH_OUTPUT.txt` · `TOOLS_UNITTEST_OUTPUT.txt`
