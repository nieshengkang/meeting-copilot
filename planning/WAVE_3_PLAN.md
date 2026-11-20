# Wave 3 研发计划（对应里程碑 M3：双路音频采集、实时转写与模拟回放）

- **状态**：`PLANNING_REVIEW`（等待人工 CTO 批准本规划 PR 及启动开发）
- **目标**：交付完整的**实时音频采集 → 重采样 16kHz/16bit/mono 40ms PCM → 双路独立 ASR（腾讯云 WS + Mock/回放）→ 实时转写面板与音量条**闭环，让应用真正能“听懂声音并实时出字幕”，同时支持上传本地 `.wav`/剧本文件零费用模拟整场会议，为 Wave 4（M4 语义分段 + RAG 人话解释 MVP）铺平输入流。

---

## 1. 前置风险 `OD-001` 核验结果（全部关闭，零阻断）

2026-11-20 在本机 Windows 11 + `Python 3.13.14` 实测二进制 wheel 干跑：
- `pyaudiowpatch-0.2.12.9-cp313-cp313-win_amd64.whl` → **EXIT=0**（在 `pyproject.toml` 中加 `sys_platform == "win32"` 平台标记，确保 Linux CI 无影响）；
- `soxr-1.1.0-cp312-abi3-win_amd64.whl` → **EXIT=0**（跨 Windows/Linux 通用原生重采样 wheel）。
- 结论：**`OD-001` 至此 100% 彻底关闭**，全项目无 Python 版本阻塞项。

---

## 2. 本波做什么 / 明确不做什么

### 本波承诺范围（In Scope）
1. **后端实时音频与 ASR 引擎（`M3-BE-001`）**：
   - 严格实现 [03-Realtime-Audio-ASR-Contract-v0.1.md](../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md)；
   - `soxr` + `numpy` 统一重采样引擎（任意采样率/声道 → `16kHz / 16bit / mono PCM`，40ms 固定帧 + RMS 音量计算）；
   - Windows WASAPI 双路采集器（`pyaudiowpatch` 延迟按需导入，Loopback=他人 / Mic=我，设备枚举 `GET /api/v1/audio/devices`，断线/占用重试 3 次，连续 60 秒静音告警，默认不落原始音频）；
   - 双路独立 `ASRSession` 抽象 + 30 秒有界环形断线重连缓冲 + 腾讯云实时语音识别 WS v2 协议签名客户端（含 `app_id` 支持）+ Mock / `.wav` / `.json` 回放 ASR Provider；
   - 回声文本去重（以 `mic`「我」为准去重 `loopback` 高度相似句）；
   - SQLite Schema v3（`meetings` / `speakers` / `utterances`）持久化 + 会议转写查询与说话人改名接口；
   - `POST /api/v1/meetings/replay` 音频文件/剧本模拟会议接口 + `/ws/events` 推送 `status`、`transcript.partial`、`transcript.final`；
   - 顺手关闭 Wave 2 Reviewer 备忘：将 `KBService` 的重解析/分词通过 `asyncio.to_thread` 下沉，确保与实时音频共享进程时不阻塞事件循环。
2. **前端实时转写面板、设备选择与音频模拟入口（`M3-FE-001`）**：
   - 升级主窗口「会议实时」页（替换 M1 控制占位壳，采用 PRD §6 三栏骨架：左侧完整实时转写面板 + 中栏 M4 解释占位 + 右栏 M4 追问占位）：
     - 顶部控制条：监听状态灯 + 实时计时器 `00:00:00`、双路动态音量条（`🔊 他人` + `🎤 我`）、会议主题输入、关联知识库快捷多选、`[开始/暂停/结束]` 按钮、麦克风快捷开关；
     - 首次点击「开始监听」弹出**合规与隐私提示确认框**（明示默认不保存原始音频，仅本机留存确认标记）；
     - 实时转写时间流：`[00:03:21] 说话人：内容`，灰色可变 `partial` + 黑色固定 `final`；点击说话人名字支持改名；用户手动上滑自动暂停滚动并显示「回到最新」浮钮；
     - **模拟会议调试入口**：支持上传 `.wav` 或 `.json` 剧本直接回放驱动转写流，醒目展示 `MockModeBadge`；
     - 60 秒静音提醒横幅 & 设备不可用错误提示；
   - 设置页升级：音频分组从 `GET /api/v1/audio/devices` 下拉加载真实输出/麦克风设备列表；腾讯云 ASR 分组补充非敏感 `AppID` 字段。
3. **跨进程实时转写冒烟与 M2 守卫收紧（`M3-QA-001`）**：
   - 移除 `e2e/test_m2_kb_smoke.py` 的 404 自动 skip 分支（M2 已合入，以后路由缺失必须立刻红灯报错）；
   - 新增 `e2e/test_m3_realtime_smoke.py`：拉起真实 Python 后端子进程，动态构造真实 48kHz 立体声 `.wav` 文件与含回声重复句的 `.json` 剧本，端到端实测：
     - `GET /api/v1/audio/devices` 与 401 鉴权；
     - `POST /api/v1/meetings/replay` 上传 48kHz 立体声 WAV → 验证 `soxr` 重采样帧数正确 → WS 实时收到 `status`（含音量与 `listening`）、`transcript.partial`、`transcript.final`（`is_mock=true`）；
     - 回声去重（`mic` 与 `loopback` 同句只保留 `mic`「我」）；
     - 结束后通过 `GET /api/v1/meetings/{id}/utterances` 校验 SQLite 持久化一致、通过 `PATCH /api/v1/speakers/{id}` 校验改名持久化，并确认 `MC_DATA_DIR` 下零原始音频残留。

### 本波明确不做（Out of Scope）
- 不做语义分段器、RAG 四块流式解释、追问与置顶悬浮窗（归 Wave 4 / M4 MVP）；
- 不做远端多人声纹聚类（CAM++ / 3D-Speaker）与术语热词同步（归 Wave 5 / M5 P1）；
- 不做会后一键纪要与历史会议全文检索页（归 Wave 5 / M5）；
- 不做 FunASR 本地离线模型（归 M6 P2）。

---

## 3. 并行协作与文件所有权防冲突

三个任务严格分目录，**零文件写冲突**：

| Issue | 角色 | 允许目录 | 禁止目录 | 依赖关系 |
|---|---|---|---|---|
| [M3-BE-001](issues/wave-3/M3-BE-001.md) | Backend | `backend/**` | `frontend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 03（随本规划 PR 生效） |
| [M3-FE-001](issues/wave-3/M3-FE-001.md) | Frontend | `frontend/**` | `backend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 03（可与 BE 并行） |
| [M3-QA-001](issues/wave-3/M3-QA-001.md) | QA | `tools/**`, `e2e/**`, `.github/workflows/ci.yml` | `backend/app/**`, `frontend/src/**` | M2 去 skip 可立即验证；M3 跨进程冒烟在 BE 合入后全量跑通 |

## 4. 验收与合并策略
- 沿用 Wave 1 / Wave 2 节奏：3 个独立 Worktree 并发实现 → 独立只读 Reviewer 跨 PR 审查 → 按 **`M3-QA-001` → `M3-BE-001` → `M3-FE-001`** 顺序经新版全绿 CI 合入 `develop` → `W3` 本机 Windows 实测（含枚举你本机真实 Windows WASAPI 扬声器/麦克风设备 + 真实 `.wav` 重采样回放流测试）并归档至 `planning/progress/`。
