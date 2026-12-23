# M21-BE-007 引用合法性与证据一致性 — 执行报告（2026-12-22）

- 任务卡：[M21-BE-007](../../../../issues/wave-21/M21-BE-007.md) · P1 · 工作组 A · Backend / AI
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）
- 分支：`develop`（工作区未提交；按要求不 commit / 不 push，无候选 SHA）
- 上游：M21-INT-001 及 BE-001/002/005 等未提交改动已在当前工作区，未回退、未触碰
- 结论：**AC-1 自动化 PASS；AC-2 指定反例与硬冲突样本 PASS（语义支持度盲审 NOT_EXECUTED）；AC-3 后端同源一致 PASS（前端渲染/真机 NOT_EXECUTED）；D5 未裁决涉界项 BLOCKED，整卡未标通过**

## 1. 改动文件（本卡增量）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/explain/evidence.py` | 末尾新增 M21-BE-007 引用校验区块（+168 行）：`CitationValidationResult`、`find_citation_indices`、`claim_conflicts_with_source`、`validate_citation_references`、`CITATION_UNVERIFIED_NOTE`。对一段文本按句检查 `[#n]`：编号不在本次 `citations` 的 `citation_index` 集合（`[#0]`/`[#99]`）→ invalid；在范围内但句子的数字/单位/日期/版本/否定与所引原文硬冲突 → unsupported。两者都摘除编号并在句尾标「（引用校验未通过，待核对）」。仅覆盖指定硬检查，不做语义蕴含判断 |
| `backend/app/domain/explain/explainer.py` | 顶部 import 增补 evidence 的新 helper；`stream_generate_explanation` 的终稿 `relation` 后处理处（原「缺 [#1] 补出处」块）接入：非 Mock 路径先 `validate_citation_references(resolved["relation"], citations, source_texts=[hit.content...])`，失效编号摘除+待核对；已有合法编号（如正确 [#2]）时不再误补 [#1]；无编号且结论与 `citations[0]` 原文硬冲突时不补 [#1]、改标待核对；无编号且有支撑时仍走原「关联出处 … [#1]」原文。显式 Mock 路径不动 |
| `backend/app/domain/explain/asker.py` | 顶部 import 增补 `validate_citation_references`；非 Mock `answer_md` 生成后调用同一校验（answer 无自动补出处路径，只做失效编号摘除+待核对） |
| `backend/tests/test_wave21_be007_citation_validity.py` | 新增 23 项红/绿测试（427 行）：桩模型分片流（含 `[#` + `1]` 跨片）、服务层 `ExplainService` 持久化 + `explain.done`/SQLite/`list_meeting_segments` 同值、逐条核来源、正反样本 |
| `backend/app/domain/v1enh/summary.py` | **未改**：summary 没有 `[#n]` 数值编号引用链（只用 `📎 doc › heading` 文本且引用来自已净化 explanation 记录）；评估后无落点，不硬改 |

未改 Contract / Schema / 默认开关 / 版本号 / 受保护基线 / 台账。未新增字段、事件、状态、超时预算。
同文件里的 M21-BE-001 等前序改动原样保留，未回退。本卡只动 Allowed Modules 与 `backend/tests/` 本卡测试文件。

## 2. 原问题复现与修复机制

### 原问题（旧代码，`RED_BEFORE.txt`）

合成复现（只给 7 天退款条款，`ExplainKBSearchResult.hits=[退款条款命中]`，桩模型 relation 为 `本年度市场推广预算为 1000 元 [#99]。`）：

- 旧终稿：`本年度市场推广预算为 1000 元 [#99]。（关联出处：退款规则.md › 退款规则 › 3.1 退款期限 [#1]）`
- 越界 `[#99]` 原样保留，且因为 `"[#1]" not in relation` 又把无支撑的预算结论自动附上 `[#1]` → 「标成有据」。
- 另一旧缺陷：正确只引 `[#2]` 的句子（`电子发票应在订单完成后 30 天内开具 [#2]。`）也会被旧的条件自动补 `[#1]` → 正确引用被误绑到第一条证据。
- 旧代码对无编号的预算结论 `本年度市场推广预算为 1000 元。` 也自动补 `（关联出处…[#1]）`，同样误绑。

### 修复机制（现行契约内，无新字段）

1. `validate_citation_references(text, citations, source_texts)`：把文本按句切分（`。！？!?；;` / 换行），取句内所有 `[#n]`；`citation_index` 集合以**本次** `citations` 为准（不是全局）；越界编号 → `invalid_indices`、摘除；范围内的编号再与 `source_texts[position]`（命中原文 `hit.content`，不是截断 snippet）比对 `claim_conflicts_with_source`：带单位的数字（金额/天数/比例）、日期、版本 token、否定极性任一冲突 → `unsupported_indices`、摘除。被摘除句原文保留，句尾追加 `CITATION_UNVERIFIED_NOTE = "（引用校验未通过，待核对）"`。`had_reference` 记录是否出现过编号（即使被摘除，也阻断后续自动补#1）。
2. `explainer.py` 终稿后处理：非 Mock/有 citations 时先审计上述；只有 `not flagged and not had_reference`（整块完全没有引用型标记）才进入原「缺 [#1] 补出处」路径，并先用 `claim_conflicts_with_source` 判断首条原文是否与结论硬冲突——冲突则不补、标待核对。已有任何合法编号（如 [#2]）不补 [#1]。有 `[#0]/[#99]` 或硬冲突（flagged）绝不补 `[#1]`。
3. `asker.py` 非 Mock answer 同用 `validate_citation_references`；不改流式增量协议（`explain.delta` 仍是 provisional，`explain.done` 的 authoritative sections 是校验后的终稿），跨增量边界在终稿拼合后判断（分片拆开的 `[#` + `1]` 通过）。
4. 判定阈值是无参数保守规则，未用 Mock 自动改任何检索阈值。

**检索候选 ≠ 已支撑结论**：`citations[]` 仍按 Contract 04 返回本次检索的候选（结构/字段不变）；只有 `relation`/`answer_md` 文本里经 `validate_citation_references` 通过并保留的 `[#n]` 才视为「已绑定结论」。未通过（越界、硬冲突、无支撑）的句子标「（引用校验未通过，待核对）」，不得把候选本身当有据。

## 3. Acceptance Criteria 逐条

| AC | 状态 | 实际观察 / 预期 / 结论 |
|---|---|---|
| **AC-1** | **PASS（自动化，MOCK 桩）** | 无证据：`citations==[]`、`sections.relation == "知识库中未找到相关内容"`、模型编造关系文本不出现（`test_ac1_no_evidence_keeps_mandated_text_and_does_not_show_model_relation`）。有证据分别：`[#0]`/`[#99]` 摘除并标待核对且不出现 `[#1]`（param `test_ac1_out_of_range_citation_is_removed_and_flagged`）；缺编号且有支撑 → 原「关联出处 … [#1]」且指向 `citations[0]` 原文；缺编号无支撑 → 不补、标待核对；重复 `[#1][#1]` 保留且同指 #1；跨分片 `[#`+`1]` 终稿识别（`test_ac1_cross_chunk_marker_is_recognized_in_final`）且跨片 `[#`+`99]` 摘除（`test_ac1_cross_chunk_out_of_range_marker_is_flagged`）；正确 `[#2]` 不被误绑 `[#1]`（`test_ac1_correct_second_citation_is_not_misbound_to_first`）。「逐条定位原文」：每个保留的 `[#n]` 都满足 `citations[n-1].citation_index==n` 且主题词在 `snippet` 中（`test_ac1_valid_citation_points_back_to_exact_source_text`）。**23 passed** |
| **AC-2** | **PASS（指定反例 + 硬冲突正反样本，MOCK）；语义支持度盲审 NOT_EXECUTED** | 反例主样本：仅 7 天退款证据时，`本年度市场推广预算为 1000 元 [#99]。` → `[#99]` 与 `[#1]` 均不在终稿、`待核对` 在（`test_ac2_only_refund_evidence_budget_conclusion_not_sourced`）；无编号同句 → 不自动补 [#1]（`test_ac2_budget_claim_without_marker_is_not_auto_bound_to_refund`）；编号在范围内但 1000 vs 原文 500 冲突 → 不绑定（`test_ac2_valid_index_but_conflicting_amount_is_not_bound`）。金额、天数、比例、版本各一对正反样本全过：正=保留 [#1]，反=摘除并标待核对（`test_ac2_amount_days_ratio_version_positive_negative_pairs`，另附日期/否定）。规则只证明这些指定硬冲突检查，**不宣称证明语义支持度，语义支持度另做盲审（NOT_EXECUTED）** |
| **AC-3** | **部分 PASS（后端同源）；前端渲染/真机 NOT_EXECUTED** | `ExplainService` 走完：`explain.done.sections.relation` == SQLite `explanations.relation_md` == `service.list_meeting_segments()[0].explanation.relation_md` == reopen 同文件读回（`test_ac3_persisted_relation_is_same_across_event_repo_and_list_read`）；ask.done 的 answer_md == `list_meeting_qas().answer_md`（`test_ac3_ask_answer_persisted_sanitized_too`）。前端主窗 `ExplainCardStream.tsx:814/816`、悬浮窗 `FloatingOverlayView.tsx:1168`、历史 `HistoryPage.tsx:2148` 都读同一 `exp.sections.relation` 字段（`READ_PATH_EVIDENCE.txt`）→ 无第二写入面。20 号裁决「解释与追问记录不导出」→ 无解释导出路径（summary 导出不消费 relation）。**未执行**：真实 UI 渲染/转写、e2e、真机。 |

**D5 未裁决 BLOCKED（不得当成已验收）**：①「仅给确有支持的结论绑定编号」的一般化规则/阈值（D5 建议边界）→ 未获裁决，不实施，记 `BLOCKED`（本轮只做指定硬冲突的保守校验，不是语义支持度规则）；② 新增可选兼容字段 / 引用状态字段 → `BLOCKED`，未新增任何字段；③「故障与无结果分开」的契约边界 → 归 INT-002，`BLOCKED`；④ 真实模型阈值标定 → 不依据 Mock 改阈值，`NOT_EXECUTED`。
**未改「缺 [#1] 补出处」规则本体**：无任何引用时仍输出原「（关联出处：… [#1]）」文案与行为（有支撑缺编号用例证明）。只收窄其被误触发的边界（已有合法编号不补、校验失败不补）——属现行反幻觉铁律内修复。

## 4. 测试命令 / 退出码 / 结果（workdir 仓库根，`$env:PYTHONUTF8='1'`）

| # | 命令 | 退出码 | 结果 | 证据 |
|---|---|---:|---|---|
| T0 红 | `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py -q -rs`（改代码前，23 项） | 1 | **18 failed, 5 passed, 1 warning in 4.45s**（旧代码：越界编号保留+自动附 [#1]；[#2] 被误绑 [#1]；新 helper 未实现） | `RED_BEFORE.txt` |
| T1 绿 | 同上（改后） | 0 | **23 passed, 1 warning in 1.94s** | `TARGETED_TEST_AFTER.txt` |
| T2 相关 | 同上 + `test_explain_segmenter_and_rag.py` + `test_explain_api_and_ws.py` + `test_wave21_be001_empty_response_isolation.py` + `test_wave21_be002_summary_coverage.py` + `test_wave21_int001_stop_summary.py` | 0 | **127 passed, 1 warning in 44.55s** | `RELATED_TESTS_AFTER.txt` |
| T3 全量 | `backend\.venv\Scripts\python.exe -m pytest backend/tests -q -rs` | 0 | **590 passed, 1 warning in 491.73s (0:08:11)**（含并行任务未提交改动；本卡新增 23 项） | `FULL_BACKEND_AFTER.txt` |
| A1 架构 | `backend\.venv\Scripts\python.exe tools\check-architecture.py` | 0 | **Architecture gate PASSED: 5 checked, 0 skipped, 0 violations** | `ARCH_AFTER.txt` |
| C1 | `python -m py_compile`（3 个改动源文件） | 0 | compile OK | 本报告 |
| E1 离线评测 | `python planning\progress\2026-12-22\wave-21\M21-BE-007\offline_eval.py`（MOCK 合成规则样本） | 0 | pair_pass 6/6，out_of_range_pass 2/2 | `OFFLINE_EVAL.txt`、`offline_eval.py` |
| W1 | `git diff --check` 三文件 | 0 | 无空白错误 | — |

基线参照：M21-INT-001 报告时全量 556 passed；本轮 590 包含其后的并行未提交测试增量，非本卡全部归因。`SKIPPED: 0`。
**真实/模拟边界**：全部为 MOCK/stub——`_ChunkedLLMProvider` 桩模型分片流 + 真实 `ExplainService`/`ExplainRepository`/临时 SQLite；无真实云端 LLM、无真实 Windows 声卡、无 Electron 真机。未跑 e2e / frontend typecheck / build（本卡 Backend 范围）。

## 5. 未验证项 / 边界 / 回滚

- **NOT_EXECUTED**：真实 LLM/网络、真实 UI 主窗/悬浮窗/历史/导出的人工验收、Electron e2e、真实语义支持度盲审。
- **BLOCKED**：D5 涉界项（见 §3 末）——不标整卡通过。
- **回滚**：只回退本卡在 `evidence.py` 的尾部新增区块、`explainer.py` 的 M21-BE-007 后处理块及 import、`asker.py` 的 import+校验三处，并删除 `backend/tests/test_wave21_be007_citation_validity.py`；保留 M21-BE-001/002/005/INT-001 等他卡改动与 progress 记录。无 Schema / 数据迁移，回滚零数据影响。
- **遗留风险**：`claim_conflicts_with_source` 是窄规则（只认带单位的数字、日期、版本 token、否定词极性），可能漏掉非数字语义矛盾（盲审）；数字/单位匹配是字面规范（`日`↔`天` 归一），若原文同义改写（中文数字）会保守标「待核对」，是 fail-closed 方向。不宣称消除全部幻觉（AC-3）。
- **待 Reviewer**：复跑 T1/T2；抽查 `[#0]`/`[#99]`/`[#2]`/跨分片/预算反例；确认未新增字段/契约/开关；审阅 §3 的 D5 BLOCKED 清单。

## 6. 证据文件索引（本目录）

- `RED_BEFORE.txt` — 改代码前 18 failed / 5 passed 原始输出
- `TARGETED_TEST_AFTER.txt`、`RELATED_TESTS_AFTER.txt`、`FULL_BACKEND_AFTER.txt`、`ARCH_AFTER.txt` — 改后命令输出
- `OFFLINE_EVAL.txt` / `offline_eval.py` — 合成规则离线评测（6 对 + 2 越界）
- `READ_PATH_EVIDENCE.txt` — 主窗/悬浮窗/历史读取 `exp.sections.relation` 同源证据
- `WORKSPACE_STATUS_BEFORE.txt`、`DIFF_STAT_BEFORE.txt`、`FILE_HASHES_BEFORE.txt` — 开工时工作区快照（看到前序未提交改动未回退）

> Wave 21-R1 返工：R1-06 [Low] 多行换行被 `re.split` 吞掉已修复，见 [m21-be-007_rework.md](../../wave-21-r1/m21-be-007_rework.md)。
