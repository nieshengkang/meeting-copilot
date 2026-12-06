# CCR-006 — 本地用量「按服务商费用拆分」与「按日趋势」查询契约变更

- **状态**：`APPROVED`（2026-12-06 人工 CTO 批准 `OD-018 ~ OD-023`、Figma `Screen L / M`、内置单价表与本 CCR，已同步更新 [05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)）
- **提出方**：主控 AI（Work / Orchestrator）
- **目标版本**：`v1.8.0`（Wave 14）
- **关联任务 / Issue**：`M14-BE-001`、`M14-BE-002`、`M14-FE-001`、`M14-QA-001`（见 [WAVE_14_PLAN.md](../WAVE_14_PLAN.md)）
- **当前 Contract**：[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §1.4、§2、§3.4
- **是否涉及产品裁决**：`YES`（已于 2026-12-06 由人工 CTO 裁决闭环，见 [17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md](../../docs/01-prd/17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md) 与 `OD-018 ~ OD-023`）

---

## 1. 发现的问题（人话场景描述）

1. **用户看不到“钱花在哪家”与按日趋势**：现有 `GET /api/v1/usage/summary` 仅返回全量与单场汇总，无法按服务商/模型拆分，也无按日维度。
2. **既有服务商费用表存在文案失真**：表头标「本月累计用量」实则展示全量累计，且服务商读取自当前设置而非真实历史记录。
3. **费用估算口径偏差**：原有统一单价（ASR `¥0.144/h`）与真实云厂商差距大，且双路独立 ASR 会话仅记 1 条记录。

## 2. 兼容性承诺

- `GET /api/v1/usage/summary` 请求与响应 **100% 保持不变**；
- **零数据库 Schema 迁移**（保持 `SCHEMA_VERSION = 6`），仅新增幂等索引 `idx_usage_records_created_at`；
- 零新增顶层错误码（参数非法复用 FastAPI `422` 校验格式）；零遥测外发；零设置导出包结构变更。

## 3. 已批准的契约变更明细（Contract 05）

### 3.1 公共查询参数

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `range` | `by-provider`: `30d \| month \| all`<br>`daily`: `7d \| 30d \| month` | `30d` / `7d` | 时间窗；`month` = 本地自然月 1 日至今；`daily` 不接受 `all` |
| `tz_offset_minutes` | int，`-720 ~ 840` | `0` | 本地时区相对 UTC 的分钟偏移（如北京 `480`） |
| `include_mock` | bool | `false` | 生产默认不含 Mock；开发态可显式开启，Mock 费用恒为 `0.0` |

### 3.2 `GET /api/v1/usage/by-provider`（新增，需 `X-MC-Token`）

```json
{
  "window": {
    "range": "30d",
    "from": "2026-11-06T16:00:00Z",
    "to": "2026-12-06T16:00:00Z",
    "tz_offset_minutes": 480
  },
  "pricing_updated_at": "2026-12-06",
  "items": [
    {
      "kind": "asr",
      "provider": "volcengine",
      "model": "seedasr_twopass",
      "is_mock": false,
      "record_count": 24,
      "audio_s": 51960.0,
      "input_tokens": 0,
      "output_tokens": 0,
      "estimated_cost_cny": 14.43,
      "unit_price_ref": {
        "basis": "provider_table",
        "label": "¥1.00 / 小时",
        "unit": "hour",
        "cny_per_unit": 1.0,
        "input_cny_per_1k": null,
        "output_cny_per_1k": null,
        "updated_at": "2026-12-06"
      }
    }
  ],
  "total": {
    "record_count": 250,
    "asr_duration_s": 59760.0,
    "llm_input_tokens": 581200,
    "llm_output_tokens": 195400,
    "embedding_tokens": 124800,
    "estimated_cost_cny": 18.38,
    "has_mock_usage": false
  }
}
```

- `window.from` 在 `range = "all"` 时为 `null`；
- 分组键 `(kind, provider, model, is_mock)`，排序按 `is_mock ASC, estimated_cost_cny DESC, record_count DESC, kind ASC, provider ASC, model ASC`；
- `estimated_cost_cny` 为各记录**入库时**已存估算值之和（不回算历史）。

### 3.3 `GET /api/v1/usage/daily`（新增，需 `X-MC-Token`）

```json
{
  "window": {
    "range": "7d",
    "from": "2026-11-29T16:00:00Z",
    "to": "2026-12-06T16:00:00Z",
    "tz_offset_minutes": 480
  },
  "days": [
    {
      "date": "2026-11-30",
      "asr_audio_s": 0.0,
      "llm_input_tokens": 0,
      "llm_output_tokens": 0,
      "embedding_tokens": 0,
      "estimated_cost_cny": 0.0,
      "has_mock_usage": false
    }
  ]
}
```

- 按本地自然日分桶、**空日补零**、`days` 长度严格等于窗口天数（`7d`=7、`30d`=30、`month`=当月已过天数）。

### 3.4 已批准的内置参考单价表（`PRICING_UPDATED_AT = "2026-12-06"`）

| 能力 | 服务商与模型匹配规则 | 参考单价 | `basis` |
|---|---|---|---|
| `asr` | `volcengine` / `doubao` / `bytedance` | `¥1.00 / 小时` | `provider_table` |
| `asr` | `dashscope` / `aliyun` / `alibaba`（含 `paraformer*` / `fun-asr*` / `qwen3-asr*`） | `¥0.86 / 小时` | `provider_table` |
| `asr` | 其他非 Mock | `¥0.144 / 小时` | `generic` |
| `llm` | `dashscope` / `aliyun` / `alibaba` 且模型前缀 `qwen-plus` | `入 ¥0.0008 / 出 ¥0.002`（千 tok） | `provider_table` |
| `llm` | 其他非 Mock | `入 ¥0.002 / 出 ¥0.006`（千 tok） | `generic` |
| `embedding` | `dashscope` / `aliyun` / `alibaba` 且模型前缀 `text-embedding-v3` 或 `text-embedding-v4` | `¥0.0007 / 千 tok` | `provider_table` |
| `embedding` | 其他非 Mock | `¥0.0005 / 千 tok` | `generic` |
| 任意 | `is_mock = true` | `¥0.00` | `mock` |

### 3.5 双路 ASR 分路记账（`OD-020`）

- 实时会议结束时，按实际启用的每路独立 ASR 会话分别写 1 条 `usage_records`（双路各记 1 条，单路/回放记 1 条），不新增列。

## 4. 影响范围与回滚

- **影响**：`backend/app/storage/{database,v1enh_repo}.py`、`backend/app/domain/v1enh/{usage,service}.py`、`backend/app/domain/realtime/service.py`（仅用量记录段）、`backend/app/api/{routes_v1enh,schemas}.py`、`frontend/src/{types/contract.ts,services/apiClient.ts,pages/UsageOverviewPage.tsx,components/usage/**}`、相关单元与 E2E 测试；
- **回滚**：纯增量只读接口与单价常量，回滚分支即可恢复，不破坏既有表结构与历史数据。
