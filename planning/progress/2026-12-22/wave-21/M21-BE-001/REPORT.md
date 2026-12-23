# M21-BE-001 模型空响应与模板隔离 — 执行报告（2026-12-22）

- 任务卡：[M21-BE-001](../../../../issues/wave-21/M21-BE-001.md) · P0 · 工作组 A · Backend
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2）
- 候选状态：工作区未提交改动（按任务卡不 commit / 不 push；无候选 SHA）
- 结论：**AC-1 / AC-2 / AC-3 自动化验证通过（本地 HTTP 流桩 + 服务层持久化 + 事件顺序）**

## 1. 改动文件（本卡）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/explain/explainer.py` | 仅在显式 Mock 路径（`isinstance(llm_provider, MockLLMProvider)`）调用 `MockLLMProvider.build_explain_sections`；新增 `_validate_explanation_sections` / `_raise_empty_explanation_response`：流结束校验有效正文与必需区块（`concise` 只校验 `talk`+`questions`，无引用时 `relation` 的权威文案仍由系统补），空流 / 解析失败 / 缺段均抛 `AppError(PROVIDER_UNREACHABLE, 502)`；`_parse_llm_sections_output` 不再用 `fallback_sections` 补缺段，无结构返回 `None` 走 parse_error |
| `backend/app/domain/explain/asker.py` | 非 Mock 空正文不再 `MockLLMProvider.build_ask_answer` 兜底，改为抛 `AppError(PROVIDER_UNREACHABLE, 502, "LLM follow-up answer returned an empty response")` |
| `backend/app/domain/v1enh/summary.py` | `_build_mock_summary` 只在 `llm_provider.is_mock` 分支构建（真实路径不调用）；`_ensure_seven_sections` 改为 `_validate_summary_sections`：空正文 / 缺 7 块任一标题均抛 `AppError`，不再补「暂无补充内容」；Map 每个阶段正文为空立即抛错，Reduce 逐块校验 |
| `backend/app/domain/v1enh/glossary.py` | 云端 LLM 抽取空响应 / JSON 解析失败 / 非数组抛 `AppError`，不再静默 `extract_terms_rule_based` 兜底（规则抽取仍保留在显式 Mock 分支）；`chunk_id` 不在候选 chunks 中时不再冒充来源 |
| `backend/app/providers/openai_compat.py` | SSE 流新增 `[DONE]` 追踪（有正文但无 `[DONE]` 的断流抛 `incomplete_stream`）、SSE `error` 错误帧抛 `provider_error_frame` 的 `AppError` |
| `backend/tests/test_wave21_be001_empty_response_isolation.py` | 新增 29 项测试：HTTP SSE 流桩参数化（explanation 7 形状 / ask 4 形状 / summary 5 形状）、Map 空段、concise、无证据文案、服务层持久化与事件顺序、fallback、上一版保留、glossary、AC-3 Mock 方法禁调 guard |
| `backend/tests/test_explain_segmenter_and_rag.py` | 按新语义更新 3 个旧断言：完整 legacy JSON/Markdown 仍解析、无标记纯文本改判缺段失败、缺 RELATION 的旧模板回退用例改判 `PROVIDER_UNREACHABLE`、20s 连续流夹具补齐 4 块（token 数不变 200） |

未改契约、Schema、开关、版本号、受保护基线或台账；未 commit/push。同工作区另有其他任务未提交改动，不在本卡文件列表内。

