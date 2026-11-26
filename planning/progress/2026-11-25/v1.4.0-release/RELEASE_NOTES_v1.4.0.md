# Meeting Copilot（会议需求评审助手）v1.4.0 发布说明

- **发布版本**：`v1.4.0`（Wave 10 本地多人声纹分离 + 跨电脑网络策略版本）
- **发布日期**：2026-11-26
- **发布分支**：`main`（由 release 分支经 PR 合入）
- **GitHub Release**：<https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.4.0>
- **基线演进**：在 `v1.3.0` 之上合入 **PR `#67`**（网络策略）与 **PR `#72`**（Wave 10 本地多人声纹分离）。分别依据 [网络策略 CCR-003](../../../ccr/CCR-003-local-network-policy-and-proxy.md) / [14 号网络裁决](../../../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md) 与 [声纹分离 CCR-003](../../../ccr/CCR-003-remote-speaker-diarization-and-scripted-prompt.md) / [14 号声纹裁决](../../../../docs/01-prd/14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md) 实施。V1 产品范围不变：仍不接入腾讯会议官方 API，不保存原始会议录音。

---

## 1. v1.4.0 核心升级亮点

### 🎙️ 本地 CAM++ 声纹分离：远端 `A → B → A` 不再混为“他人”（PR `#72`）
- **本地 CPU 实时分离**：百炼实时 ASR 返回字级时间戳，本地 `pyannote-segmentation-3.0.onnx` 检测句内换人，达摩院中文 CAM++ 提取 192 维声纹；不增加云端 API 费用，不引入 PyTorch/CUDA。
- **45 秒有界内存时间轴**：仅保留最近 45 秒 16kHz/16bit/mono PCM（约 1.44 MB），暂停/停止立即清空；SQLite 只保存 L2 归一化声纹向量，绝不在磁盘保留原始 `.wav/.pcm`。
- **双阈值在线聚类与短句防漂移**：长句自动匹配跨会议持久角色或新建 `他人 1 / 他人 2`；`<1.0s` 的“对”“是吧？”等短回应禁止新建假角色、禁止污染声纹均值，使用问答轮次启发式归属并标记低置信度。
- **声纹持久化与一键清理**：将 `他人 1` 改名为真实姓名后自动升级为跨会议角色；设置页支持单个删除声纹与一键清空全部本地声纹。
- **转写纠偏与剧本化解释**：转写气泡支持低置信提示、单句改归属、新建/切换参会人；多说话人语义段按 `[角色]：内容` 剧本格式送入解释与纪要，Prompt 先区分提问方、解答方与未决争议。
- **隐私状态透明**：会议页实时显示 `声纹分离: CAM++ / 已关闭 / 模型未就绪`；模型缺失时优雅回退单角色 `spk_other`，不阻断主转写。

### 🌐 模型配置跨电脑可迁移，网络配置严格本机化（PR `#67`）
- **导出继续保留模型配置**：`base_url`、profile ID 与可选加密 API Key 不变；新增边界确保 `network`、代理地址、代理用户名、NO_PROXY 与代理密码永远不进入导出包。
- **导入保留目标电脑环境**：导入只覆盖模型/解释参数与麦克风开关，保留目标电脑音频设备 ID、完整 network 策略和代理密码。
- **本机网络模式**：设置页新增「网络」，支持 `auto`（直连优先）、`direct`、`system`（Windows 系统代理/PAC）与 `custom`（HTTP/HTTPS/SOCKS）。

### 🔐 代理凭据与 Electron/Python 边界（PR `#67`）
- 代理密码只经 Electron `safeStorage`（Windows DPAPI）加密保存，运行期仅同步至 Python 内存；不写 SQLite、日志、诊断响应或导出包。
- Electron 启动 Python 时显式剔除继承的 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`（含小写），防止目标电脑环境代理漂移。
- Windows 系统代理由 Electron `session.resolveProxy` 解析；修改系统代理后可在设置页重启本地引擎生效。

### 🧭 统一 NetworkPolicy 与可操作错误码（PR `#67`）
- LLM、Embedding、DashScope ASR WebSocket 共用同一套网络策略，不再各自硬编码 `trust_env=True` / `proxy=True`。
- `auto` 仅对 DNS/连接/TLS 网络失败回退系统代理；`401/403`、业务 HTTP 错误与超时不重试。
- 新增并区分 `NETWORK_DNS_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_TLS_FAILED`、`PROVIDER_TIMEOUT`、`PROVIDER_AUTH_FAILED`；`PROVIDER_UNREACHABLE` 仅作兜底。
- 新增 `POST /api/v1/network/diagnose` 与设置页「网络诊断」，分别展示 DNS、TCP、HTTPS `/models`、DashScope ASR WebSocket 与代理路径结果。

