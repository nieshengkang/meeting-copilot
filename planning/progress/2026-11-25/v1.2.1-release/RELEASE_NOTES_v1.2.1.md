# Meeting Copilot（会议需求评审助手）v1.2.1 补丁发布说明

- **发布版本**：`v1.2.1`（稳定度补丁版）
- **发布日期**：2026-11-25
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.2.0`（Wave 8 P0 交互重设计）之上合入 **PR `#60`**，修复异常退出或 Windows 进程强杀导致的历史僵尸会议无法删除问题；**零 API 契约 / SQLite Schema / WebSocket / 前端交互破坏**。

---

## 1. 本次修复内容

### 🛠️ 后端启动自动收口遗留的 `active` / `paused` 会议（PR `#60`）
- **根因**：在 Windows 上退出应用或后端进程异常中止时，若当时仍有未手动结束的会议，SQLite 中的会议记录会滞留为 `active` 或 `paused` 状态；重启后内存已无活跃会话，但 `DELETE /api/v1/meetings/{id}` 按契约拒绝删除活跃会议（`409 MEETING_ALREADY_ACTIVE`），导致这些历史记录在「历史纪要」页无法删除。
- **修复**：
  - 新增 `MeetingRepository.finalize_orphaned_meetings()`，在 FastAPI `lifespan` 启动阶段自动将上一进程遗留的 `active` / `paused` 会议原子收口为 `ended`，补齐 `ended_at`，并在 `duration_s <= 0` 时按该会议 `utterances.end_ms` 最大值自动回填录音时长（不足 1 秒且 > 0 记 1 秒）。
  - 保留「当前正在进行的会议不可删除（409）」契约规则不变，且不影响已正常结束的历史会议元数据。
  - 新增启动恢复回归测试 `backend/tests/test_meeting_startup_recovery.py`，覆盖无转写/有转写/<1s 遗留会议、已结束会议非干扰保护、遗留会议删除返回 `200` 及启动后新活跃会议删除仍返回 `409`。
- **用户体验**：保留 `tourVersion = 1.2.0`，已看过 `v1.2.0` 产品导览的用户升级本补丁版后不会重复弹出导览。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.2.1-x64.exe` 与 `SHA256SUMS.txt`（已安装旧版可直接覆盖升级，完整保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库、配置与历史会话数据）。
2. 建议核对 SHA-256 校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.2.1-x64.exe -Algorithm SHA256
   ```
3. **关于 Windows SmartScreen 未签名提示**：首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **架构静态门禁** | **PASS（5/5，0 违规）** | `python tools/check-architecture.py` 5/5 规则 0 违规 |
| **后端单测回归** | **PASS（193 / 193）** | `pytest backend/tests -q` 全绿（含新增启动恢复回归测试） |
| **前端单测 & 构建** | **PASS（162 / 162）** | `v1.2.1` 版本号同步，NSIS 打包 + 冻结后端 `smoke_frozen_backend.py` 真冒烟通过 |
| **CI 门禁** | **PASS** | PR `#60` GitHub Actions（`backend` / `contract-smoke` / `governance-check` / `architecture-gate`）全绿 |