## 2. 验证命令 + 退出码 + 结果

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_wave21_be001_empty_response_isolation.py -q -rs`（**修复前 / 初版 28 项**） | 1 | **24 failed, 4 passed, 1 warning in 6.99s**（红测：旧实现不抛错，模板成功） |
| `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_wave21_be001_empty_response_isolation.py -q -rs`（修复后 29 项） | 0 | 29 passed, 1 warning in 2.24s |
| `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_wave21_be001_empty_response_isolation.py backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_explain_api_and_ws.py backend/tests/test_v1enh_unit.py backend/tests/test_v1enh_api.py -q -rs` | 0 | 98 passed, 1 warning in 46.87s |
| `backend/.venv/Scripts/python.exe -m pytest backend/tests -q -rs` | 0 | 521 passed, 1 warning in 136.02s |
| `backend/.venv/Scripts/python.exe tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations，PASSED |
| `$env:PYTHONUTF8='1'; backend/.venv/Scripts/python.exe -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests，OK（2.766s） |
| `backend/.venv/Scripts/python.exe -m py_compile <5 个改动源文件>` | 0 | compile OK |

证据文件：`RED_BEFORE.txt`（修复前 24 failed 全量输出）、`TARGETED_TEST_AFTER.txt`、`FULL_TEST_AFTER.txt`。

红测失败样例（旧版）：`test_explanation_http_stream_invalid_output_never_falls_back_to_template[empty_body]` 等在旧实现下 `DID NOT RAISE AppError`（旧路径把空流填成 `MockLLMProvider.build_explain_sections` 模板且 `is_mock=False`），新实现 29/29 通过。

## 3. AC-1 ~ AC-3 逐条实际观察 / 结论

### AC-1 — PASS

- 已分别覆盖：空白（empty_body）、仅结束标记（done_only）、错误帧（error_frame）、断流（broken_stream，有正文无 `[DONE]`）、缺段（missing_section）、仅空白（whitespace）、无结构文本（unparseable_text）。全部抛 `AppError`（`ErrorCode.PROVIDER_UNREACHABLE`，status 502，details.reason 分别为 empty_response / provider_error_frame / incomplete_stream / missing_sections / parse_error），无任何返回成功对象。
- 同一矩阵覆盖 ask（4 形状）与 summary（empty/done/whitespace/error frame/missing_sections 5 形状）均抛错、不返回模板；summary Map 空段单测 `calls == [1]`、报 `LLM summary map stage ... empty response`，未进入 Reduce。
- 服务层持久化：空流后 `segments.status == failed`、explanation 四段全 `""`、error_message 含 empty、无 `explain.done` 事件、`error` 恰 1 条且 `code == PROVIDER_UNREACHABLE`；`segment.created` 在 `error` 之前。无虚构 Action Items（summary 未落库、旧语义模板无输出）。
- `concise` 只校验 `talk`+`questions`：仅这两个标记的输出成功，logic/relation 为 `""`；`standard` 无引用时缺失 relation 仍由系统指定文案「知识库中未找到相关内容」补齐即可成功（有引用时缺 relation 判失败）。
- 结论：AC-1 通过。

### AC-2 — PASS

- 备用重试：主模型输出旧增量后缺段失败 → `used_fallback=True`、`model == fallback-model`、`explain.done.attempt == 2`、deltas attempts 1→2 单调（1 为旧增量、2 为终稿）；旧增量文本不在 `content_md`/最终 sections 中（`旧增量不该进终稿` 不在 content_md），primary.calls==1 / fallback.calls==1。
- 无备用首败：`status == failed` + `error` 事件 `PROVIDER_UNREACHABLE`；恢复 provider 后 `regenerate_segment` → `status == done`、`used_fallback is False`（可重试）；失败时 `usage_calls == []`，成功后 `len(usage_calls)==1` + is_mock False。
- 上一份成功结果：成功后再 `regenerate` 遇空响应，`status` 仍 `done`、`content_md`/四个 *_md/`model` 与 before 完全一致，仅多 error 事件；不覆盖。
- 纪要：成功生成并人工 `update_summary` 后 `force_regenerate=True` 遇空响应抛 AppError，`get_summary().content_md` 仍等于人工稿；恢复正常后强制生成成功。无备用/均失败显式失败且可重试。
- 结论：AC-2 通过。

### AC-3 — PASS

- 测试将 `MockLLMProvider.build_explain_sections`、`MockLLMProvider.build_ask_answer`、`summary._build_mock_summary`、`glossary.extract_terms_rule_based` 分别设为一调用即 `AssertionError`：真实成功路径（HTTP 流桩完整输出）与真实异常路径（7+4+5 形状全量参数）均不触发，29 项通过；无任何 Mock 模板内容生成。
- 显式 Mock：`test_explicit_mock_source_markers_unchanged` 断言 explain/ask/summary 的 `is_mock is True` 且内容非空；全量既有 replay 用例保持通过，来源标记不变。
- 真实成功只记一次：fallback 成功仅 1 个 `explain.done`，`usage_calls` 恰 1 条且 `is_mock False`、model=fallback-model（成功结果单次记）。`_build_mock_summary` 非 Mock 路径零调用。
- 结论：AC-3 通过。

## 4. 未验证项（NOT_EXECUTED）

- 真实云端 OpenAI-compatible / 真实 LLM 服务（本卡用 httpx.MockTransport 本地 HTTP 流桩 + in-process stub；按总计划分别标 `MOCK` 不冒充真实）——**未执行**。
- 真实 Windows 桌面 / Electron 前端 / E2E、PyInstaller 冻结冒烟、前端 typecheck/build ——**未执行**（本卡 Backend 范围，未触碰前端）。
- 无独立 Reviewer 复核（按流程待主控移交）。
