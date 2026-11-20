# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `1.0`
- **UPDATED_AT**: `2026-11-20`
- **CURRENT_PHASE**: `W1_EXECUTION_READY`
- **CURRENT_STATUS**: `W0_PASSED_AWAITING_WAVE_1_APPROVAL`
- **VERIFIED_BASELINE**: `main / develop 初始基线（含 SSOT v1.0、10 号裁决、技术基线 v1.0、Local Core Contract v0.1、Wave 1 规划与 Issue 规格）；零业务代码`
- **NEXT_PHASE**: `等待人工 CTO 批准启动 Wave 1（M1 骨架：M1-BE-001 / M1-FE-001 / M1-QA-001）`
- **CURRENT_AUTHORIZATION**: `已批准立项、10 号前置裁决与 W0 基线校验；尚未授权启动 Wave 1 开发、修改 SSOT、合并业务 PR 或发布 main`

---

## 1. 当前结论与进行中事项

- `W0_BOOTSTRAP_VALIDATION` 已完成且**无阻断冲突**（详见 [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)）。
- **Wave 1（M1 骨架）** 已规划就绪，共 3 个可协作任务（详见 [WAVE_1_PLAN.md](planning/WAVE_1_PLAN.md)）：
  - `M1-BE-001`（READY）：Python FastAPI 本地服务骨架 + 127.0.0.1/Token 鉴权 + 设置/运行期内存密钥/连通性测试 + WS 通道 + Mock Provider；
  - `M1-FE-001`（READY，按 Contract 01 并行）：Electron 主进程 + Python 子进程生命周期管理 + `safeStorage` 密钥加密 + React 主窗口/设置页/会议壳；
  - `M1-QA-001`（READY，CI/门禁左移）：架构静态门禁脚本（`tools/check-architecture.py`）+ 契约冒烟测试骨架 + 接入真实 Python/Node CI 检查。

## 2. 当前阻断（Blockers）与待人工裁决

- **阻断**：无（0 Blocking）。
- **风险备忘（非阻断）**：开发机为 `Python 3.13.14`（PRD 原写 `3.11`），已在技术基线与 [OPEN_DECISIONS.md](planning/OPEN_DECISIONS.md) 登记，M1 无影响；M2/M3 引入 `lancedb`/`pyaudiowpatch`/`soxr` 前再核验 wheel。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：完成 W0 立项基线校验，详见 [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)。

## 4. 遗留风险与红线提醒

- 真实 Windows 声卡采集与真实腾讯云/LLM Key 连通性不在 Linux CI 覆盖范围内，须在本机真实环境单独验收并留痕；
- `develop` 用于研发集成，`main` 仅用于正式发布。
