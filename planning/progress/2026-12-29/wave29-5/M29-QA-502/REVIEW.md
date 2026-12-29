# M29-QA-502 独立复审报告（`QA-502 → QA-503` 移交签核）

- **独立评审人**：`w29-5-b4-qa502-reviewer`（Conversation ID: `7a457f5c-40bf-4d5d-81b1-2a00bd6e4f4a`，未参与 `M29-QA-502` 脚本编写或双 ABI 构建）
- **审查范围**：`F:/chongwu-projects/meeting-copilot-w29-5-b4`（分支 `feat/wave29-5-batch4`）
- **基线 / 前驱**：`0e0322c6e2a78568a133992b217781c08e730ffd`（PR #177 CI 7/7 适用项 PASS，暂未合入）；`DEV-IV` 签审 `target_sha=1da2196d8325bb13bcbc2cca3dc64e387d307e79`
- **评审方式与限制披露**：**纯只读文件核查**，无 shell/git/pytest 执行权限；未实际执行 `git diff --name-only 0e0322c..6a71199`、`pytest`、`e2e/w29_5_gate.py` 或 `check_results.py`，亦未直接校验仓外 10 份 `.exe` 的实际 SHA-256（由 `M29-QA-503` 独立从空目录重跑 G0–G4 补齐实跑复核）。

## 评审轮次记录

| 轮次 | 被审提交 | 结论 | 问题汇总 |
|---|---|---|---|
| Round 1 | `e0d304b4c7a601291f457c98e5db962514e2676c` | **`不建议通过`** | 4 Blocking（`B1–B4`）、3 High（`H1–H3`）、7 Medium |
| Round 2 | 加固提交 `af3ebee6e502d13592842507676a3079220f39e4` / 绑定 `gate_code_sha=9d364126ebf4119d26069a548c79813b958090a2` / 证据 `6a7119948eb30b004f01bf31a6cc86a1f2ae6ad0` | **`建议通过`** | **0 Blocking、0 High、0 Medium**；7 项 Low 卫生项（不阻断交接） |

## Round 1 问题闭环复核（Round 2 独立确认）

| 编号 | 状态 | 独立核查要点 |
|---|---|---|
| `B1` (`W29-57-04` 假停录与时间篡改) | ✅ 已闭环 | `e2e/w29_5_gate.py:1778-1791, 1877` 改用真实 `create_app(..., feature_flags=FeatureFlags(mock_providers=True))` + 真实 `rt.handle_control(action="start"/"stop")` 并断言 `stop_recording_final_state == "idle"`（`:1962`）；移除所有 `+0.01 ms` 人为改写，自然单调时钟间隔真实（`cp313`: 停录耗时 `79.0 ms`；`cp311`: `66.891 ms`）；`merge_label` 由真实 `ExplainService` `m4` 与 `frontend/src/components/meeting/ExplainCardStream.tsx` 检查导出。 |
| `B2` (`_pyz_toc_names` 静默空列表) | ✅ 已闭环 | `e2e/w29_5_gate.py:112-124` 出错或空 TOC 直接抛错；记录 `pyz_toc_count`（`cp313`: `2419/3392`；`cp311`: `2443/3416`）；`check_results.py:391-392, 408-409` 强校验 `int > 0`；`w28_only` 增扫 `app.agent.tasks.audit` 与 `app.agent.tasks`。 |
| `B3` (硬编码字段/结果) | ✅ 已闭环 | `fetchFn` 包装真实 `LocalCoreApiClient` 实采 `status`、`cache_control`（`w28_only` 实测 `no-store`）与操作计数；`_audit_scope_verifier` 计数器经 `/__gate_audit_reads` 实测 `reselect/cancel` 均为 `0`；双独立 HTTP 陷阱（tracing + LLM）均为 `0`；`post_ttl_create_status`、`error_code`、`ticket_renewed`、`W295-C34` 均由实测对象导出。 |
| `B4` (无暂停票校验不可恢复) | ✅ 已闭环 | `W29-57-01`（`:745-781`）取真实 `oldPauseId` → `cancel` → `release` → 实调 `POST .../resume` 验证 `404 NOT_FOUND`；`W29-57-03`/`W295-C35` 末会话 `i==99` 取真实 `last_pause_id` → `cancel` → 静默逐出后实调 `resume_audit_task` 与 `release_task` 均返 `404 NOT_FOUND`。 |
| `H1` (泄密扫描绕过) | ✅ 已闭环 | `check_results.py:66-75, 113-137` 改为精确点分路径白名单 `_ALLOWLIST_EXACT_PATHS`，同时扫描 dict keys 与 values，大小写不敏感匹配 hex32 与未白名单 hex64。 |
| `H2` (重复键/漏字段/SHA/模式白名单) | ✅ 已闭环 | `load_json_strict` 用 `object_pairs_hook` 拒绝重复 JSON 键；`_reconcile_cases` 校验 `cache_control`；CLI 新增 `--expected-gate-sha` / `--expected-base-sha` / `--expected-target-sha`；四场景全部锁定精确 `EXACT_EVIDENCE_MODES`。 |
| `H3` (`v3→v4` 竞态与 DB 指纹) | ✅ 已闭环 | `v3` cancel 响应被挂起至 `v4` 进入 `WAITING_INPUT` 后才释放，`v4` 完好完成（`pending_slots == [3]`）；`_db_full_fingerprint` 哈希 `schema_migrations MAX(version)`、全表有序行内容及 `data_dir` 文件清单（`agent_db_writes: 0, schema_version: 8`）。 |
| Medium 1–7 | ✅ 已闭环 | 冷启中位数（`±0.05 ms`）与增幅（`±0.001`）独立重算；突变集扩至 `30/30`；运行前强制校验 manifest/SHA/变体互异/`isolation_root`；`/api/v1/audio/devices` 读取 `inputs`+`outputs`（实测 `6`）；两类 `aclose` 故障拆分两个独立子进程并均验证后续 `create_task -> 503`；干净树 `9d36412` 实跑绑定 `gate_code_sha`；`VERIFICATION.md` 已披露 `desktop_gui_cold_start: "NOT_EXECUTED"` 与 `G3` 归入 `M29-QA-503`。 |

