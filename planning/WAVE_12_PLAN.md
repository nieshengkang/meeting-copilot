# Wave 12 研发计划（v1.6.0：火山引擎豆包大模型流式 ASR 接入与会话动态热词全链路闭环）

- **状态**：`REVIEW`（2026-12-03 已完成 `M12-BE-001` / `M12-BE-002` / `M12-FE-001` / `M12-QA-001` 全套开发与自动化/冻结冒烟验证，待人工 CTO 审阅批准合入 `develop`）
- **基线版本**：`v1.5.0`（`develop` `1df87ab` / `main` 已同步发布 `v1.5.0`，40 个历史 Issue 全绿收口）
- **上位裁决**：[16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md](../docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md)（2026-12-03 人工 CTO 批准 `OD-011 ~ OD-014`）
- **契约变更单**：[CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md](ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md)（`APPROVED`）
- **核心目标**：以一线主流**火山引擎豆包大模型流式语音识别（`Seed-ASR` 双向流式二遍精修）**替换表现不佳的旧默认声学小模型，同步修复存量百炼/腾讯热词漏传缺陷、开放百炼 **`qwen3-asr-flash-realtime`** 构成双云大模型互备，并打通「启用术语表 + 会议标题 + 关联知识库标题/章节词 → 实时 ASR 上下文偏置」自动闭环，在不增加任何原生 C++ SDK 体积、不改变 SQLite Schema、不牺牲本地 CAM++ 跨会议声纹认人的前提下，显著提升中英混说、专业术语与多人嘈杂会议转写准确率。

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **火山引擎豆包大模型流式 ASR（`volcengine`）接入与网络诊断联动（后端 `M12-BE-001`）**
   - 新增 `VolcengineASRProvider` 与 `VolcengineRealtimeASRSession`（对接 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async` WebSocket v3 二进制帧协议，支持 `seedasr_twopass` 默认二遍精修、`seedasr_streaming` 纯流式与 `bigmodel_twopass` 1.0 资源包兼容三档）；
   - 实现开会前与设置页真实握手探测（严守 Wave 9 生产态零 Mock 静默降级）、30 秒断线重连有界环形缓冲、统一 `NetworkPolicy` 代理策略（直连优先 auto / 系统代理 / 自定义 HTTP & SOCKS 代理）；
   - 解析 `result.utterances[].words[]` 流内毫秒时间戳并锚定至本场 45s 内存音频时间轴，100% 无缝驱动本地 `sherpa-onnx`（`pyannote + CAM++`）句内 `A→B→A` 切分与跨会议声纹认人；
   - 扩展 `settings_repo.py`、`registry.py` 与 `network_diagnostics.py`，支持 `volcengine` 及百炼 `qwen3-asr-flash-realtime` 端点诊断。
2. **动态热词自动聚合闭环 + 百炼 `qwen3-asr-flash-realtime`/热词修复 + 腾讯热词补齐（后端 `M12-BE-002`）**
   - 升级 `V1EnhService.get_active_hotwords_for_asr` 与 `RealtimeService`：当 `hotwords_enabled=true` 时，自动按优先级聚合「启用术语表词条 + 当前会议标题词 + 关联启用知识库文档名与章节标题路径核心词」（去重上限 `100` 词，**严禁读取或外发 `kb_chunks.content` 正文**）；
   - 在 `dashscope_asr.py` 中新增 `qwen3-asr-flash-realtime`（`/api-ws/v1/realtime` + `session.update` `corpus.text` + 词级时间戳），并为 `paraformer-realtime-v2` / `fun-asr-realtime` 补齐 `speech-biasing` 定制词表 `vocabulary_id` 内存缓存透传（异常优雅降级不阻断会议）；
   - 在 `tencent_asr.py` 中补齐 `hotword_list` 内联热词签名参数与可选 `NetworkPolicy` 代理连接器。
3. **系统设置 ASR 服务商切换、预设引导与会议态展示升级（前端 `M12-FE-001`）**
   - 设置页「语音识别（ASR）」新增 **「火山引擎（豆包大模型流式 ASR · 推荐）」** 选项卡，提供 `APP ID` + `Access Token` 安全输入、三档模型/二遍精修下拉、火山控制台开通提示，以及阿里云百炼新增 `qwen3-asr-flash-realtime` 选项；
   - 保持 Electron `safeStorage` 双字段密钥保存与 PR `#50` 设置加密导出/导入零破坏兼容；更新会议页实时链路状态条与网络诊断文案。
4. **跨进程契约 E2E、PyInstaller 冻结冒烟与真实中英混说对比验收（QA `M12-QA-001`）**
   - 扩展 `e2e/` 跨进程契约冒烟：通过本地 Fake Volcengine v3 二进制 WS Server 与 Fake Qwen3 Realtime WS Server 端到端验证动态热词透传（断言不含 KB 正文）、二遍精修 `partial → final` 收敛及 `A→B→A` 声纹时间戳对齐；
   - 更新 `backend/meeting_copilot_backend.spec` 与 `scripts/smoke_frozen_backend.py`，验证冻结 `.exe` 新模块打包与 `sherpa-onnx` 无冲突共存；归档验收证据并明确披露 Mock vs Real 边界。

### Out of Scope

