# Meeting Copilot `v1.6.0` Release Notes

- **Version**: `v1.6.0`
- **Release Date**: `2026-12-04`
- **Release Branch**: `chore/v1.6.0-release`（基于 `develop` `2a9fa71` / Wave 12 PR `#82` `7fa2cea` + 火山新版 `X-Api-Key` 热修 PR `#83` `2a9fa71`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.6.0-x64.exe`
- **Installer Size**: `258.35 MB`
- **Installer SHA256**: `DBA4547A9769B2F65C8704B29EDE15C40DC9F6ACEFE828D8EE0A1FBF2B12D419`

---

## 1. 本版核心亮点（Wave 12：大模型实时 ASR 引擎升级与三级动态热词闭环）

1. **火山引擎豆包流式语音识别大模型（Seed-ASR 2.0）原生接入**（[CCR-005](../../../ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md) · [16 号增量裁决](../../../../docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md)）
   - 原生封装火山引擎 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async` WebSocket v3 四字节二进制帧协议，零额外第三方原生 SDK 体积。
   - 默认推荐 **豆包大模型 2.0 · 双向流式二遍精修（`seedasr_twopass`）**：边说边出流式字 + 句尾二遍高精度修正；同时提供 **2.0 纯流式极速模式（`seedasr_streaming`）** 与 **1.0 兼容档（`bigmodel_twopass`，`volc.bigasr.sauc.duration`）**。
   - **同时支持新版豆包语音控制台单密钥 `X-Api-Key` 鉴权（`APP ID` 留空即可）与旧版控制台 `APP ID + Access Token` 双字段鉴权**，并在 401/403 握手失败时直接透传服务端真实错误详情与 `LogID`。
   - 完整解析逐字毫秒时间戳（`words[]`）并锚定至本地 45s 内存音频时间轴，无缝复用本地 `sherpa-onnx`（`pyannote + CAM++`）多人声纹分离，**0 云端说话人分离额外费用**，保留 30s 断线重连环形缓冲与统一 `NetworkPolicy` 代理策略。
2. **三级动态热词自动聚合闭环（零知识库正文外发）**
   - 开启「启用业务术语与关联知识库热词增强」后，开会自动按优先级聚合 **① 启用术语表词条 → ② 当前会议标题核心词 → ③ 关联启用知识库文档名与章节标题路径核心词**（去重上限 `100` 词），**严格禁止读取或外发 `kb_chunks.content` 文档正文**。
3. **阿里云百炼 `qwen3-asr-flash-realtime` 开放 & 存量热词缺陷修复**
   - 阿里云百炼新增开放千问大模型实时识别 **`qwen3-asr-flash-realtime`**（`/api-ws/v1/realtime` + `corpus.text` 热词上下文），构成火山豆包 + 阿里千问双云大模型互备。
   - 修复百炼 `paraformer-realtime-v2` / `fun-asr-realtime` 热词漏传问题（支持 `speech-biasing` 词表 `vocabulary_id` 内存缓存透传，失败自动降级不阻断会议）；补齐腾讯云内联 `hotword_list` 签名与统一 `NetworkPolicy` 代理探活。
4. **前端配置体验与安全加固**
   - 设置页新增「火山豆包大模型 ASR（高精度推荐）」快捷切换卡与新版 `API Key` 引导说明，会议页实时链路状态条新增 `火山豆包` 遥测标识。
   - WS 调试端点覆盖环境变量在 `production` 与非环回地址下严格 fail-closed 禁用；零 SQLite Schema 迁移（保持 `SCHEMA_VERSION = 6`），零 Electron 导入/导出加密协议破坏。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.6.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.6.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.6.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.6.0-x64.exe` | `258.35 MB` | `DBA4547A9769B2F65C8704B29EDE15C40DC9F6ACEFE828D8EE0A1FBF2B12D419` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.5.0` → `1.6.0`
- `frontend/package-lock.json`：`1.5.0` → `1.6.0`
- `frontend/src/App.tsx`：IPC 不可用时的兜底显示版本 `'1.5.0'` → `'1.6.0'`

---

## 4. 全量门禁与构建实测基线（Version Bump 后实跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | 5/5 规则通过，0 skip，0 violation |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端单测 & 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **269 passed** |
| E2E 跨进程冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q -rs` | **26 passed, 0 skipped** |
| 前端类型检查 | `npm --prefix frontend run typecheck` | PASS（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test` | **41 files / 183 passed** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **10/10 PASS**（`server.ready 3.23s`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime` 配置持久化） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（生成 `Meeting-Copilot-Setup-1.6.0-x64.exe`，`258.35 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：Windows 本机真实构建 PyInstaller `--onedir` 独立后端（内含本地 Pyannote / CAM++ ONNX 声纹模型及多格式文档解析依赖），拉起真实 `meeting-copilot-backend.exe` 执行 10 项全量冒烟（`10/10 PASS`），并由 `electron-builder` 打包生成可安装 `Meeting-Copilot-Setup-1.6.0-x64.exe`；新版豆包语音控制台 `X-Api-Key` 鉴权已由人工 CTO 在真机桌面端完成真实云端联调验证。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：自动化测试中的 `269` 个后端单测、`26` 个跨进程 E2E 冒烟通过本地环回协议兼容 WebSocket 服务端验证完整二进制/JSON 报文栈（含零知识库正文泄露与零明文密钥/录音落盘扫描），前端 `183` 个 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
