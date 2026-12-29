# Wave 30（CCR-038）独立对抗式只读评审与整改记录

- **工作树 / 分支**：`F:\chongwu-projects\meeting-copilot-w30-plan` · `docs/wave30-contract-planning`
- **基线**：`origin/develop@15ec411a2ea10ab25c27d9f47e66eed1cf6e2c15`
- **独立评审角色**：`Wave 30 Contract Reviewer`（未参与起草的只读 `research` 子智能体，`e751810b-3553-43c0-bc4c-3bc150d2e659`）

---

## 一、Round 1 评审结论与逐项整改矩阵

- **Round 1 总体结论**：**`整改后复审`**（**2 Blocking / 4 High / 6 Medium / 4 Low**）
- **是否需要人工 CTO 先做额外产品 A/B 裁决**：否（按只读 `decisions.ts` 方案修补纯技术契约即可闭环，不修改 `CCR-034/W30.md`、`M30-GOV-001` 原硬依赖或保护基线）。

| 编号 | 级别 | 问题描述 | 整改位置与方式 | 状态 |
|---|---|---|---|---|
| `B-1` | Blocking | `w30.1` 规范摘要缺 `started_at`/`ended_at`/`title`，与 `409 AGENT_STALE`「时间变化」保证冲突 | `CCR-038/LINEAGE_HTTP.md` v0.2：`meeting_projection` 扩展含 `[meeting_id, offset, title, started_at, ended_at, row_count, rows]`，读前读后复核 `meta_before == meta_after` | 已整改，待复审 |
| `B-2` | Blocking | `COACH_RULES.md` §1.1 全局排序键与只读 `decisions.ts:329,338` 字典序重排及 `detached` 覆盖冲突 | `CCR-038/COACH_RULES.md` v0.2：保持 `decisions.ts` 只读，定长零填充 `rowIndex` 编码 `Speech.id`，并预扫描将 `>=2` 条 `detached` 修饰句标记为 `ambiguous` | 已整改，待复审 |
| `H-1` | High | 创建期资格/时间序不符要求 `422`，与复用 `scope.py:_extract_meta_tuple`（抛 `409`）冲突；缺 `MAX_OFFSET`、读前总句数 `413` 预检与毫秒精度归一化 | `CCR-038/LINEAGE_HTTP.md` v0.2、`CCR-038/CARDS.md` (`M30-BE-001`)：拆分创建期 `422`（`ReadOnlyLineageScopeAdapter` 独立判定）vs 复读漂移 `409 AGENT_STALE`；补 `MAX_OFFSET=2_147_483_600`、读前 `sum(utterance_count)>6000 → 413` 与毫秒截断规则 | 已整改，待复审 |
| `H-2` | High | `SelectionDependencyTracker` 缺接口、`main.py:237` `on_delete` 接线、复读失效与跨会话单活跃任务语义混淆 | `CCR-038/LINEAGE_HTTP.md` v0.2、`CCR-038/CARDS.md` (`M30-BE-001`)、`ACCEPTANCE.csv` (`W30-03-01`)：定义 `register/unregister/invalidate_meeting/is_invalidated` 与 `on_delete(mid)` 接线、明确复读返回 `409 AGENT_STALE` / `STALE`，并限定为跨会话 2 槽与 tracker 内多引用键隔离 | 已整改，待复审 |
| `H-3` | High | `spec` `_candidate_filter` 放行 `app.agent.tasks.*` 会泄漏 `lineage`/`dependencies` 到 W28/W29 包；环境变量命名不统一；`routes_agent.py` 未拦未启用 `lineage` 会误返 `422` | `CCR-038/LINEAGE_HTTP.md` v0.2、`CCR-038-wave30-lineage-coach-draft.md`、`WAVE_30_PLAN.md`、`CARDS.md`、`FILES.csv`、`APPROVALS.csv` (`T38-3`)：统一 `MC_W30_LINEAGE_BUILD`，逐级排除 `app.agent.dependencies`/`app.agent.tasks.lineage`/`_w30_build_flags`，`routes_agent.py` 在 `parse_create_payload` 前拦未启用 `kind="lineage"` 返 `404 NOT_FOUND` | 已整改，待复审 |
| `H-4` | High | `FILES.csv` 为 37 行 / **36 个唯一路径**（`registry.ts` 串行 2 次），多处误写「37 个唯一路径」 | `CCR-038-wave30-lineage-coach-draft.md`、`WAVE_30_PLAN.md`、`ACCEPTANCE.csv` (`W30-01-04`)：统一修正为「37 条写入记录（36 个唯一路径，其中 `registry.ts` 串行写手交接 2 次，14 个唯一限域修改共享文件）」 | 已整改，待复审 |
| `M-1` | Medium | `apiClient.getMeetingSegments(meetingId)` 不支持 `AbortSignal`，白名单未授权补加 | `FILES.csv`、`CARDS.md` (`M30-FE-001`)、`COACH_RULES.md` v0.2：显式授权为 `getMeetingSegments` 增加可选参数 `signal?: AbortSignal` | 已整改，待复审 |
| `M-2` | Medium | 同窗口 `localStorage` 写入不触发 `window` `'storage'` 事件 | `COACH_RULES.md` v0.2：新增只读订阅 `useMeetingStore((s) => s.bookmarkedSegmentIds)` 并保留跨窗口 `'storage'` 监听 | 已整改，待复审 |
| `M-3` | Medium | 前后端多处既有严格校验/装配点未点名（`isAuditCapabilities`、`validateLineageResumed(64)`、`resumeLineageTask`、`vite.config.ts` 模式互斥、`registry.py`、`runner.py` 懒导入、`main.py`） | `CCR-038/LINEAGE_HTTP.md` v0.2、`CCR-038/CARDS.md` (`M30-FE-001`/`M30-BE-001`)：逐一补充 exact 改动契约与懒导入隔离约束 | 已整改，待复审 |
| `M-4` | Medium | `topic` 归一化与长度计数跨端不一致 | `CCR-038/LINEAGE_HTTP.md` v0.2：统一 `topic.normalize('NFKC').trim()` 与 Unicode 码点计数 | 已整改，待复审 |
| `M-5` | Medium | `W30-01-02` 混入运行态操作、`W30-03-04` 错码模糊、冻结 `cp311`/`cp313` 验证未授权、`M30-FE-003` 依赖收紧未披露 | `ACCEPTANCE.csv` (`W30-01-02`/`W30-03-04`/`W30-07-02`)、`WAVE_30_PLAN.md`、`APPROVALS.csv` (`DEV-IV`)、`CARDS.md` (`M30-QA-001`)：治理断言去运行态、状态码逐场景映射精确码、冻结构建 matrix 标明须 `DEV-IV` 另行授权隔离目录、显式披露 `M30-FE-003` 依赖收紧 | 已整改，待复审 |
| `M-6` | Medium | `lineage` 服务端反信任分流仅靠两个客户端布尔标记 | `CCR-038/LINEAGE_HTTP.md` v0.2：披露不透明边界并补充冲突 `utterance_id` 强制 `pending_slots` 轻量规则 | 已整改，待复审 |
| `L-1` | Low | `refs` 漏写去重/正则/`row` 范围及 `65,536 B` 容量提示 | `CCR-038/LINEAGE_HTTP.md` v0.2 | 已整改，待复审 |
| `L-2` | Low | 合并段多来源判定建议 `is_merged \|\| matchedUtterances.length > 1` | `CCR-038/COACH_RULES.md` v0.2 | 已整改，待复审 |
| `L-3` | Low | `uncertain/caution/questionOnly` 归入 `readonly_no_score` 及错选同源反馈 | `CCR-038/COACH_RULES.md` v0.2、`ACCEPTANCE.csv` (`W30-06-01`/`W30-06-03`) | 已整改，待复审 |
| `L-4` | Low | 行哈希含 `speaker_id` 不含 `speaker_name` 需注明有意设计 | `CCR-038/LINEAGE_HTTP.md` v0.2 | 已整改，待复审 |

