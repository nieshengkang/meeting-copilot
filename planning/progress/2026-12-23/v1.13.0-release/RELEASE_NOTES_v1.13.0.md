# Meeting Copilot `v1.13.0` 发布说明（2026-12-23）

- **版本**：`v1.13.0`（基于 `v1.12.2`）
- **核心主题**：**Wave 21 全量收口** — 生产稳定性与安全加固（R1–R10）× 真实检索阈值校准（`CCR-020`）× 纪要沉淀防误覆盖（`CCR-021`）× 引用合法性收敛（`CCR-022`）× 知识库故障与正常无结果严格区分 × BM25 代次缓存 × 长会议上下文 SQL 限流 × `meetingStore` 职责收敛
- **数据库 Schema**：保持不变（`SCHEMA_VERSION = 7`，零迁移）
- **依赖 / 开关**：零新增依赖，零新增环境变量或默认开关变更

## 1. 主要变更（PR `#122` ~ `#128`）

1. **Wave 21 核心加固与四轮独立复核收敛（PR `#122`）**
   - 修复模型空响应与模板隔离（`M21-BE-001`）、纪要覆盖全部有效转写（`M21-BE-002`）、停录末句接收与 DashScope `task-failed` 竞态（`M21-BE-003`）、结束确认后再生成纪要（`M21-INT-001`）、四入口统一授权（`M21-FE-001`）、托盘结束与退出清理（`M21-FE-002`）、原文件/SQLite/LanceDB 一致性（`M21-BE-004`）、双路时间轴（`M21-BE-005`）、连续会议状态隔离（`M21-FE-003`）、WS 重连补拉（`M21-FE-004`）、双路有界队列（`M21-BE-009`）与云端外发范围明示（`M21-FE-007`）。
2. **真实评测与向量阈值校准（PR `#124` / `CCR-020`）**
   - 基于 `text-embedding-v4` 58 问真实分布将 `VECTOR_THRESHOLD` 由 `0.28` 校准至 `0.60`（短问句无命中泄漏 `6/6 → 0/6`，`recall@5 = 0.989`、`MRR = 0.935` 无损）；
   - 收口 `M17-QA-003` AC-1/2/3/5（`qwen-plus` 标记服从率 `100%`、热态 TTFT ~`2.5s`）。
3. **五张 READY 卡推进（PR `#126`）**
   - **`M21-OPS-001`**：确认 `package-lock.json` 无 `http://` 条目，隔离目录干净构建全绿；
   - **`M21-BE-007` / `CCR-022`**：已有合法引用（如 `[#2]`）时不再强制追加 `[#1]`，Contract 04 §1.2 同步；
   - **`M21-FE-005 B` / `CCR-021`**：纪要沉淀默认改为 `conflict_policy='ask'`，多启用库先选目标库，遇 `409 DOC_CONFLICT` 弹窗询问覆盖/另存新版本/取消，Contract 05 §1.6 同步；
   - **`M21-INT-002`**：解释与追问严格区分空库/正常无命中与 `KB_REINDEX_REQUIRED` / `KB_NOT_FOUND` / 超时 / 不可达 / 存储异常，故障不调 LLM、不伪装无结果、不泄露敏感信息，前端三端显式告警。
4. **三张 P2 性能与重构卡收口（PR `#128`）**
   - **`M21-BE-008`**：`BoundedBM25Cache`（单飞行冷建合并 + `_invalidation_epoch` + SQLite 分块级代次指纹），1,000 块热查询 P95 **`1.58 ms`**；
   - **`M21-BE-010`**：`list_prior_segments(..., limit=11)`，1,000 段查询行数 `-98.9%`、P50 `42.63 ms → 7.24 ms`，Prompt 与旧版逐字节一致；
   - **`M21-FE-006`**：抽离零副作用纯模块 `meetingStoreHelpers.ts`，`meetingStore.ts` 净减 232 行并全量再导出兼容。

## 2. 安装包与校验（本机干净构建通过）

- 安装包：`Meeting-Copilot-Setup-1.13.0-x64.exe`（`274,887,097 bytes` / **`262.15 MB`**）
- SHA256：`D80D861E625C2FD846C9A23436705B4E869C2E462C801873068A1A95BA3DB47C`
- SHA512：`9Tbz3o+k1pUy36k3p3N/WOBXwS5v5NPXfFjnPp9mDs5dpp97tsW5/RP1yV6R8HFph+rBIfKX9TAQ2kLnJpmWQA==`
- 更新资产：`Meeting-Copilot-Setup-1.13.0-x64.exe.blockmap`（`287,041 bytes`）+ `latest.yml`（`verify-update-assets.ps1`：`PASS 11 / FAIL 0 / WARN 0 / SKIP 3`）
- 签名状态：**未签名（`OD-042` 待采购代码签名证书，Windows SmartScreen 可能拦截）**
- 自动更新源：**未配置（`OD-041` 待定，fail-closed）**

## 3. 已知限制与未验证项（Anti-Fake 披露）

- **`M21-QA-002`（`NOT_EXECUTED`）**：安装版 `v1.13.0` 真实 WASAPI 双路含麦采集、真双窗口并发、安装版 `meeting-copilot-mcp.cmd` / `--mcp` 与真实客户端握手、托盘退出 PID 与设备释放仍待真机人工验收；
- **腾讯 ASR 时间语义**：主力使用豆包 ASR，暂缓（`DEFERRED / NOT_EXECUTED`）；
- **其他模型阈值**：`CCR-020` 的 `θ_v = 0.60` 仅针对 `text-embedding-v4` 标定，换用其他 Embedding 模型须重跑 `tools/eval/retrieval_eval.py`。