---

## 2. 安装与校验

本地构建产物：

```text
frontend/release/Meeting-Copilot-Setup-1.4.0-x64.exe
Size: 241.18 MB
SHA256: 78B6AC97CD6533B3F61EB2F9E274F305AB5C81F673ED0256545A5F562804DAD7
```

校验：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.4.0-x64.exe -Algorithm SHA256
```

> 本安装包已包含 Wave 10 声纹分离与网络策略全部改动；未配置 Authenticode 签名，Windows SmartScreen 可能提示“更多信息 → 仍要运行”。

---

## 3. 发布前验证记录（Mock vs Real 边界明确标注）

| 验证维度 | 边界类型 | 结果 | 实证 |
| :--- | :--- | :--- | :--- |
| **架构门禁** | Static AST | **PASS（5/5，0 违规）** | `python tools/check-architecture.py` |
| **后端全量测试** | Unit / MockTransport / Fake WS / Fake Diarization | **PASS（237 / 237）** | `pytest backend/tests -q` |
| **跨进程契约冒烟** | Real Subprocess（Mock/Replay ASR） | **PASS（23 / 23）** | `pytest e2e -q` |
| **前端全量测试** | Vitest + Production Bundle | **PASS（40 files / 179 tests）** | `npm --prefix frontend test`；`typecheck` 与 `build` 均通过 |
| **PR #72 CI** | GitHub Actions Full Matrix | **PASS（7/7）** | Wave 10 合并前 PR head 全绿 |
| **冻结后端真冒烟** | Real PyInstaller Executable | **PASS** | `scripts/build-win-installer.ps1` + `smoke_frozen_backend.py`：health、WASAPI 设备、`.docx` 解析、LanceDB 搜索均通过 |
| **真实本地 ONNX 声纹** | Real Pyannote + CAM++（公开中文四人样本） | **PASS** | 4.92s `A→B→A`：`1→2→1`；10.36s：`0→1→0`；同人余弦 `0.776215`，异人 `0.205079/0.185008`；CPU 分段约 `52.7ms/381.3ms` |
| **Windows NSIS 打包** | Real electron-builder x64 | **PASS** | 生成 `Meeting-Copilot-Setup-1.4.0-x64.exe`，241.18 MB，SHA256 `78B6AC97...804DAD7` |
| **真实 DashScope 网络** | Real Windows + DashScope Key | **PASS（direct/auto/system/custom）** | LLM `/models`、Embedding `/models`、DashScope ASR WebSocket 全部真实连通；死环境代理污染下 direct/auto 仍成功 |
| **真实错误映射** | Real DNS / Proxy / Timeout / HTTP 401 | **PASS** | 分别命中 `NETWORK_DNS_FAILED` / `NETWORK_PROXY_FAILED` / `PROVIDER_TIMEOUT` / `PROVIDER_AUTH_FAILED` |
| **双路音频回归** | Unit / Fake WASAPI | **PASS** | Wave 10 未修改 `audio_wasapi.py` 采集生命周期；后端全量测试通过 |

真实网络与导入导出证据：

- `planning/progress/2026-11-25/network-policy/ACCEPTANCE_REPORT.md`
- `planning/progress/2026-11-25/network-policy/real-network-evidence.json`
- `planning/progress/2026-11-25/network-policy/real-network-proxy-evidence.json`
- `planning/progress/2026-11-25/network-policy/real-network-error-evidence.json`

Wave 10 声纹分离与全量门禁证据：

- `planning/progress/2026-11-26/wave-10-speaker-diarization/ACCEPTANCE_REPORT.md`
- `planning/progress/2026-11-26/wave-10-speaker-diarization/08-real-onnx-verification.log`

### Mock / Real 边界

- 自动化测试使用 Mock/Fake ASR、Fake Diarization Provider 或 Mock Audio，不代表真实百炼 Key 与真实腾讯会议多人真机联调。
- 真实部分为公开中文四人样本上的真实 Pyannote + CAM++ ONNX CPU 推理，以及真实冻结后端冒烟。
- 真实百炼/腾讯会议多人真机验收仍需按 `WAVE_10_PLAN` 在人工 CTO 环境执行。
