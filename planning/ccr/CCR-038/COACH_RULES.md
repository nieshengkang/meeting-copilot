# CCR-038 附件　全选区脉络重建、标疑三方交集与业务练习规则

**T38-1 / T38-4 / T38-5 推荐方案 · v0.2 送审（已按独立复审 Round 1 整改 `B-2`/`M-1`/`M-2`/`L-2`/`L-3`）· NOT_EXECUTED**

本附件定义 Wave 30 纯前端/TS Worker 确定性规则边界。**零新增模型调用、零外部追踪、零持久化写入、零 `localStorage` 扩键、零学习画像、零 J4 决策库读写**。所有算法输入仅限本轮经 `sources.ts` 与后端复核通过的已选会议材料。

## 1. 全选区先算后筛与同名异对象隔离（`frontend/src/review/agent/lineage.ts`）

### 1.1 确定性排序与生命周期计算顺序（保持 `decisions.ts` 只读，闭环 `B-2`）

1. **输入范围**：仅包含 `scope.current` 与 `scope.prior`（合计 `1..8` 场已结束 `live` 非模拟会议）的完整定稿发言。只选主会时，前序会读取次数必须为 `0`。
2. **适配器确定性排序键（兼容只读 `decisions.ts:329`）**：
   - `frontend/src/review/model.ts` 与 `frontend/src/review/decisions.ts` **保持完全只读不修改**。
   - `lineage.ts` 将每条 `TranscriptSource` 映射为 `Speech` 时，统一采用**定长零填充编码**构造 `Speech.id`：
     `JSON.stringify(['speech', meetingId, String(rowIndex).padStart(6, '0'), utteranceId])`（保证 `decisions.ts:329` 按 `a.time - b.time || (a.speech.id < b.speech.id ? -1 : 1)` 字典序排序时，同会同 `startMs` 的 `rowIndex=9` 严格排在 `rowIndex=10` 之前，并按 `(time, meetingId, rowIndex, utteranceId)` 全局唯一确定）。该编码仅作 `decisions.ts` 内部排序键；`lineage.ts` 回跳原句或组装 `refs` 前须经本地 `Map<speechId, TranscriptSource>` 解包还原真实 `utteranceId`。
   - **同刻 `detached` 修饰句防护**：由于 `decisions.ts:338` `qualifications.set(group, speech)` 在同一 `(time, meetingId)` 组存在多条 `detached` 修饰句时会覆盖前一条，**`lineage.ts` 在调用 `traceDecisions` 前先扫描各 `(time, meetingId)` 组**；若某组存在 `>=2` 条 `detached` 句，则显式将该组关联的所有事件附加 `ambiguous` 标记与 `caution` 提示（保留待核，禁止静默丢失修饰句）。
3. **先算后筛（铁律）**：
   - 阶段 A（全选区计算）：在**未按主题词裁剪的完整选区**上调用 `traceDecisions`，依次处理 `proposed`、`decided`、`changed`、`withdrawn`、`pending`、`resolved`、`reply` 及 `detached` 修饰句、同刻冲突（`peers.size > 1`）与前驱缺失。
   - 阶段 B（按主题投影）：仅在阶段 A 所有状态转移完成后，才按归一化 `topic` 投影展示受影响议题的完整证据链。
   - **禁止**在阶段 A 前先按关键词过滤发言。典型反例：21 日提出「全量 15 分钟」、22 日「撤回上述方案」（不含关键词“15 分钟”或“秒杀”）、28 日「本次秒杀 15 分钟」——缩窄关键词至“秒杀”或“15 分钟”后，仍绝不能复活 21 日旧提议。
4. **未选中间会诚实标注**：若仅勾选 21 日与 28 日而未勾选 22 日，时间线必须显式展示「仅覆盖已选 2 场会议，中间会议未纳入核查」提示，严禁补造中间撤回或衔接证据。
5. **同名异对象隔离**：对比与归并键必须联合 `(subject_key, scope_qualifier)`（例如区分「普通订单」与「本次秒杀订单」，或两个同名但适用对象/条件不同的模块）。若仅名称相同而对象/条件不唯一或无法确认是否同一事项，标记 `same_name_distinct_object = true`（`ambiguous`），保留待核，禁止数值串用或自动合并。
6. **失效传播**：删除前驱、换主会、增减前序会或改主题词时，立即废止时间线及全部派生视图（关联用例、复习入口、当前题集、交接标记），绝不残留旧状态或迟到响应。

## 2. 标疑只读三方交集（`frontend/src/agent/bookmarkAdapter.ts`）

### 2.1 只读数据源与中止能力（闭环 `M-1`）

- `localStorage['mc.meeting.bookmarkedSegments']`：复用既有 `BOOKMARKED_SEGMENTS_STORAGE_KEY`（只读 `JSON.parse` 提取值为 `true` 的 `segment_id` 键，**严禁写入、删除或新增任何字段**）。
- 已选会议的语义段列表：`apiClient.getMeetingSegments(meetingId, signal)`（**已在 `M30-FE-001` 白名单授权增加可选 `signal?: AbortSignal`**，仅对本次 `scope` 已选会议调用，严禁对未选会议调用）。
- 已选会议的定稿发言列表：`apiClient.getMeetingUtterances(meetingId, signal)`（复用本轮已读缓存，不越界读取）。

