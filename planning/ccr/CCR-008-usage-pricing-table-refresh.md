# CCR-008 用量参考单价表更新（Usage Pricing Table Refresh）

- **提出方**：主控 AI（lead），2026-12-11
- **关联任务 / Issue**：A5「用量单价表定期更新」（工程维护，无 Issue 编号）
- **当前 Contract**：[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §1.4、§3.4
- **发现的问题**（人话）：用量页的费用估算用的是 2026-12-06 固化的参考单价。逐项核对各家官方定价页后发现 3 处失真：百炼 `fun-asr-realtime` / `qwen3-asr-flash-realtime` 实际比表里的 0.86 元/小时贵 38%；百炼 `text-embedding-v3/v4` 已降到 0.0005 元/千 tokens（表里仍是 0.0007）；腾讯云实时语音识别没有条目，按通用兜底价 0.144 元/小时估算，比实际最低阶梯 3.20 元/小时低约 22 倍。
- **是否已有 SSOT / PRD 支撑**：`YES`——17 号增量裁决与 `OD-019` 已授权「内置按服务商/模型参考单价表，附来源与更新日期，仅作用于新记录」。
- **建议变更**：按下表更新 `backend/app/domain/v1enh/usage.py`，`PRICING_UPDATED_AT` 改为 `2026-12-11`，同步测试与 Contract 05 示例日期。
- **影响范围**：
  - 模块影响：`backend/app/domain/v1enh/usage.py`（单价解析与新记录估算）；
  - API 影响：无字段变更；`GET /api/v1/usage/by-provider` 的 `pricing_updated_at` 与 `unit_price_ref.updated_at` 值变为 `2026-12-11`，新增腾讯 / 火山 1.0 / 百炼分模型的 `unit_price_ref`；
  - Schema / DB 影响：无（`SCHEMA_VERSION = 6`）；历史 `usage_records.estimated_cost_cny` 不回算；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：仅展示文案（`pricing_updated_at` 兜底值与 DEV 演示种子同步为 `2026-12-11`）；
  - 测试影响：更新 `backend/tests/test_wave14_usage_insights.py` 与 `e2e/test_wave14_usage_insights_smoke.py` 的断言。
- **是否涉及产品裁决**：`NO`（17 号裁决授权范围内的数据维护）。

---

## 1. 审批

- **人工 CTO（操作者）**：2026-12-11 批准执行 A5「单价表定期更新」。
- **保护基线变更**：`docs/04-api/05-...md` §1.4 / §3.4 的日期示例与修订记录。

## 2. 现行条目与官方来源（2026-12-11 核对）

| 维度 | 旧值 | 新值 | 官方来源 |
|---|---|---|---|
| 火山引擎 ASR 2.0（`seedasr_twopass` / `seedasr_streaming`） | ¥1.00 / 小时 | **¥1.00 / 小时（不变）** | [豆包语音 · 模型价格](https://docs.volcengine.com/docs/doubao-voice/billing-instructions)：豆包流式语音识别模型 2.0 后付费 1 元/小时 |
| 火山引擎 ASR 1.0（`bigmodel_twopass`） | 按 2.0 计 ¥1.00 | **¥4.50 / 小时** | 同上「历史模型价格」：大模型流式语音识别 后付费 4.5 元/小时 |
| 百炼 `paraformer-realtime-v2` | ¥0.86 / 小时 | **¥0.864 / 小时**（0.00024 元/秒） | [paraformer-realtime-v2](https://help.aliyun.com/en/model-studio/paraformer-realtime-v2)：Audio Duration 0.00024 元/秒（华北2 北京） |
| 百炼 `fun-asr-realtime` / `qwen3-asr-flash-realtime` | 按 paraformer 计 ¥0.86 | **¥1.188 / 小时**（0.00033 元/秒） | [fun-asr-realtime](https://help.aliyun.com/zh/model-studio/fun-asr-realtime)、[模型调用计费](https://help.aliyun.com/zh/model-studio/model-pricing)：0.00033 元/秒 |
| 腾讯云实时语音识别（`16k_zh` / `16k_zh_large`） | 无条目，回退通用 ¥0.144 | **¥3.20 / 小时**（后付费 0~299 小时/日 档） | [计费概述（在线版）](https://cloud.tencent.com/document/product/1093/35686)：实时语音识别 0~299 小时/日 3.20 元/小时 |
| 百炼 `qwen-plus`（输入 ≤128k，非思考） | 入 ¥0.0008 / 出 ¥0.002 每千 tok | **不变** | [qwen-plus](https://help.aliyun.com/zh/model-studio/qwen-plus)：输入 0.8 元/百万 tokens、输出 2 元/百万 tokens |
| 百炼 `text-embedding-v3` / `v4` | ¥0.0007 / 千 tok | **¥0.0005 / 千 tok** | [OpenAI Embedding 接口兼容](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai)：v3 / v4 单价 0.0005 元/千输入 Token |
| 通用兜底（ASR ¥0.144 / 小时、LLM 入 ¥0.002 出 ¥0.006、Embedding ¥0.0005） | — | **不变** | 兜底价非厂商定价，本次不调整 |

口径说明：均取**按量后付费原价**；有阶梯的取最低阶梯；不含限时优惠、资源包、免费额度与并发叠加包。

## 3. 变更清单

| 文件 | 变更 |
|---|---|
| `backend/app/domain/v1enh/usage.py` | `PRICING_UPDATED_AT` → `2026-12-11`；新增火山 1.0 / 百炼分模型 / 腾讯常量与 `_TENCENT_ALIASES`；`resolve_unit_price_ref()` 的 ASR 分支按模型前缀匹配；Embedding 标签与费率改为 0.0005 |
| `backend/tests/test_wave14_usage_insights.py` | 单价表断言更新（0.864 / 1.188 / 3.20 / 4.50 / 0.005），通用兜底改用未知服务商验证 |
| `e2e/test_wave14_usage_insights_smoke.py` | `pricing_updated_at` 断言 → `2026-12-11`；`httpx.Client` 补 `trust_env=False`（A1） |
| `frontend/src/components/usage/ProviderCostBreakdownCard.tsx` | `pricing_updated_at` 兜底值 → `2026-12-11` |
| `frontend/src/utils/figmaDemoSeed.ts`（DEV-only） | 演示种子的日期与单价标签同步 |
| `docs/04-api/05-...md` | §1.4 / §3.4 日期示例与修订记录 |

## 4. 验证（2026-12-11，本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| 后端 | `pytest backend/tests -q` | 276 passed |
| 前端类型 | `npm --prefix frontend run typecheck` | PASS |
| 前端单测 | `npm --prefix frontend test` | 44 files / 203 passed，0 skipped |
| 前端构建 | `npm --prefix frontend run build` | PASS |
| 契约冒烟 | `pytest e2e -q`（本机代理环境变量保持不变） | 27 passed |

本 CCR 不涉及真机音频、真实云端 Key 与打包链路（`NOT_EXECUTED`）；费用估算仍为本地参考值，页面注明「最终以各云厂商控制台账单为准」。

## 5. 回滚方案

- 将 `usage.py` 常量与 `PRICING_UPDATED_AT` 改回 `2026-12-06` 口径，并还原对应测试断言；历史记录本就不回算，回滚不影响已落库金额。

## 6. 遗留

1. 通用兜底 ASR 价（¥0.144 / 小时）显著低于所有已知服务商，仅在自定义服务商名走腾讯协议时命中；是否上调需人工决定。
2. 阶梯价（腾讯按日阶梯、火山资源包）未建模，估算按最低阶梯，可能高估或低估实际账单；页面已注明「最终以各云厂商控制台账单为准」。
3. 建议每季度或服务商调价后复核一次，并同步更新 `PRICING_UPDATED_AT` 与本 CCR 的来源表。
