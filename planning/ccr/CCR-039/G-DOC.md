# CCR-039　受保护基线与桌面壳层拟同步清单（G-DOC）

**拟稿，尚未写入任何受保护基线文档或桌面壳层代码。** 本送审 PR（`docs/wave31-contract-planning`）**严禁**修改 `docs/00-ssot/**`、`docs/01-prd/**`、`docs/04-api/**`、`docs/07-testing/**`、`AGENTS.md` 或任何业务/壳层源码。以下仅列经人工 CTO 批准后、进入 Stage 2（Batch II 前）拟同步的条文与边界。

## G1　产品增量与索引（待批准后同步）

- 拟新增 `docs/01-prd/31-Wave31-研发影响与测试设计增量裁决-v1.0.md`，登记 `OD-060`（`D09-A`、`D10-A` 全 A）及 `OD-066` 批准后的增量技术限制（四要素「未执行」用例与双率分离、独立默认关闭的 `W31_LOCAL_FILES_BUILD` 主窗只读文件代理、14 类必拒矩阵、代码与路径零进后端、无代码业务检查降级、`v4` 全程锁定与撤权清理、27 号裁决 J4 零读写）。
- 拟于 `AGENTS.md` §6 追加 1 行 Wave 31 增量裁决索引（默认关闭、零 Schema、零新增送模、零执行脚本、零目录扫描、零 MCP 扩权、零 J4 读写）。

## G2　共享技术与测试契约（待批准后同步）

| 文件 | 拟落内容 | 边界 |
|---|---|---|
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 在现有 `/api/v1/agent` 候选专节下补充 `w31.1` 能力位说明（`checks`、`impact`、`validation_max_cases: 64`，不含桌面 `local_files`）及 `kind="validation"` 指向 10 号合同 | 不改变旧 API、健康、WS、Origin、普通包 `404` 或 `w28.1`/`w29.1`/`w30.1` 行为 |
| `docs/04-api/10-Wave31-Validation-Impact-Contract-v0.1.md` | 新建：固化审定后的 [VALIDATION_HTTP](VALIDATION_HTTP.md) 与 [DESKTOP_MATERIAL_AND_CHECKS](DESKTOP_MATERIAL_AND_CHECKS.md)，登记 UTF-8 LF SHA-256 指纹 | 严禁把可变草稿当作运行时依赖 |
| `docs/04-api/README.md` | 新增 10 号合同索引行 | 不改既有 01～09 级别 |
| `docs/07-testing/README.md` | 追加 Wave 31 的五条样例（3 可判定 / 2 待补）、双率分离、14 类必拒矩阵、后端零代码零路径哨兵、`v4` 全程联动、32 条工程验收与真实资料未验边界 | 不把合成工程验收冒充真实留出评测 |

## G3　桌面文件桥与沙箱 Preload 壳层合同（待批准后随 `DESK-W31` 同步）

- 固化于 10 号合同专节：明确 `W31_LOCAL_FILES_BUILD`（默认 `false`、与 `J4_BUILD_ENABLED` 互斥）之 4 条封闭 IPC（`w31:material-pick/authorize/match/revoke`）、三层主窗独占校验（浮窗与启动窗零桥接）、硬配额（`5` 文件 / `256 KiB` / `1 MiB` / 5 扩展名）、14 类必拒矩阵及 `powerMonitor` 锁屏/休眠全量撤销规则。
- 对应授权白名单仅限 `M31-DESK-001` 的 5 个壳层限域修改文件（`frontend/desktop.build.mjs`、`frontend/electron/main.ts`、`frontend/electron/preload.ts`、`frontend/electron/types.ts`、`frontend/src/types/bridge.ts`）与 2 个新增桌面模块（`frontend/electron/agentMaterial.ts`、`frontend/electron/w31MaterialBridge.ts`）。严禁触碰 `secretStore.ts`、`backendManager.ts` 与 `splash.html` 零脚本 CSP。

## 签审与回退规则

1. 批准仅对明确点名的批次、技术项（`T39-1～6`）、`G1/G2/G3`、`DESK-W31`、`APP-W31` 与文件白名单生效；不推定真实代码、真实留出、S14、生产开关、J4 建版或发布授权。
2. 退回时仅撤销对应文档或代码提交，清理 `dist-electron/w31*` 与内存状态，保留审查与签审记录，零 Schema 回滚成本。
