# v1.13.1 真实真机 P1 缺陷修复与复验报告

- **日期**：`2026-12-23`
- **分支**：`fix/v1.13.1-real-acceptance-p1`（基于 `develop@1648c68`）
- **来源缺陷**：[M21-QA-002 `v1.13.0` 安装版真机验收报告](../wave-21/real/REAL_ACCEPTANCE_REPORT.md) 实测捕获的 3 项 P1 缺陷
- **边界声明（Anti-Fake）**：
  - 本报告中的真机/真云端复验运行于**修复分支源码态生产模式**（`MC_RUNTIME_PROFILE=production`、`MC_REAL_AUDIO_CAPTURE=true`、真实 Windows 11 WASAPI 双路声卡 + 真实火山豆包 `seedasr_twopass` + 真实 `qwen-plus` + 真实 `text-embedding-v4`），**尚未**重建 `v1.13.1` Windows 安装包 `.exe`。
  - 已发布的 `v1.13.0` 安装包本身仍存在下列 3 项 P1 缺陷；PR 合入并完成 `v1.13.1` 发版重建后，仍须对新安装包做一次复核。
  - `ISSUE_CATALOG.csv` 中 `M21-QA-002` 保持 **`READY`**（真人物理耳麦入麦、OS 级全局快捷键/托盘点击、OS 级断网恢复、`OD-041`/`OD-042` 仍未关闭）。
  - 零 SQLite Schema 变更（保持 `SCHEMA_VERSION = 7`）、零 REST/WS 契约字段变更、零新增依赖、零特性开关变更。

---

## 1. 三项 P1 缺陷根因与修复汇总

### Fix 1：火山豆包 `seedasr_twopass` 静音超时断流 `45000081` 与反复重连
- **原现象（`v1.13.0` 安装版）**：3 分钟会议中触发 10 次 `45000081 Timed out waiting for the next audio packet` 及 `ASR_RECONNECTING`，顶栏反复报红并重连。
- **根因**：长时间静音/无音频包期间未向火山会话发送保活静音帧；暂停期间服务端空闲超时断连未被抑制。
- **修复**：
  - [volcengine_asr.py](../../../../backend/app/providers/volcengine_asr.py)：增加 `DEFAULT_VOLCENGINE_KEEPALIVE_INTERVAL_S = 3.0` 与 40ms `_SILENCE_KEEPALIVE_FRAME`，在活跃监听静音期持续发送保活静音帧并推进时间轴（下一真实帧自动重锚）；暂停时取消保活并抑制空闲 `45000081` 报错/重连（保留 `_ws` 供 `stop()` 排空末句），恢复时自动重连。
  - 单测：[test_volcengine_asr.py](../../../../backend/tests/test_volcengine_asr.py)（新增保活重锚与暂停抑制回归测试）。