- 不引入 Microsoft Azure Speech SDK、科大讯飞云端 API 或本地离线 Whisper/FunASR 大模型；
- 不启用云端付费实时说话人盲分（继续由本地 `sherpa-onnx CAM++` 承担跨会议认人）；
- 不接入腾讯会议/飞书官方 API，不保存任何 `.wav` / `.pcm` 原始录音文件；
- 不改动 SQLite Schema（保持 `SCHEMA_VERSION = 6`），不新增第三方二进制 pip 依赖。

---

## 2. 任务拆分与模块所有权

| Issue | 角色 | 优先级 | 允许修改目录 / 文件 | 依赖 | 核心交付物 |
|---|---|---|---|---|---|
| [M12-BE-001](issues/wave-12/M12-BE-001.md) | Backend | P0 | `backend/app/providers/volcengine_asr.py`（新）, `backend/app/providers/registry.py`, `backend/app/providers/network_diagnostics.py`, `backend/app/storage/settings_repo.py`, `backend/app/api/schemas.py`, `backend/tests/test_volcengine_asr.py` | `CCR-005` 批准 | 火山豆包 v3 二进制流式 Provider、二遍精修/热词上下文/字级时间戳、配置纠偏、注册表与网络诊断接入及单测 |
| [M12-BE-002](issues/wave-12/M12-BE-002.md) | Backend | P0 | `backend/app/domain/v1enh/service.py`, `backend/app/domain/realtime/service.py`, `backend/app/providers/dashscope_asr.py`, `backend/app/providers/tencent_asr.py`, `backend/tests/test_asr_hotwords_and_qwen3.py` | `CCR-005` 批准（与 `M12-BE-001` 零生产文件冲突） | 术语表+会议标题+KB标题/章节词自动聚合（≤100词、禁发正文）、百炼 `qwen3-asr-flash-realtime` + `vocabulary_id` 缓存透传、腾讯内联热词与代理补齐 |
| [M12-FE-001](issues/wave-12/M12-FE-001.md) | Frontend | P0 | `frontend/src/**`, `frontend/tests/**` | `CCR-005` 批准（可与 BE 并行） | 火山豆包设置卡片与三档引擎选择、百炼 `qwen3-asr-flash-realtime` 选项、密钥同步与导入导出兼容、会议状态条服务商徽标与 Vitest 单测 |
| [M12-QA-001](issues/wave-12/M12-QA-001.md) | QA | P0 | `e2e/**`, `scripts/smoke_frozen_backend.py`, `backend/meeting_copilot_backend.spec`, `planning/progress/**` | `M12-BE-001` / `M12-BE-002` / `M12-FE-001` 完成 | Fake 火山 v3 & 千问 Realtime 跨进程 E2E（含热词隐私断言与声纹切分）、PyInstaller 冻结冒烟与对比验收归档 |

### 共享文件冲突控制与架构红线核对

- `WORK_STATE.md`、`planning/ISSUE_CATALOG.csv`、`planning/WAVE_12_PLAN.md` 由主控 AI 统一维护；
- [01-Local-Core-Contract-v0.1.md](../docs/04-api/01-Local-Core-Contract-v0.1.md) 与 [03-Realtime-Audio-ASR-Contract-v0.1.md](../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) **仅在人工 CTO 批准 `CCR-005` 后由主控先行同步**，在未获批前保持原样不改；
- `M12-BE-001`、`M12-BE-002`、`M12-FE-001` 生产代码文件集合完全正交，既支持三路 Worktree 并行，也支持在当前专题分支按序提交；
- **模块边界强校验（`tools/check-architecture.py`）**：知识库标题/章节热词提取严格放在已合法持有 `kb_repo` 的 `V1EnhService` 内通过回调注入 `RealtimeService`，严禁 `domain/realtime` 导入 `domain/kb`；`providers/*` 严禁反向导入 `api/*`；`frontend/src/*` 严禁导入任何 Node/Electron 原生模块。

---

## 3. 执行顺序与质量门禁

```text
人工 CTO 批准 CCR-005 & 批准启动 Wave 12 开发
  → 主控同步更新 Contract 01 & Contract 03 并将 CCR-005 置为 APPROVED
    → M12-BE-001 + M12-BE-002 + M12-FE-001（零生产文件冲突推进）
      → M12-QA-001（跨进程 E2E + PyInstaller 冻结真冒烟 + 验收报告归档）
        → 独立 Reviewer 只读复审 → 人工 CTO 批准合入 develop → 真机云端 Key 对比验收 → 单独授权发版 v1.6.0
```

### 质量门禁（Definition of Done）

1. 架构静态门禁：`python tools/check-architecture.py`（5/5 规则，0 违规）与 `python -m unittest discover -s tools -p "test_*.py" -v` 全绿；
2. 后端全量测试：`backend\.venv\Scripts\python.exe -m pytest backend\tests -q` 100% 通过（兼容 Linux CI Python 3.11 与 Windows Python 3.13）；
3. 前端检查：`npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` 全绿；
4. 跨进程契约冒烟：`backend\.venv\Scripts\python.exe -m pytest e2e -q` 全绿，0 skip；
5. 冻结后端真冒烟：`backend\.venv\Scripts\python.exe scripts\smoke_frozen_backend.py backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe` 全绿；
6. 验收证据归档至 `planning/progress/<YYYY-MM-DD>/wave-12-volcengine-asr-hotwords/`，明确标注本地 Fake WS 自动化验证与真实火山/百炼云端 Key + Windows WASAPI 声卡联调边界，严禁将模拟测试冒充真机云端验收。