## 独立数值复算结论

- `manifest_{cp313,cp311}.json` ↔ `results_{cp313,cp311}.json` ↔ `VERIFICATION.md` 全部字段与 SHA 完全一致；5 份冻结产物 `exe_sha256` 1:1 匹配且互异。
- 包体增量：`cp313`（`+9,791,877` / `+9,801,229` B）；`cp311`（`+9,824,447` / `+9,834,114` B），均 `≤ 50 MiB`。
- 10× 冷启中位数与增幅：`cp313`（`3913.02` / `3893.39` `-0.50%` / `3838.34` `-1.91%` ms）；`cp311`（`4403.66` / `4273.20` `-2.96%` / `4231.28` `-3.91%` ms），手算精确一致。

## 残留 Low 卫生项（不阻断交接）

1. `tools/eval/w29_5/check_results.py:15` docstring 仍写 `26` 项突变（实现与 CLI 均为 `30`）。
2. `e2e/w29_5_gate.py:706` `rMarkBeforeReselect` 未使用（实际基线读取在 `:726`）。
3. `e2e/w29_5_gate.py:353` `_make_runtime_config` 参数 `mock_providers` 未使用。
4. `e2e/w29_5_gate.py:1050` 可控时钟负例中 `"terminal_get_status": 200` 为进程内调用映射字面量（已独立分列）。
5. `tools/eval/w29_5/check_results.py:79-80` `_RAW_HEX32_RE` 使用 `\b` 词边界（`sample_raw_hex` 仍由子串扫描拦截）。
6. `tools/eval/w29_5/check_results.py:205-225` `_reconcile_cases` 未校验 `session_alias`/`ticket_alias`（由 `check_cases.py` `W29-52-04` 承担）。
7. `e2e/w29_5_gate.py:1796-1806` `W29-57-04` 使用可控 `_BlockedGraph` + `FeatureFlags(mock_providers=True)` + Mock LLM（已在 `evidence_mode` 与 `VERIFICATION.md` 诚实披露）。

## 最终判定

**`建议通过`** — 同意按 `QA-502 → QA-503` 移交点放行至独立 QA `M29-QA-503`；`M29-QA-503` 需在独立空目录复跑 G0–G4（含 `G3` 上游回归与 `git diff --name-only 0e0322c..6a71199` 复核，保留 `desktop_gui_cold_start: NOT_EXECUTED` 与合成/Mock 边界披露）。