---

## 二、Round 2 复审结果

- **Round 2 总体结论**：**`建议送审`**（Round 1 全部 **16/16 项 `CLOSED`**；零新增 `Blocking` / `High` / `Medium`；**无需**人工 CTO 先做额外产品 A/B 裁决）。
- **核销状态**：`B-1`、`B-2`、`H-1`～`H-4`、`M-1`～`M-6`、`L-1`～`L-4` 全部由独立只读评审员重读修订文件与真实源码交叉确认 **`CLOSED`**。
- **顺手闭环的 Round 2 可选 `Low` 润色/实施提醒**：
  - `L-5`（主稿摘要同步）：已在 `CCR-038-wave30-lineage-coach-draft.md` 同步零填充 `Speech.id`、`detached` 预扫描及跨会话/tracker 隔离表述；
  - `L-6`（版本号微差）：已在 `WAVE_30_PLAN.md:3` 统一标为 `v0.2`；
  - `L-7`（整毫秒精度）：已在 `LINEAGE_HTTP.md` 改为整数运算 `int(dt.timestamp()) * 1000 + dt.microsecond // 1000`；
  - `L-8`（实施提醒）：已在 `COACH_RULES.md` 明确 `Map<speechId, TranscriptSource>` 解包还原真实 `utteranceId`，并在 `LINEAGE_HTTP.md` 明确 `mode === 'w30'` 默认联动开启 W28+W29。
