# Wave 21-R1 独立复核发现（REVIEW_FINDINGS）

- 日期：2026-12-22
- 复核者：m21-r1-reviewer（独立复核者，非执行者）
- 复核对象：当前未提交工作树，基线 `develop@f337d8e`（`f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`，v1.12.2 / Schema v7；无候选 SHA）
- 复核范围：`AGENTS.md`、`WORK_STATE.md`、`WORK_EXECUTION_PROTOCOL.md`、`planning/WAVE_21_PLAN.md` §7、`planning/progress/2026-12-22/wave-21/BOARD.md` 及各任务 REPORT 与证据；`git diff HEAD`（37 files, +4167/−499）+ `git status --short --untracked-files=all`（285 条）
- 只读声明：除本文件外未改动任何文件。

## 结论：修改后复审

当前工作树不能进入「建议合并」。M21-FE-004 的断线补拉状态机存在两条可静态复现的 High 缺陷（R1-01、R1-02，均可直接击穿 AC-3 的「补拉失败可重试」与「旧数据不进入新会」）；D1 未裁决的「末句确认超时预算」被多层硬编码超时常量实际固化（R1-03）；R1 返工报告的「重新全量复验」没有新的原始输出（R1-04）。其余抽查的 AC 依据在 MOCK/合成范围内基本自洽，但只能算「自动化/模拟」范围，不能当整卡通过。修完 High 项并补齐证据后再复审。

复核重跑（独立执行，非引用报告）：`backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py backend/tests/test_wave21_be009_audio_backlog_queue.py -q -rs` → 34 passed, 1 warning, 3.10s, exit 0；`npm --prefix frontend test -- tests/wave21ReconnectCatchup.test.tsx tests/wave21CloudDataScope.test.tsx --reporter=dot` → 2 files / 26 passed, 10.22s, exit 0；`python tools/check-architecture.py` → 5 checked / 0 violations, exit 0；`git diff --check` → exit 0。未重跑 590/383 的整树全量（其原始输出仅见各卡旧日志，见 R1-04）。

## 问题清单（最关键 7 条）

### R1-01 [High] `retryReconnectSync` 在无 `meetingId` 的 error 状态下是死路，AC-3「补拉失败可重试」不成立

- 位置：`frontend/src/stores/meetingStore.ts:2603-2611`（`getCurrentMeeting` 的 catch 只写 error，不写 `meetingId`）、`frontend/src/stores/meetingStore.ts:2675-2676`（`if (sync.phase !== 'error' || !sync.meetingId) return;`）
- 触发步骤：重连后首个 status 为 `idle` 且 previous 也是 `idle`（跨连接后无 active/ended 会议，走 `reconcileAfterReconnect` 的 `getCurrentMeeting` 分支）→ `apiClient.getCurrentMeeting()` 抛错 → `reconnectSync = {phase:'error', meetingId:null, error:...}` → 点击 `meeting-reconnect-sync-retry` / `floating-reconnect-sync-retry` → `retryReconnectSync` 第一行因 `!sync.meetingId` 直接 return，不发任何请求，phase 永远 error。
- 影响：错误横幅可见但「重试」永远无效，AC-3「补拉失败可见且可重试」在该入口直接失败（`no_activity`/`recent_history` 的入口都先走 `getCurrentMeeting`）。现有 12 条 FE-004 测试只覆盖 `Promise.all` 阶段失败（那时 `meetingId` 已设）的用例，未覆盖此分支。
- 建议修法：在 catch 分支记录重试上下文（原 payload/previous），或允许 `meetingId===null` 时 `retryReconnectSync` 重走 `reconcileAfterReconnect` 的目标解析；不要以 `!sync.meetingId` 作为可重试门槛；补一条 getCurrentMeeting reject → 重试成功的用例。

### R1-02 [High] `retryReconnectSync` 不复核当前会议，补拉失败后切会再点「重试」会把旧会数据灌入新会

