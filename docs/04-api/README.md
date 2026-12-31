# 04-api — 接口与契约目录（Contract First）

## 命名建议
- 按编号递增：`01-<领域>-Contract-v0.1.md`、`02-...`
- 若使用 OpenAPI，可放置 `openapi.yaml` 及契约校验脚本。

## 原则
- 前后端并行依赖本目录契约推进；
- 实现中发现字段缺失、错误码不清或状态码冲突时，**禁止私自加字段或猜接口**，先走 `.ai/templates/ccr-template.md` 补齐契约再编码。

## Wave28

[07 · 本机准备图和本场跟进](./07-Wave28-Prepare-Contract-v0.1.md) 已获技术批准，受控构建默认关闭。I 批仅含独立探针。

## Wave29

[08 · 三方核查与反例推演](./08-Wave29-Audit-Counterexample-Contract-v0.1.md) 已获 `OD-063` Stage 1 & Stage 2 批准，独立编译位 `W29_AUDIT_BUILD` 默认关闭（`fail-closed`）。

## Wave30

[09 · 跨会决策与业务复习](./09-Wave30-Lineage-Coach-Contract-v0.1.md) 已获 `OD-065` Stage 1 & Stage 2 批准，独立编译位 `MC_W30_LINEAGE_BUILD` / `__W30_LINEAGE_BUILD__` 默认关闭（`fail-closed`，与 J4 互斥）。

## Wave31

[10 · 研发影响与测试设计](./10-Wave31-Validation-Impact-Contract-v0.1.md) 已获 `OD-066` 授权，独立编译位 `MC_W31_VALIDATION_BUILD` / `__W31_VALIDATION_BUILD__` 与桌面文件桥 `W31_LOCAL_FILES_BUILD` / `__W31_LOCAL_FILES_BUILD__` 均默认关闭（`fail-closed`，与 J4 互斥）。

## Wave32

[11 · 只读 MCP 协作与 Codex 交接](./11-Wave32-Handoff-MCP-Contract-v0.1.md) 已获 `OD-067` Stage 2 授权，独立编译位 `MC_W32_HANDOFF_BUILD` / `__W32_HANDOFF_BUILD__` 默认关闭（`fail-closed`，与 J4 互斥；**无 `G3`**）。
