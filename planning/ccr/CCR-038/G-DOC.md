# CCR-038　受保护基线文档拟同步清单（G-DOC）

**拟稿，尚未写入任何受保护基线文档。** 本送审 PR（`docs/wave30-contract-planning`）**严禁**修改 `docs/00-ssot/**`、`docs/01-prd/**`、`docs/04-api/**`、`docs/07-testing/**` 或 `AGENTS.md`。以下仅列经人工 CTO 批准后、进入 Stage 2（Batch II 前）拟同步的条文与边界。

## G1　产品增量与索引（待批准后同步）

- 拟新增 `docs/01-prd/30-Wave30-跨会决策与业务复习增量裁决-v1.0.md`，登记 `OD-059`（`D07`、`D08` 全 A）、`OD-064` Stage 5 `W30`（复用共用 Runner）及 `OD-065` 批准后的增量技术限制（显式 `1..8` 场、全选区先算后筛、孤儿标疑零扩查、合并段核对点选、三类反例只读不判分、27 号裁决 J4 零读写）。
- 拟于 `AGENTS.md` §6 追加 1 行 Wave 30 增量裁决索引（默认关闭、零 Schema、零新增送模、零持久化画像、零 J4 读写、零 MCP 扩权）。

## G2　共享技术与测试契约（待批准后同步）

| 文件 | 拟落内容 | 边界 |
|---|---|---|
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 在现有 `/api/v1/agent` 候选专节下补充 `w30.1` 能力位说明（`lineage`、`coach`、`lineage_max_meetings`、`lineage_max_slots`）及 `kind="lineage"` 指向 09 合同 | 不改变旧 API、健康、WS、Origin、普通包 `404`、`w28.1` 或 `w29.1` 行为 |
| `docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md` | 新建：固化审定后的 [LINEAGE_HTTP](LINEAGE_HTTP.md) 与 [COACH_RULES](COACH_RULES.md)，登记 UTF-8 LF SHA-256 指纹 | 严禁把可变草稿当作运行时依赖 |
| `docs/04-api/README.md` | 新增 09 号合同索引行 | 不改既有 01～08 级别 |
| `docs/07-testing/README.md` | 追加 Wave 30 的 `6×2` 置换/关键词不变性、标疑脏数据、三类无唯一依据反例、J4 零读写、28 条工程验收与真实资料未验边界 | 不把合成工程验收冒充真实留出评测 |

## 签审与回退规则

1. 批准仅对明确点名的批次、技术项（`T38-1～6`）与文件白名单生效；不推定真实资料、S14、生产开关、J4 建版或发布授权。
2. 退回时仅撤销对应文档或代码提交，保留审查与签审记录，零 Schema 回滚成本。