- 位置：`frontend/src/stores/meetingStore.ts:2672-2713`（retry 只核 generation，没有 `reconcileAfterReconnect:2646-2648` 的 outcome 校验）；`frontend/src/stores/meetingStore.ts:1256-1276`（merge 只对 existing 按 `meeting_id===targetMeetingId` 过滤，不核 state 当前会议）；`handleStatusEvent`（1747-1884）与 `createMeetingViewReset`（1283 起）不清 `reconnectSync`。
- 触发步骤：A 会重连补拉在 `Promise.all` 失败后 `reconnectSync={phase:'error', meetingId:'mtg_a'}` → 用户切到 B 会（`handleStatusEvent` 进入 `enteringNewSession`，`utterances` 清空、`activeMeetingId='mtg_b'`）→ 旧 error 横幅仍在 → 点「重试」→ `retryReconnectSync` 拉 `mtg_a` 的 utterances/segments/qas → `mergeReconnect*` 把 `mtg_a` 的 snapshot 全量写进当前 B 的 state。
- 影响：**直接违反 AC-3「旧数据不进入新会」**，界面显示 A 的转写/分段而 `activeMeetingId` 为 B；无 outcome/`activeMeetingId===sync.meetingId` 校验（该三条校验只在 `reconcileAfterReconnect` 有，retry 的复刻漏掉）。现有测试未覆盖「失败后切会再重试」。
- 建议修法：retry 前照抄 reconcile 的三条 outcome 守卫（active→`activeMeetingId===target`、ended→`hydratedMeetingId===target`、recent→`meetingId===target`）并校验 `sync.meetingId===state.activeMeetingId`；`handleStatusEvent`/`createMeetingViewReset` 进入新会话时清 `reconnectSync`；补「失败→切会→重试」用例。

### R1-03 [Medium] D1 未裁决的「末句确认超时预算」被 4 层硬编码超时常量实际固化（报告仍写无新增）

- 位置：`backend/app/providers/base.py:20-22`（`DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S = 1.0`，四点默认参数 `dashscope_asr.py:421/896`、`tencent_asr.py:225`、`volcengine_asr.py:634`）；`frontend/src/stores/meetingStore.ts:210-211`（`STOP_END_CONFIRM_TIMEOUT_MS = 15_000`，1556 使用）→ `stopFlow.phase='error'`「未能确认会议结束，未生成纪要」；`frontend/src/App.tsx:127`（`QUIT_STOP_WAIT_TIMEOUT_MS = 20_000`）；`frontend/electron/main.ts:524`（`QUIT_MEETING_STOP_TIMEOUT_MS = 25_000`）。
- 触发步骤：任意一次 stop 无厂商终态 → 1.0s 后静默判超时并取消接收任务；前端 15s 置 error，退出流 20s/25s 各自判超时；用户可见的等待时长与「不完整风险」文案正是 D1 明列的「确定超时预算…新状态、事件或缓存版本须评审」范围（`WAVE_21_PLAN.md:75`）。
- 影响：虽未改契约字段，却把未裁决的超时语义/文案做成既成事实，且四层值互不引用（15<20<25 嵌套，上层可能早于下层）；与各报告「D1 全 BLOCKED、未新增契约值」的表述矛盾，审阅上应视为边界失守。建议：把 timeout 还原为 D1 待裁决项（不得用「工程值」命名规避），统一单点配置并写清预算关系，至少明确这些数值不是已批准契约、不得作为 PASS 依据；确需固化先走 CCR。

### R1-04 [Medium] 返工后总账的「重新全量复验」没有新的可核输出，无法对账

