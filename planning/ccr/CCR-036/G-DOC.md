# CCR-036　受保护基线文档拟同步清单（G-DOC）

**拟稿，尚未写入任何受保护基线文档。** 本 PR（`docs/wave29-contract-planning`）**严禁**修改 `docs/00-ssot/**`、`docs/01-prd/**`、`docs/04-api/**`、`docs/07-testing/**` 或 `AGENTS.md`。以下仅列经人工 CTO 批准后、进入对应实施批次前拟同步的条文与边界。

## G1　产品增量与索引（待批准后同步）

- 拟于 `docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md`（若届时已新建）或新增 `docs/01-prd/29-Wave29-三方核查与反例推演增量裁决-v1.0.md` 登记 `OD-058` / `OD-063` 批准后的技术约束。
- 拟于 `AGENTS.md` §6 追加 1 行 Wave 29 增量裁决索引（默认关闭、零 Schema、零新增送模、零持久化、零 MCP 扩权）。

## G2　共享技术与测试契约（待批准后同步）

| 文件 | 拟落内容 | 边界 |
|---|---|---|
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 在现有 `/api/v1/agent` 候选专节下补充 `w29.1` 能力位说明（`audit`、`audit_max_clauses`、`audit_max_weak_clues`）及 `kind="audit"` 指向 08 合同 | 不改变旧 API、健康、WS、Origin、普通包 `404` 或仅开 W28 构建的 `w28.1` 行为 |
| `docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md` | 新建：固化审定后的 [AUDIT_HTTP](AUDIT_HTTP.md) 与 [RULES_DSL](RULES_DSL.md)，登记 UTF-8 LF SHA-256 指纹 | 严禁把可变草稿当作运行时依赖 |
| `docs/04-api/README.md` | 新增 08 号合同索引行 | 不改既有 01～07 级别 |
| `docs/07-testing/README.md` | 追加 Wave 29 的 126 格对照、秒级边界负例、36 条工程验收与真实资料未验边界 | 不把合成 126 格冒充真实留出评测 |

## 签审与回退规则

1. 批准仅对明确点名的批次、技术项（T36-1～6）与文件白名单生效；不推定真实资料、S14、生产开关或发布授权。
2. 退回时仅撤销对应文档或代码提交，保留审查与签审记录，零 Schema 回滚成本。
