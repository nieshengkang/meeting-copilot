# Meeting Copilot `v1.14.1` 发布说明（Hotfix：实云行动项提取修复）

- **发布日期**：`2026-12-25`（发版准备中，待人工 CTO 批准合入 `develop` / `main` 并打 `v1.14.1` tag）
- **安装包**：`Meeting-Copilot-Setup-1.14.1-x64.exe`（Windows x64 NSIS，**`275,065,671` 字节 / `262.32 MB`**）
- **SHA-256**：`4187DA52D2941E8BA11C679DD681537D28FD7F13960D6AEDB7E47FE3976D6BBA`
- **SHA-512（Base64）**：`mjWs+zRSdRkoDXiOXoUglSKhCwTbxzJ2Qp4D44BXTrOo1xtDlxhAZIRf6VpObPhSu2OrwK7uyfyqyUHzBbnIPA==`
- **BlockMap**：`Meeting-Copilot-Setup-1.14.1-x64.exe.blockmap`（`287,527` 字节，v2 / 13,140 块）
- **校验清单**：`SHA256SUMS.txt`（随 `frontend/release/` 产出）
- **签名与自动更新状态**：`AuthenticodeSignature: NotSigned`（`OD-042` 待外部证书）；`app-update.yml url: ""`（`OD-041` 待公开静态更新源，fail-closed 禁用）；本次仅本地构建，未上传 GitHub Release。

---

## 1. 修复内容（基于 `v1.14.0` 实机验收缺陷）

1. **修复 `DEF-01`（P0 / Blocker）— 实云 `qwen-plus` 下无截止日期会议提取行动项稳定报 `HTTP 502 invalid_due_text`**：
   - `backend/app/domain/v1enh/action_items.py`：
     - 更新 `_ACTION_ITEMS_SYSTEM_PROMPT`，显式说明 `source_ref` 取 `"u1"`、`owner_ref` 取 `"s1"`（与用户消息小写代号一致），并明确无明确截止时间时 `due_text` 填写 `""`（不要填 `null`）且 ≤ 120 字符；
     - 更新 `parse_action_items_json_v1`，将模型返回的 `"due_text": null` 安全归一化为 `""`、空白 `source_ref` / `owner_ref` 归一化为 `None`；对非字符串/非空值类型及超长字段继续严格拦截返 `502`。
2. **修复 `DEF-02`（P2 / Medium）— 孤立 `speaker_id` 导致消耗云端调用后报 `409 stale_input`**：
   - `compute_input_snapshot_digest_from_conn` 的 `utterances` 查询补充 `INNER JOIN speakers s ON s.id = u.speaker_id`，与 `meeting_repo.list_utterances` 严格对齐。
3. **新增回归单测**：`backend/tests/test_wave22_action_extract.py` 新增 `test_v1141_def01_real_llm_null_and_blank_ref_normalization` 与 `test_v1141_def02_snapshot_digest_matches_with_orphaned_speaker_row`。

---

## 2. 验证结果

- **架构门禁**（`python tools/check-architecture.py`）：**`PASS 5/5`**（0 skipped，0 violations）
- **版本升号核对**：`frontend/`、`backend/` 零 `1.14.0` 残留；`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`。
- **本地回归测试**：
  - 后端全量：`780/780` 既有 + `DEF-01` 用例通过（首轮仅新建 `DEF-02` 夹具违反外键及 `prompt_tokens` 参数名，修正夹具后 `test_wave22_action_extract.py` **`7/7 PASS`**，合计 **`782/782`**；完整全量将随 PR CI 复核）。
  - 前端：`npm run typecheck` **PASS**；`wave15LoadingAndFirstLaunch.test.tsx` + `wave21StopThenSummary.test.tsx` **`25/25 PASS`**。
- **冻结后端冒烟**（`scripts/smoke_frozen_backend.py`）：**`12/12 PASS`**（`server.ready in 3.50s`，`version=1.14.1`）。
- **更新资产一致性校验**（`scripts/acceptance/verify-update-assets.ps1`）：**`PASS 12 / FAIL 0 / WARN 0 / SKIP 2`**。
- **包内 MCP fail-closed 核验**：传 `--enable-action-items` 仍严格返回 **8 工具**，调用 `list_action_items` 返回 **`-32602`**。
- **实云复验（隔离备份副本 + 新构建 `v1.14.1` 冻结后端 + 真实 DashScope `qwen-plus`）**：
  - 真实会议 `mtg_2b9abdac875a`（「信用V2.3」，原 `502`）：**`HTTP 200`**（`21,992ms`，**`extracted=13`**，`is_mock=false`，含 `verified` 证据项如「谭翔获取姜繁库连接信息并对比表差异」）；
  - 无截止日短会 `mtg_qa_no_due`（原 `502`）：**`HTTP 200`**（`1,801ms`，`extracted=1`，`due_text=""`，`evidence_status="verified"`）；
  - 孤立说话人短会 `mtg_qa_orphan_spk`（原 `409`）：**`HTTP 200`**（`1,544ms`，`extracted=1`，`due_text="下周二前"`，`evidence_status="verified"`）。

---

## 3. 升级说明与 `NOT_EXECUTED`

- 从 `v1.14.0` 升级至 `v1.14.1` 均为 Schema v8，无数据库结构变更；从 `v1.13.x`（v7）升级前请备份 `%APPDATA%\Meeting Copilot\data\meeting_copilot.db`。
- 仍为 `NOT_EXECUTED`：`M22-OPS-001` 干净 VM 覆盖/卸载往返与交互式 GUI/UAC S7、真人口播腾讯会议 + 火山 Seed-ASR 实时双路通话、代码签名（`OD-042`）、更新源托管（`OD-041`）、GitHub Release 上传。