- 位置：`planning/progress/2026-12-22/wave-21-r1/WAVE_21_R1_REWORK_REPORT.md:17`（「重新全量复验：architecture 5/5 PASS、tools 47 OK、backend 590 passed（1 warning）、frontend 65 files / 383 passed、e2e 34 passed、git diff --check 0」）。
- 触发步骤：打开 `wave-21-r1/` 目录——除该报告外无其他文件；16:14 之后无任何命令输出文件落盘（最近文件时间）；590 只出现在 M21-BE-007（16:01）与 M21-BE-009（16:04）两份改前/改后旧日志，383 只在 FE-004（16:12）/FE-007（16:11）旧日志，e2e 34 最后一次在 BATCH4（明确写「前次；本轮无代码影响」）。无法确认这些数字来自「返工后同一集成提交的一次全量复跑」。
- 影响：WAVE_21_PLAN §6.3 要求记录候选 SHA、命令、退出码、耗时、结果、脱敏日志与复跑步骤；「返工后总账」无一条新证据，报表与可核实际不符，不能作为合并依据。建议：在最后一次改动之后同一工作树重跑并归档 `R1_FULL_*`（含 stdout、exit code、时间、runner）；不要用各卡旧日志拼总账。

### R1-05 [Medium] `mergeReconnectUtterances` 允许旧快照的较短文本覆盖当前文本，AC-2「不丢字、不倒退」的合并并非单调

- 位置：`frontend/src/stores/meetingStore.ts:1270-1274`（`current ? { ...current, ...incoming, text: incoming.text || current.text } : incoming`）
- 触发步骤：重连补拉期间 `handleTranscriptFinal` 已把同一 utterance 的 `text` 更新为更长的终稿；随后旧 REST snapshot 返回该 utterance 的较短旧文本 → 该表达式无长度比较，直接 `incoming.text` 覆盖 `current.text`（`...incoming` 还会覆盖其它字段）。
- 影响：与 AC-2「补拉时插入实时事件和旧快照，最终不丢字、不倒退」相反；报告所谓的只升不降只在 segment/qa 状态权重上做，utterance 没有。建议：文本按「更长者胜」并保留当前非空字段（或按 updated 时序择新），并加「长文本 vs 旧短文本」用例。

### R1-06 [Low] `validate_citation_references` 在有任何引用时吞掉全部换行，破坏原文排版

- 位置：`backend/app/domain/explain/evidence.py:1155`（`_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|\n+")` 无捕获组，`re.split` 丢弃分隔符）→ `1276` 遍历后 `"".join(pieces)` 返回（1301）。
- 触发步骤：relation/answer 含多行（LLM 常用 `\n- ...` 列表）且有 `[#n]` 时进入校验：`re.split` 把 `\n` 吃掉，join 后相邻两行直接粘连（本复核实测：`'第一行 [#1]。\n第二行无引用\n第三行 [#99]。'` → `'第一行 [#1]。第二行无引用第三行...待核对）'` 无换行）。
- 影响：低——不改事实但破坏可读排版且现有 23 条测试无换行样例。建议：用带捕获组的 split 保留分隔符，或按行处理并原样 rstrip/join；补多行用例。

### R1-07 [Low] 工作树混入早于本轮且无任务归属的未跟踪文件目录，不可计入候选

- 位置：`design-system/meeting-copilot/**`（16 files, 8.1 MB, mtime 12-05~12-09）、`docs/diagram/*`（2 files, 0.9 MB, 12-20）、`planning/progress/2026-12-12/ppm-ui-mockups/**`（18 files, 2.1 MB, 12-12）；`git status` 共 285 条未跟踪中这些均不在任何 Wave 21 任务 Allowed Modules/证据目录内。
- 触发步骤：把「当前未提交工作树」整体当作候选快照（pack/add -A）审核或提交时，这些历史资源会一并进入；其 mtime 早于 2026-12-22 开工，不能归属本轮任何卡。
- 影响：越界/未授权文件风险；使提交范围不可复现。建议：复核只认 Wave 21 白名单路径，提交前排除这三组未跟踪目录（或由主控另行归档、不得随候选提交）。
- 备注：本轮 tracked 源码改动逐项可归到某张卡 Allowed Modules，未发现其它越界源码文件。

## 按任务抽查 AC 的 PASS 依据是否充分