### 2.2 三方交集算法、同/跨窗监听与脏数据防护（闭环 `M-2` / `L-2`）

对每一场已选会议 `m ∈ {current} ∪ prior`：
1. 仅保留同时满足以下三条件的条目：`seg.meeting_id === m.id`、`bookmarkedMap[seg.segment_id] === true`、且存在非空交集 `seg.utterance_ids ∩ finalUtteranceIdSet(m)`；
2. **孤儿书签**：`bookmarkedMap` 中存在但不在任何已选会议 `seg` 内的 `segment_id` 一律忽略并计入只读提示计数（`orphan_count`），**零发起全库检索或未选会读取**；
3. **跨会同名会议**：内部键严格使用 `(meeting_id, segment_id, utterance_id)` 三元组，标题仅用于展示，绝不按会议标题匹配；
4. **空 `utterance_ids`**：语义段 `utterance_ids` 为空时，标记为「缺少可核对原句（已跳过）」，不自动猜句、不生成题目；
5. **合并段多来源（硬化条件，`L-2`）**：凡 `seg.is_merged === true || matchedUtterances.length > 1`，不得自动挑第一句或拼接全文当单一证据；必须列出全部命中定稿原句时间与说话人，由用户显式点选确认具体待复习原句后，方可进入练习；
6. **同窗 + 跨窗即时失效（闭环 `M-2`）**：
   - 同窗：`StudySources.tsx` 只读订阅 `useMeetingStore((s) => s.bookmarkedSegmentIds)`（**严禁调用任何 store 写方法**），同窗取消标疑立即清空复习入口与当前题目/选项；
   - 跨窗：保留 `window` `'storage'` 事件监听（仅匹配 `key === null || key === BOOKMARKED_SEGMENTS_STORAGE_KEY`）；
   - 删会、切换主题或离开页面时同样立即清理并 `abort()` 在途 `/segments` 请求。

## 3. 受限模板业务练习与同源反馈（`frontend/src/review/agent/quiz.ts`）

### 3.1 允许出题条件与受限模板

- **准入铁律**：仅允许从满足以下全部条件的直接核证条目生成可评分练习：
  1. 来自本次三方交集且用户已明确点选原句；
  2. 对应时间线事件状态为 `state === 'current'` 且无 `caution`、无 `ambiguous/conflict`、非 `questionOnly`；
  3. 仅限本机受限模板（不调 LLM）：
     - `payment_callback`（支付回调延迟 / 先查支付再关单）；
     - `inventory_lock`（库存锁定 / 关单成功后释放）；
     - `scope_applicability`（适用活动范围 / 秒杀 vs 普通订单时限）。
- **同源原则与错误选项反馈（闭环 `L-3`）**：题干依据、标准选项索引与解释文案必须绑定**同一组** `(meeting_id, utterance_id)` 证据引用；点击依据必须能精确定位并回跳至对应原句。用户选中**错误选项**时展示「再看看会议依据」与同源解释反馈，不累计历史得分，换题/退出立即重置。

### 3.2 三类无唯一依据反例与待核条目（强制只读不判分，闭环 `L-3`）

遇到以下任一情况，练习卡进入 `readonly_no_score` 模式——展示已有依据与缺口说明，**禁用对错判定与正确率统计**：
1. **`no_source`（无来源）**：找不到可核对的已选定稿原句；
2. **`multiple_answers`（多个可接受答案）**：存在同名异对象、未消解分歧或同刻冲突，产生 ≥2 个合法结论；
3. **`source_withdrawn`（来源已撤回）**：原依据已在全选区生命周期中被后续 `withdrawn` 或 `superseded` 替代；
4. **`uncertain / caution / questionOnly`**：时间线事件存在 `state === 'uncertain'`、`caution` 或仅属问句（`questionOnly`），统一归入 `readonly_no_score`，既不静默丢弃也不允许评分。

### 3.3 零画像、零持久化与 27 号裁决保护

- **内存即弃**：当前选中选项 `selectedOption` 与临时反馈仅保存在 React 组件内存状态中；切换题目、切换主题、取消标疑、退出页面或关闭工作区立即重置为 `null`。
- **存储不变量**：运行前后比对 `localStorage` 全部键集合与值摘要（含 `mc.meeting.bookmarkedSegments`）完全一致，**严禁新增 `quiz_score`、`learning_profile`、`mastery`、`topic_favorite` 等任何字段**。
- **J4 保护（27 号裁决）**：`Coach.tsx` / `Timeline.tsx` 绝不调用任何 J4 写入或读取接口；若用户在界面尝试“确认/建版”，明确提示「受控预览期间已暂停新建决定版本，如需持久化请另行评审」，保持临时脉络只读展示（`j4_reads === 0`、`j4_writes === 0`）。
