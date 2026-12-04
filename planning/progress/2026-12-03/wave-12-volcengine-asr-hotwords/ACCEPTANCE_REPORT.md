# Wave 12 验收报告（火山引擎豆包大模型流式 ASR 接入与会话动态热词闭环）

- **日期**：2026-12-03
- **专题分支**：`feat/wave-12-volcengine-asr-and-hotwords`
- **上位裁决与契约**：
  - [16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md](../../../../docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md)
  - [CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md](../../../ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md)
  - [01-Local-Core-Contract-v0.1.md](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)
  - [03-Realtime-Audio-ASR-Contract-v0.1.md](../../../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md)

---

## 1. 交付范围与实现摘要

| Issue | 角色 | 核心交付 |
|---|---|---|
| `M12-BE-001` | Backend | 新增 `backend/app/providers/volcengine_asr.py`（对接火山引擎豆包 `Seed-ASR` WebSocket v3 4 字节二进制协议、支持 `seedasr_twopass` 双向流式二遍精修 / `seedasr_streaming` / `bigmodel_twopass` 三档、`corpus.context` 动态热词注入、`words` 逐字时间戳锚定本地 45s 内存音频时间轴、30s 断线重连环形缓冲与统一 `NetworkPolicy` 代理）；同步扩展 `settings_repo.py`、`registry.py`、`secrets.py` 与 `network_diagnostics.py` |
| `M12-BE-002` | Backend | 升级 `v1enh/glossary.py`、`v1enh/service.py` 与 `realtime/service.py`：当 `hotwords_enabled=true` 时开会自动按优先级聚合「启用术语表 + 当前会议标题 + 关联启用知识库文档名与章节标题路径核心词」（去重上限 `100` 词，**严禁读取或外发 `kb_chunks.content` 文档正文**）；修复 `dashscope_asr.py` 定制热词 `speech-biasing` `vocabulary_id` 内存缓存透传（异常无损降级不阻断会议）并新增开放百炼 `qwen3-asr-flash-realtime`（`/api-ws/v1/realtime`）；修复 `tencent_asr.py` 内联 `hotword_list` 签名与 `NetworkPolicy` 代理 |
| `M12-FE-001` | Frontend | `SettingsPage.tsx` 新增「火山豆包大模型 ASR（高精度推荐）」快捷卡片及高级混搭模式配置表单（`APP ID` + 三档引擎选择 + DPAPI `Access Token` 加密同步）、阿里云百炼新增 `qwen3-asr-flash-realtime` 选项、更新热词隐私说明文案；`settingsStore.ts` 补齐生产态火山 `APP ID` 开会前置拦截；`MeetingPage.tsx` 实时链路状态条新增 `火山豆包` 遥测标签 |
| `M12-QA-001` | QA | 新增 `e2e/test_wave12_volcengine_asr_and_hotwords_smoke.py`（真实本地 Python 子进程 + 真实环回火山 v3 二进制 WS 桩与千问 Realtime WS 桩，报文级断言三级动态热词透传且零知识库正文泄露、零明文密钥与零音频残留）；扩展 `scripts/smoke_frozen_backend.py` 并完成 PyInstaller `--onedir` 冻结 `.exe` 重打包与真冒烟 |

---

## 2. 质量门禁与真实运行结果

| 检查项 | 精确命令 | 真实结果 |
|---|---|---|
| 静态架构门禁 | `python tools/check-architecture.py` | **PASSED**：5/5 规则，0 skipped，0 违规 |
| 门禁自身正反例单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | **PASSED**：10/10 OK |
| 后端全量测试 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **269 passed**（含新增 `test_volcengine_asr.py` 与 `test_asr_hotwords_and_qwen3.py` 共 11 项专项测试，含安全加固回归） |
| 跨进程契约冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q -rs` | **26 passed, 0 skipped**（含新增 `test_wave12_volcengine_asr_and_hotwords_smoke.py`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASSED**（renderer + electron 双 `tsconfig` 0 error） |
| 前端单元测试 | `npm --prefix frontend test` | **41 files / 183 passed**（含新增 `wave12AsrProvidersUx.test.tsx`） |
| 前端生产构建 | `npm --prefix frontend run build` | **PASSED**（Vite + Electron `tsc` 编译成功） |
| PyInstaller 冻结后端冒烟 | `scripts/smoke_frozen_backend.py backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe` | **PASSED**：10/10 检查全部通过（`server.ready` `3.27s`、`wasapi`、`sherpa_onnx`、`.docx`、`.pdf`、`.xlsx` 多块复写表头、火山 `Seed-ASR` 与百炼 `Qwen3-Realtime` 配置读写纠偏），零新增第三方二进制依赖 |

---

## 2.5 提交前 Senior Code Review 安全加固记录

提 PR 前自审发现并修复 2 项高优先级安全边界问题（均已补充单测并全量复跑通过）：
1. **WS 端点环境变量劫持防护（Fail-Closed）**：`MC_VOLCENGINE_ASR_WS_URL`、`MC_DASHSCOPE_REALTIME_ASR_WS_URL`、`MC_DASHSCOPE_ASR_WS_URL` 现强制要求仅在非 `production` 模式且目标 host 为环回地址（`is_loopback_host`）时生效；`production` 模式或任意非环回地址均 fail-closed 忽略并回落官方固定 `wss://` 端点，防止凭证（`X-Api-Access-Key` / `Authorization`）被环境变量劫持至外部主机。
2. **腾讯云 ASR 探活网络隔离与代理一致性**：`TencentASRProvider.test_connectivity()` 现强制 `trust_env=False`（不意外继承宿主机环境变量代理）并在未注入测试 transport 时走统一 `self._network_policy`（`iter_attempts` / `httpx_proxy` / `map_httpx_exception`），与推流链路保持一致的代理与错误分类策略。

---

## 3. Anti-Fake 边界声明（Mock vs Real）

- **真实运行与已验证部分**：
  - 真实 Python 子进程（`127.0.0.1` 随机端口 + `X-MC-Token` 鉴权）与真实 Windows PyInstaller `--onedir` 冻结 `meeting-copilot-backend.exe`；
  - 真实 TCP/WebSocket 二进制帧（火山 v3 4 字节帧头 + Gzip JSON/PCM + 负包收尾）与百炼 `/api-ws/v1/realtime` `session.update` + Base64 PCM 流式收发；
  - 真实 `soxr` 音频重采样、SQLite Schema v6（零迁移）、LanceDB + `jieba` 混合检索、Windows `wasapi` 设备探测及本地 `sherpa_onnx`（`pyannote + CAM++`）模型加载共存；
  - 报文级抓包断言：确认 `corpus.context` / `corpus.text` 包含启用术语表词、会议标题词与关联知识库标题/章节词，且**绝不包含知识库文档正文句子**；`MC_DATA_DIR` 全盘扫描确认 **0 明文密钥、0 `.wav/.pcm` 原始录音残留**。
- **未在自动化测试中执行的部分（如实披露，严禁冒充真机云端联调）**：
  - **真实火山引擎远端云 API Key（`openspeech.bytedance.com`）与真实百炼 `qwen3-asr-flash-realtime` 远端计费连接**：当前本机未注入用户的真实火山引擎 `APP ID` / `Access Token`，自动化套件使用本地环回协议兼容测试服务端验证完整二进制与 JSON 协议栈，标记为 `PENDING_USER_KEY_LIVE_CHECK`（用户合入或在桌面端填入火山控制台凭证点击「测试 ASR 连接」即可一键真机核验）；
  - 本轮按授权边界未合入 `develop`、未构建最终 NSIS 安装包发版 `main`。
