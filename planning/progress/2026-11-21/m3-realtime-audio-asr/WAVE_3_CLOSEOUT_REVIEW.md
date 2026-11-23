# Wave 3（M3 实时音频采集、转写与模拟回放）收尾集成审查报告

- **审查日期**：2026-11-21
- **审查对象**：`develop` HEAD `c7a2721`（已按序合入 PR `#11` / `#13` / `#12`）
- **审查结论**：**Wave 3 全部 3 项任务达成 DoD，全量 Linux CI 与 Windows 本机跨进程复测（含真实 Windows 11 `Realtek(R) Audio` WASAPI Loopback 与麦克风阵列枚举、`soxr` 48kHz→16kHz 重采样、WS 实时字幕与回声去重）全部通过；允许收口，不自动启动 Wave 4、不发布 `main`**

---

## 1. 已合入 PR 与提交核对

| Issue | PR | Merge Commit | 角色与范围 | 审查与质量结论 |
|---|---|---|---|---|
| `M3-QA-001` | `#11` | `7f12cef` | QA（`e2e/`, `ci.yml`） | 0 Blocking / 0 High；移除 M2 冒烟 404 skip 护栏，新增 M3 实时音频/WS 转写跨进程冒烟套件 |
| `M3-BE-001` | `#13` | `2e2f589` | Backend（`backend/**`） | 0 Blocking / 0 High；`soxr` 40ms 重采样、`pyaudiowpatch` WASAPI 双路采集、腾讯云 WS v2 HMAC-SHA1、30s 断线缓冲、回声去重、SQLite v3、`.wav`/`.json` 回放及 M2 `KBService` `asyncio.to_thread` 下沉全部落地 |
| `M3-FE-001` | `#12` | `c7a2721` | Frontend（`frontend/**`） | 0 Blocking / 0 High；三栏实时会议页、双路音量条、首次监听合规弹窗、灰字/黑字转写流与说话人行内改名、模拟会议上传、设置页真实设备下拉与腾讯云 `AppID` 全部落地 |

---

## 2. 自动化验证证据（精确命令与结果）

### 2.1 GitHub Actions `develop` Push 全量验收 CI（Linux）
- **Run**：https://github.com/nieshengkang/meeting-copilot/actions/runs/44865933248（HEAD `c7a2721`）
- **结果**：**6/6 全部 SUCCESS**：
  - `inventory`: **success** (4s)
  - `architecture-gate`: **success** (6s)
  - `governance-check`: **success** (5s)
  - `frontend`: **success** (32s)
  - `backend`: **success** (48s)
  - `contract-smoke`: **success** (42s — 真实运行 M1+M2+M3 共 14 项跨进程冒烟，0 skipped)

### 2.2 本机 Windows 11 全量复测（`Python 3.13.14` / `Node v22.23.2`）
1. **架构门禁正反例测试**：`python -m unittest discover -s tools -p "test_*.py" -v`
   - **PASS**：`Ran 10 tests in 1.187s — OK`
2. **静态架构红线全仓扫描**：`python tools/check-architecture.py`
   - **PASS**：5 条规则全执行，**0 skipped，0 violations**（`NO_WILDCARD_BIND` 44 文件、`NO_CROSS_DOMAIN_IMPORT` 12 文件、`NO_API_DIRECT_SQLITE` 9 文件、`NO_PROVIDER_IMPORT_API` 8 文件、`NO_RENDERER_NODE_IMPORT` 28 文件）
3. **后端单测与集成测试**：`.\backend\.venv\Scripts\pytest.exe backend/tests -q`
   - **PASS**：**`139 passed, 1 warning in 16.06s`**（原 109 条 M1+M2 + 新增 30 条 M3）
4. **跨进程契约冒烟测试（M1 + M2 + M3 全量）**：`.\backend\.venv\Scripts\pytest.exe e2e/ -v`
   - **PASS**：**`14 passed in 19.34s`**（M1 5/5 + M2 5/5 + M3 4/4 全部真实子进程执行，0 skipped）
5. **前端类型检查、单测与构建**：`npm run typecheck` + `npm test` + `npm run build`
   - **PASS**：TS 零错误、Vitest **`61/61 passed`**（12 文件，原 45 + 新增 16）、Vite 渲染层 + Electron 主进程编译通过
6. **编译后 Electron `BackendManager` ↔ 真实 Python 后端 + Windows 11 真实 WASAPI 硬件声卡实测**：
   - 调用 `GET /api/v1/audio/devices`（`Origin: null` + `X-MC-Token`）：
     - 返回 `200`，**`backend=wasapi`，`is_mock=false`**，枚举到 `outputs=3`、`inputs=3`；
     - 默认输出 Loopback 设备：`跟随系统默认输出设备 (Realtek HD Audio 2nd output (Realtek(R) Audio) [Loopback])`（`48000Hz, 2ch, is_loopback=true`）；
     - 默认麦克风输入设备：`跟随系统默认麦克风 (麦克风 (Realtek(R) Audio))`（`48000Hz, 2ch, is_loopback=false`）；
   - 调用 `POST /api/v1/meetings/replay` 发起模拟回放并通过 `GET /api/v1/meetings/{id}/utterances` 校验 SQLite v3 持久化返回 `200 count=1`；退出清理干净，零原始音频文件残留。

---

## 3. Anti-Fake 诚实边界与未验收项

| 类别 | 当前状态 | 说明 |
|---|---|---|
| Windows WASAPI 硬件声卡枚举（`Realtek(R) Audio` Loopback & Mic） | **已真机实测通过** | `backend=wasapi, is_mock=false` |
| `soxr` 48kHz 立体声→16kHz 单声道 40ms PCM 重采样、回声去重、30s 环形缓冲 | **已实测通过** | Linux CI + Windows 本机双重验证 |
| 腾讯云实时语音识别 WS v2 真实付费云端长连接 + 腾讯会议实景收音 | **NOT_EXECUTED** | 需人工在设置页填入真实腾讯云 `AppId/SecretId/SecretKey` 后实测 |
| Electron 桌面窗口实时转写面板 / 合规弹窗 / 模拟回放上传目视点按 | **待人工本机点按体验** | 主目录 `develop` 已构建就绪，可随时执行 `npm run start` 体验 |

## 4. 遗留风险与后续建议（面向 Wave 4 / M4 MVP）

1. **Wave 3 Reviewer 记录的 2 项前端微调建议（将在 Wave 4 顺手收口）**：
   - `MeetingPage.tsx` 顶部控制栏在接入 M4 RAG 解释流时开放关联知识库快捷多选器（契约与 Store 层 `kb_ids` 已就绪）；
   - `MeetingPage.tsx` 页面刷新重连时按 `hydratedMeetingId` 判断是否补拉历史 `utterances`，防止首帧 WS `status` 先到时跳过历史字幕恢复。
2. **下一里程碑（Wave 4 / M4 人话解释 MVP）**：M1 骨架 + M2 知识库 + M3 实时转写三大底座已全部合流，Wave 4 即可把「转写流 → 语义分段器 → 知识库混合检索 → 四块流式人话解释 → PRD 出处点击高亮抽屉 → 会中追问 → 置顶悬浮窗」串成完整可用 MVP！
