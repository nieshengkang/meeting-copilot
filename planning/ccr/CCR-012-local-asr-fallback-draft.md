# CCR-012 本地 ASR 兜底档（Local ASR Fallback）—— 草案，待 CTO 裁决

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：后续波次候选（Wave 17+），本波仅出草案
- **当前 Contract**：[03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §1、§2.2、§2.7、§5.1、§5.3；[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.2
- **发现的问题**（人话）：目前只有云端 ASR（火山 / 百炼 / 腾讯）与 Mock。断网、涉密会议、想省 ASR 费用的场景无解。GitHub 同类会议助手 12/14 具备本地 / 离线 ASR；SSOT §2 M6 早已写明「全离线（FunASR + Ollama）」但未实施。
- **是否已有 SSOT / PRD 支撑**：部分——SSOT §2 把全离线列为 V1.x 可选；纳入 V1.x 需裁决。
- **建议变更**：
  1. `settings.asr.provider` 新增 `local`，`engine` 新增本地模型标识；默认仍是现有云端推荐项，`local` 须用户显式选择（fail-closed）。
  2. 新增 `LocalASRProvider`：`sherpa-onnx` 已在依赖中（声纹在用），[diarization.py](../../backend/app/providers/diarization.py) 已有模型目录解析与 SHA256 校验范式可直接沿用；模型目录 `MC_ASR_MODELS_DIR`，下载 / 校验脚本沿用 `scripts/` 现有范式。
  3. **能力降级必须明示**：本地档若不提供逐字时间戳，远端多人声纹分离降级为单角色 `spk_other`，`status.diarization_backend = "unavailable"`，会议页状态条明示；热词能力按模型实际情况明示，不伪造。
  4. **禁止静默降级**：生产模式下断网**不得**自动从云端切到本地；如需「断网自动兜底」必须是独立开关且默认关闭（沿用 13 号裁决精神）。
  5. 模型分发方式（随安装包 vs 首次使用时下载）由 CTO 裁决，需评估安装包体积与 CPU 占用（PRD §9 要求监听时 CPU ≤ 15%）。
- **影响范围**：
  - 模块影响：`backend/app/providers/{registry,local_asr}.py`、`backend/app/api/schemas.py`、`scripts/`、PyInstaller 打包配置；
  - API 影响：`settings.asr.provider` 枚举扩展；
  - Schema / DB 影响：无；
  - Event / 异步任务影响：`status.asr_provider` 枚举扩展；本地会话无「断线重连」语义；
  - 前端 / 客户端影响：设置页新增本地档卡片与降级说明；
  - 测试影响：新 provider 单测、回放链路、冻结冒烟。
- **是否涉及产品裁决**：`YES`

---

## 1. 审批

- **人工 CTO**：待裁决。
- **保护基线变更**：`docs/04-api/03-...md` §1、§2.2、§5.1、§5.3。

## 2. 建议裁决条款（草案）

> 确认 SSOT M6「全离线」中的「本地 ASR」作为**兜底档**纳入 V1.x：`asr.provider = "local"`，默认不启用；不具备逐字时间戳时远端声纹分离降级为单角色并在状态条明示；断网不得自动切换；模型分发方式与安装包体积影响由 CTO 另行拍板。

## 3. 验证（待实现后补全）

`NOT_EXECUTED`。

## 4. 回滚方案

- 移除 `local` 分支与设置项；无 Schema / 数据迁移。

## 5. 遗留与待验证

- 候选模型的逐字时间戳能力、模型体积、CPU 占用、句尾断句行为需先做技术验证（建议独立 Spike）。
- 本地档与动态热词、30 秒断线缓冲、双路独立会话的语义差异需在契约中写清。