### Fix 2：结束确认后自动纪要未生成（`GET /summary` 持续 `404`）
- **原现象（`v1.13.0` 安装版）**：勾选 `auto-summary-checkbox` 并确认结束后，历史页长期显示未生成纪要，`GET /api/v1/meetings/{id}/summary` 返回 `404`。
- **真云端诊断复现（`task-488`，3/3 必现）**：`POST /api/v1/meetings/{id}/summary` 实际已触发，但 `qwen-plus` 多次返回了被外层 ```` ```markdown ... ``` ```` 代码块围栏包裹的完整 7 段纪要（或微调二级标题标点/括号变体）；原 `_validate_summary_sections` 将外层围栏当作普通代码块跳过，导致 25s 生成的合法纪要被误判为 `502 missing_sections`（全部 7 个标题缺失）。此外，并行停止采集线程与适当放宽默认超时预算改善了慢停/长纪要边界。
- **修复**：
  - [summary.py](../../../../backend/app/domain/v1enh/summary.py)：
    - 新增 `_unwrap_outer_markdown_fence`（仅剥离显式带 `markdown`/`md` 标签且无中间提前闭合围栏的最外层围栏，**严禁**裸 ```` ``` ````/`~~~` 绕过校验）；
    - 新增 `_match_required_heading` 规范化无害 H2 标点/加粗/`Action Items（行动项）` 括号变体并回写标准标题（**严格拒绝** H3、正文提及、注释或代码块内假标题）；
    - 校验失败仅记录不含正文的结构化告警日志（`stage/reason/detail/lines`）；
    - 加固 `reduce_messages` Prompt：禁止外层围栏、要求逐字标题与非空正文（无内容写「- 暂无」）；
    - 默认 `timeout_ms` 由 `30_000` 调整至 `60_000`。
  - [service.py](../../../../backend/app/domain/realtime/service.py)：`_stop_all_channels()` 并行停止双路采集 worker（`asyncio.gather`）。
  - [meetingStore.ts](../../../../frontend/src/stores/meetingStore.ts)：`STOP_END_CONFIRM_TIMEOUT_MS` 由 `15_000` 调整至 `25_000`。
  - 单测：[test_wave21_r2_regressions.py](../../../../backend/tests/test_wave21_r2_regressions.py)、[test_wave21_int001_stop_summary.py](../../../../backend/tests/test_wave21_int001_stop_summary.py)、[wave21StopThenSummary.test.tsx](../../../../frontend/tests/wave21StopThenSummary.test.tsx)。

### Fix 3：合法 `qwen-plus` 引用被误标 `（引用校验未通过，待核对）`
- **原现象（`v1.13.0` 安装版）**：准确引用 `订单超时自动取消需求-V2.0.md` 的 3 段正文均被误标 `（引用校验未通过，待核对）`。
- **根因（两次真云端定位）**：
  1. Prompt 头部展示了 `doc_name` / `version` / `heading_path`，但校验仅比对 `hit.content`，导致复述文档版本 `V2.0` 被误判；且极性词校验 `and` 条件误将原文未出现的词判为冲突；
  2. `task-461` Segment 4 实测捕获：单分句同时引用多出处 `普通用户30分钟自动取消并退还优惠券对应知识库[#2][#1]；` 时，逐条孤立校验会将来自 `[#2]` 的 `30分钟` 错算到 `[#1]`（优惠券段落）头上导致误标。
- **修复**：
  - [evidence.py](../../../../backend/app/domain/explain/evidence.py)：
    - 新增 `build_citation_source_text(hit)` 组合模型可见头部与正文；
    - 修正 `claim_conflicts_with_source` 极性词判断（仅当双方均出现时比对否定极性）；
    - 新增 `claim_conflicts_with_sources` 与 `_is_complementary_citation_source`：同分句多引用联合无冲突时，仅放行具备独有事实锚点或独有领域词（且无极性/日期/版本冲突）的互补来源，**完整保留 R9 冗余/冲突附注剔除不变量**（如 `退款期限为30天。\n[#1][#2]` 仍剔除 `[#1]` 仅留 `[#2]`）。
  - [explainer.py](../../../../backend/app/domain/explain/explainer.py) & [asker.py](../../../../backend/app/domain/explain/asker.py)：切换 `source_texts` 为 `build_citation_source_text(hit)`，并补充单分句单引用的输出提示。
  - 单测：[test_wave21_be007_citation_validity.py](../../../../backend/tests/test_wave21_be007_citation_validity.py)。

---

## 2. 七项自动化门禁结果（全部 PASS）

| # | 门禁 | 命令 | 结果 |
|---|---|---|---|
| 1 | 架构边界 | `backend\.venv\Scripts\python.exe tools/check-architecture.py` | **`5/5 PASS`（0 violations）** |
| 2 | 后端全量测试 | `backend\.venv\Scripts\python.exe -m pytest backend/tests -q -rs` | **`674 passed, 1 warning`**（174.89s） |
| 3 | E2E 全量测试（清空代理 env） | `backend\.venv\Scripts\python.exe -m pytest e2e -q -rs` | **`34 passed`（0 skip，101.28s）** |
| 4 | 工具单测 | `backend\.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"` | **`47 tests OK`**（3.221s） |
| 5 | 前端类型检查（隔离 `%TEMP%\mc-fe-gate-v1131`） | `npm run typecheck` | **`PASS`（exit 0，0 errors）** |
| 6 | 前端单测（隔离目录） | `npm test` | **`68 files / 410 tests passed`**（117.55s） |
| 7 | 前端构建（隔离目录） | `npm run build` | **`PASS`（exit 0，vite 12.10s + tsc electron）** |

> 说明：仓库 `frontend/node_modules` 为历史不完整目录（缺 `.bin` / `vitest` / `vite` / `electron-updater`），按 `M21-OPS-001` 约定在隔离临时目录完成干净 `npm ci` 验证，完成后已清理临时目录。

---

## 3. 真机 WASAPI + 真云端全流程复验（`task-547`，exit `0`）

- **环境**：Windows 11 Home `10.0.26200` · 源码态 `production` · `volcengine / seedasr_twopass` · `qwen-plus` · `text-embedding-v4` · `mic_enabled=true` · `network_mode=auto`
- **隔离安全**：临时 `--user-data-dir` / `MC_DATA_DIR`，结束后 `temp_root exists=False`，`leftover_isolated_pids=[]`，`prod_appdata_untouched=True`。
- **结果明细**（见 [real_verification_evidence.json](real_verification_evidence.json)）：
  - **Fix 1（保活与暂停）**：**`PASS`** — 两次 `13s` 静音间隔 + `15s` 暂停，`error_45000081_count = 0`，`asr_reconnecting_count = 0`，`all_ws_errors = []`。
  - **Fix 2（停会→自动纪要→导出）**：**`PASS`** — `stop_to_idle_ms = 11,415.5 ms`，`stop_to_summary_ready_ms = 36,590.2 ms`，`summary_http_status = 200`，`summary_is_mock = false`，`summary_model = qwen-plus`，`summary_chars = 1,524`，`has_outer_code_fence = false`，`missing_headings = []`，`final_decision_in_summary = true`；导出 `md`（`200 / 3,673 B`）、`docx`（`200 / 38,637 B / PK magic=true`）、`html`（`200 / 5,465 B / no_script=true`）。
  - **Fix 3（引用一致性校验）**：**`PASS`** — `explanation_count = 4`，`explanations_with_citations = 4`，`explanations_with_valid_marker = 4`，`false_unverified_note_count = 0`，`any_mock_explain = false`。
- **截图目检**：
  - [01-live-clean-no-45000081-valid-citations.png](01-live-clean-no-45000081-valid-citations.png)：无红条报错，实时转写 4 句齐全，`#3 他人 1` 解释区块含干净 `[#1]` / `[#2]` / `[#3]` 引用且零「待核对」误标。
  - [02-history-auto-summary-ready.png](02-history-auto-summary-ready.png)：列表显示绿色「已有纪要」徽标，右侧完整渲染「真实采集会议」、导出按钮及 7 段结构化纪要卡片（含「下周五上线 / 全量回归验证」）。

---

## 4. 证据清单与后续步骤

- 证据文件：[real_verification_evidence.json](real_verification_evidence.json) · [01-live-clean-no-45000081-valid-citations.png](01-live-clean-no-45000081-valid-citations.png) · [02-history-auto-summary-ready.png](02-history-auto-summary-ready.png)
- 后续步骤：
  1. 将分支 `fix/v1.13.1-real-acceptance-p1` 提交 PR 至 `develop` 走 CI 与审查；
  2. 合并后发布 `v1.13.1`（重建 Windows 安装包并对新 `.exe` 抽检确认 3 项修复生效）；
  3. 仍待后续单开/排期项：P2 首次导览弹窗 z-index 遮挡隐私授权框、端到端 TTFT `P90 > 5s` 优化、以及 `M21-QA-002` 中剩余真人耳麦/OS 快捷键/弱网断连与 `OD-041`/`OD-042`。