| 任务 / AC | 报告结论 | 复核判定 | 依据与缺口 |
|---|---|---|---:|
| M21-BE-007 AC-1 | PASS（自动化，MOCK 桩） | **基本充分（限 MOCK）** | 23/23 通过（本复核复跑 23+BE-009 11=34 passed）；越界 `[#0]/[#99]`、缺编号、重复、跨分片、`[#2]` 不误绑均有断言；桩 LLM + 内存 citation，非契约级 |
| M21-BE-007 AC-2 | PASS（指定反例）+ 语义盲审 NOT_EXECUTED | **限定充分** | 6 类硬冲突正反对 + 预算主反例齐；只证明列出的硬冲突规则，报告已明示不宣称语义支持度，不能写成「语义正确」 |
| M21-BE-007 AC-3 | 部分 PASS（后端同源） | **不足以完整 PASS** | 只有 `ExplainService`→SQLite→读取同值 + 读路径 grep（READ_PATH_EVIDENCE.txt 是手写行号清单），无前端渲染/导出/e2e；R1 摘要必须保留「部分 PASS」字样 |
| M21-BE-009 AC-1 | PASS（合成） | **基本充分（合成）** | 11 条全过（复跑），`max_buffered<=750`、1/10/35s、共享 reconnect 缓冲、时间轴不压缩均有 METRICS 数字；假时钟非真机 |
| M21-BE-009 AC-2 | PARTIAL（D6 超限项 BLOCKED） | **自述一致** | 正常路径/计数 PASS 可采，超限丢弃策略/提示/计费未裁决已正确标 BLOCKED，不能当通过 |
| M21-BE-009 AC-3 | PASS（合成） | **基本充分（合成）** | 暂停恢复/停止积压/20 次开关麦/异常回收均有测试；无真机 |
| M21-FE-004 AC-1 | PASS（jsdom/MOCK） | **部分充分** | 12 条单测；覆盖新增两句/解释/追问；`mergeReconnectUtterances` 的短文本覆盖缺口见 R1-05 |
| M21-FE-004 AC-2 | PASS（jsdom/MOCK） | **部分充分** | 实时事件混入、代次、终态权重有测；不覆盖跨会重试用例；真双窗 NOT_EXECUTED（自述） |
| M21-FE-004 AC-3 | PASS（jsdom/MOCK） | **不充分** | R1-01（getCurrentMeeting 失败后重试死路）、R1-02（失败→切会→重试旧数据入新会）两条均击穿；12 条测试只覆盖 happy-path 的重试 |
| M21-FE-007 AC-1 | PASS（自动化，jsdom/MOCK） | **文案层充分，逐字段不充分** | 14 条全过（复跑 26 条含 FE-004）；「与实际请求字段相符」仅 DATA_FLOW_MATRIX 的静态源码对照，未做请求捕获（报告自注 NOT_EXECUTED）→ 只能算 UI 文案 PASS |
| M21-FE-007 AC-2/AC-3 | PASS（自动化） | **基本充分（静态/组件）** | cloud/local/mixed/custom 四类、URL 凭据剥离、localStorage 零写入有测；真实 Electron/网络 NOT_EXECUTED |

补充抽查（前批次）：M21-BE-004 AC-1 写「PASS（限同进程故障注入）」、AC-2 PARTIAL、AC-3 BLOCKED，限定词齐全可采；M21-INT-001 AC-4 已列 D1 BLOCKED，未把 D1 涉界算通过。未发现把整卡写成「通过」的越级表述——但 R1 摘要（§1）只用短句，读时须回各 REPORT 的限定语。

## 附：未进入问题清单的观察

- `WORK_STATE.md:57` 的「总目录计数 READY 22」与 BOARD 的 20 个 IN_PROGRESS/2 个 READY 口径不一致（ISSUE_CATALOG 22 行全为 READY 且 note 仍「2026-12-22 开工；待执行」），属主控台账未随批次同步，不列缺陷。
- `WAVE_21_R1_REWORK_REPORT.md` 之外无 R1 独立验算文件：见 R1-04。各卡 REPORT 的「自测非验收」声明齐全，正确。
