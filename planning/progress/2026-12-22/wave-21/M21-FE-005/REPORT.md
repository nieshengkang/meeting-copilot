# M21-FE-005 纪要入库防误覆盖与复制反馈 — 执行报告（A 部分）

- **日期**：2026-12-22 · **工作组**：E · **角色**：Frontend
- **任务卡**：[M21-FE-005](../../../../issues/wave-21/M21-FE-005.md)（P1，审查问题 11）
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- **候选**：当前工作区未提交改动（按指令不 commit / 不 push，无候选 SHA）
- **上游**：M21-OPS-001 的 `frontend/package-lock.json` 修正已在工作区，本卡未改；当前工作区其他卡改动未回退。
- **裁决边界**：D4 未裁决（[D1-D6_SCREENING.md](../D1-D6_SCREENING.md) 记 `OPEN`）→ 本卡只做 **A 部分**，**AC-3（B）记 `BLOCKED` 未实施**；沿用 Contract 05 §1.6 现行约定，不改同名覆盖策略。
- **契约 / Schema / 开关 / 版本号 / 台账变更**：无。

## 1. 改动文件（本卡）

| 文件 | 改动 |
|---|---|
| `frontend/src/pages/HistoryPage.tsx` | 新增 `writeTextToClipboard` / `clipboardCopyFailureMessage` 与 `DepositSnapshot` / `DepositFailurePrompt`（L93-150）；`handleCopySummary` 改为使用返回值型剪贴板结果，不可用 / 拒绝 / 成功分别反馈（L684-710）；重写 `handleDepositToKb`：`captureDepositSnapshot`（L1032）在点击时固定 `meetingId/title/contentMd/filename`，只选 `enabled === true` 的首个启用库（不再 `?? items[0]`），无启用库或列表失败时按既有约定复制，上传成功确认后才 `toast.success`，上传失败原因进入 `history-deposit-failure-dialog` 并给重试 / 复制 Markdown 手动导入 / 取消三个手动选择（L1045-1150）；`depositBusyIds` + `depositInFlightRef` 防重复上传（按钮 `disabled`/`aria-busy`，L1654 起）；新增沉淀失败手动选择 Dialog（L2342 起）与手动复制 textarea。 |
| `frontend/tests/wave21DepositFeedback.test.tsx` | **新增** 13 个本卡测试（474 行）：无启用库 0 上传 + 既有约定复制、剪贴板不可用 / 拒绝 / 成功、上传成功等待确认、上传失败原因 + 手动选择（重试 / 复制 / 取消）、重复点击单次上传、列表失败降级复制、单独「复制」三态、临时知识库桩的原文摘要 / 目标库 / 版本数、AC-2 两个切换场景。 |

未改：`frontend/src/components/kb/UploadConflictModal.tsx`、`frontend/src/services/apiClient.ts`（仅复用已有 `listKnowledgeBases()`、`uploadKbDocument(kbId, file, 'overwrite')` 参数，未改签名 / 默认值 / 契约）；未改契约 / Schema / 开关 / 版本号 / 受保护基线 / 台账；未 commit / 未 push。

> 证据文件（本目录）：`RED_BEFORE.txt`、`TARGETED_TEST_AFTER.txt`、`RELATED_TESTS_AFTER.txt`、`FULL_TEST_AFTER.txt`、`TYPECHECK_AFTER.txt`、`BUILD_RENDERER_AFTER.txt`、`ARCH_OUTPUT.txt`、`COMMANDS.md`。

## 2. 原问题复现与修复机制

- **原问题（基线）**：`HistoryPage.tsx:987`（基线行号）`const targetKb = items.find((kb) => kb.enabled) ?? items[0];` —— 全部知识库 `enabled: false` 时仍取 `items[0]` 并 `uploadKbDocument` 上传到停用库。`handleCopySummary` 用空 `catch {}` 吞掉剪贴板异常后仍 `setCopiedSummary(true)` + `toast.success('已复制会议纪要到剪贴板')`（复制失败仍提示成功）；`handleDepositToKb` 的 `catch {}` 同样静默，随后 `await handleCopySummary()` 再 `toast.info(...)`，失败原因不可见且可能连报两种成功。
- **修复机制**：
  1. **只选启用库**：`listItems.find((kb) => kb.enabled === true)`；没有启用库时 **不调用** `uploadKbDocument`（上传次数 0），按 Contract 05 §1.6 既有约定转 `handleDepositCopyFallback`。
  2. **剪贴板三态 + 失败可辨**：`writeTextToClipboard` 返回 `{ok:true}` / `{ok:false, reason:'unavailable'|'denied'|'error'}`；`unavailable`（navigator.clipboard 不存在）→「剪贴板不可用…」、`denied`（writeText 拒绝，NotAllowedError/SecurityError）→「剪贴板访问被拒绝…」、成功 → `toast.success('已复制会议纪要到剪贴板')`。失败绝不 `setCopiedSummary(true)` / `toast.success`；复制失败弹 `history-deposit-failure-dialog`，内置只读 textarea `history-deposit-manual-text` 供手动选择正文。
  3. **确认写入成功后才提示**：`await uploadKbDocument` 成功返回且 `status` 非 `failed`/非未就绪（`status==='failed'` 或非 `ready` 抛错）才 `toast.success` 一次；`toast.info` 不出现，剪贴板不触碰 —— 不同时报两种成功。
  4. **上传失败原因可见 + 手动选择**：`catch (err)` 用 `formatError(err)`（`[CODE] message`）写 `depositFailure.message` 并 `toast.error('沉淀失败：' + message)`，打开 `history-deposit-failure-dialog`：显示 `上传到知识库「启用库」未成功：<原因>`，并提供 `history-deposit-retry-btn`（`handleDepositRetry` 用原 snapshot 重试）、`history-deposit-copy-btn`（复制 Markdown 手动导入）、`history-deposit-cancel-btn`（取消）。
  5. **AC-2 同一会议快照**：`captureDepositSnapshot()` 在点击瞬间捕获 `meetingId/title/contentMd/filename`，后续 `listKnowledgeBases` / `uploadKbDocument` 的 await 之后只用 snapshot，不读 `selectedMeeting/summary` 活值；`depositBusyIds` 按 meetingId 各自计数，`depositInFlightRef` 同会议防重复点击。切换历史会议后上传的 File 名 = A 的标题 `.md`、正文 = A 的 `summary.content_md`。
  6. **不碰 D4 B**：`conflict_policy='overwrite'` 与「首个启用库」的现行约定原样保留；未新增同名询问 / 保留新版本 / 按会议 ID+日期文件名。
- **旧版失败证据**：`RED_BEFORE.txt` — 13 条中 **8 failed / 5 passed（exit 1，17.41s）**。典型：`expect(api.uploadKbDocument).not.toHaveBeenCalled()` 失败（旧版对全停用库仍上传 `kb_disabled`）；剪贴板不可用/拒绝在旧版仍 `toast.success`；上传失败无 `history-deposit-failure-dialog`/按钮；`upload 传入参数` 等。旧版已通过的 5 条为回归保护（有启用库时选启用库、上传成功的 await 顺序、临时知识库桩、AC-2 两场景——旧闭包本已持有旧快照，本卡用显式 snapshot 保持）。
- **新版通过证据**：`TARGETED_TEST_AFTER.txt` — **1 file / 13 passed（exit 0，10.28s）**。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察值 / 预期 / 结论、证据 |
|---|---|---|
| **AC-1** A 无启用库时上传次数为 0，剪贴板不可用、拒绝、成功分别正确反馈，上传失败原因可见，不同时报两种成功 | **PASS（自动化，jsdom/MOCK）** | `wave21DepositFeedback.test.tsx`：`AC-1 无启用库时…` — `listKnowledgeBases` 返回仅停用库时 `uploadKbDocument` 0 次、`writeText` 收到 `SUMMARY_A.content_md`、`toast.info` 1 次且 `toast.success`/`toast.error` 0 次（`已复制纪要 Markdown 内容…`）。不可用：无 `navigator.clipboard` → `toast.error` 含「剪贴板不可用」且 `toast.success` 0、`history-deposit-failure-dialog` textarea 值=原文；拒绝：`NotAllowedError` → 含「剪贴板访问被拒绝」且成功 0；成功：`toast.success` 恰 1 次（`已复制会议纪要到剪贴板`）。上传失败：`ApiClientError('文档解析失败：正文为空',422,'DOC_PARSE_FAILED')` → dialog 文本含 `DOC_PARSE_FAILED` 与原文原因、有 retry/copy/cancel 三按钮、`toast.success` 0。成功路径：`upload` resolve 前 `toast.success` 0；resolve 后恰 1 次「已将纪要沉淀至知识库「启用库」」且 `toast.info` 0、`writeText` 0 次。临时知识库桩：`docs.length=1`、`contentMd=SUMMARY_A.content_md`、`filename=会员积分V3评审.md`、`version=V1`，`upload` 以 `kb_enabled` / `overwrite` / 原文 File 调用。另有重复点击仅 1 次 upload、列表失败降级复制、单独「复制」三态均通过。 |
| **AC-2** A 保存期间切换历史会议，上传的标题与正文始终归属同一会议 | **PASS（自动化，jsdom/MOCK）** | 同文件 `AC-2 保存期间切换历史会议…`：点击 A 沉淀后 `listKnowledgeBases` 的 deferred 未决，`fireEvent.click` 切到 B（`history-selected-title` 显示「订单退款流程评审」、B 摘要加载完）再 resolve → `upload` 的 File `name='会员积分V3评审.md'`、文本=`SUMMARY_A.content_md`（`A 正文：积分滚动 12 个月到期`）、≠ `SUMMARY_B.content_md`，且只 1 次调用。`AC-2 上传在飞期间…`：`uploadKbDocument` pending 时切 B → 已提交 File 同上。两条测试在 `RED_BEFORE.txt` 也通过（旧实现闭包固定旧值），是新增显式 snapshot 后仍成立的回归证据；未把旧版不在场的缺陷算成已复现。 |
| **AC-3** B 裁决后测试两次同名会议、同名 PRD、文件名清洗后碰撞、重复沉淀同一会议和取消操作，未经明确授权不覆盖文档。未裁决标 BLOCKED | **BLOCKED** | D4 未裁决（`D1-D6_SCREENING.md` D4=`OPEN`：「做 A 部分，禁止默认更改同名策略」；`WAVE_21_PLAN.md` §3 D4：B 不得直接实施）。**B 未实施**：未改 `conflict_policy='overwrite'` 现行约定、未加同名询问/保留新版本、未替换按会议 ID+日期文件名、未动 `UploadConflictModal.tsx`。B 的两次同名会议/同名 PRD/清洗碰撞/重复沉淀/取消测试均 **NOT_EXECUTED**。整卡不按通过。 |

## 4. 测试命令 / 退出码 / 结果

详见 `COMMANDS.md`。摘要（2026-12-22，工作目录 `F:\chongwu-projects\meeting-copilot`，Windows 10.0.26200 · Node v22.23.2 · vitest 3.2.7）：

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `npm --prefix frontend test -- tests/wave21DepositFeedback.test.tsx`（修复前） | 1 | **8 failed / 5 passed (13)**，17.41s（`RED_BEFORE.txt`） |
| `npm --prefix frontend test -- tests/wave21DepositFeedback.test.tsx`（修复后） | 0 | **1 file / 13 passed**，10.28s（`TARGETED_TEST_AFTER.txt`） |
| 6 个相关文件（含 HistoryPage 既有测试） | 0 | **6 files / 37 passed**，17.37s（`RELATED_TESTS_AFTER.txt`） |
| `npm --prefix frontend test` | 0 | **60 files / 334 passed**，106.51s（`FULL_TEST_AFTER.txt`；开工前其他卡 59/321 → +1 file/+13） |
| `npm --prefix frontend run build:renderer` | 0 | `✓ built in 17.00s`，仅既有 chunk>500kB 警告（`BUILD_RENDERER_AFTER.txt`） |
| `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 的 2 条 TS2307 `electron-updater`（`electron/main.ts:250`、`tests/wave18Updater.test.ts:3`），本卡 0 新增错误（`TYPECHECK_AFTER.txt`） |
| `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations（`ARCH_OUTPUT.txt`） |
| `git diff --check` | 0 | 无输出 |

- 边界：全部测试为 **MOCK**（jsdom + mock apiClient / mock clipboard / 测试内临时知识库桩），非真实网络、非真实 SQLite/LanceDB、非真实 Electron。`SKIPPED`: 0；无 warning 计入通过。
- 本卡未改后端，未跑 backend/pytest、E2E。

## 5. 未验证项（NOT_EXECUTED）

- 真实 Electron 窗口下系统剪贴板权限（不可用 / 拒绝 / 成功）与系统权限弹窗 —— `NOT_EXECUTED`（jsdom mock）。
- 真实临时知识库（真实 SQLite/LanceDB）上的原文摘要、目标库、版本数核对 —— `NOT_EXECUTED`；本卡仅 `MOCK` 临时知识库桩，且 WAVE_21_PLAN §6 的真实数据库验收另属集成 / 独立复核。
- 真实后端 `uploadKbDocument` / `listKnowledgeBases` 链路、真实网络、真实 Windows 桌面 —— `NOT_EXECUTED`。
- `npm --prefix frontend run typecheck` 完整通过：被 M21-OPS-001 既有 `electron-updater` TS2307 阻塞（2 条为基线，全量见 `TYPECHECK_AFTER.txt`）；`npm --prefix frontend run build` 的 electron 段同受此阻塞，本卡只跑 `build:renderer` 通过。
- 独立 Reviewer 复核 —— 未执行，待按 `WAVE_21_PLAN.md` §7 移交。

## 6. 回滚 / 数据兼容 / 遗留风险 / 待 Reviewer

- **回滚**：本卡为纯前端 `HistoryPage.tsx` + 新测试文件 + 本目录证据，无 Schema/存储/开关/迁移。恢复 `frontend/src/pages/HistoryPage.tsx` 到基线 `git checkout -- frontend/src/pages/HistoryPage.tsx` 并删除 `frontend/tests/wave21DepositFeedback.test.tsx` 与 `planning/progress/2026-12-22/wave-21/M21-FE-005/` 即回前态（不影响其他卡）。保留手动导出；不改动已生成版本、不批量改名。
- **数据兼容**：无数据变更。上传仍按现行 `conflict_policy='overwrite'`，与 Contract 05 §1.6 一致。
- **遗留风险 / 待 Reviewer**：① 剪贴板异常类型归类依赖 `error.name`（NotAllowedError/SecurityError → 拒绝，其余 → 通用错误）；Electron 的权限拒绝可能为其他 name，会走通用 `复制纪要失败：<message>`，仍不误报成功。② `uploaded.status` 非 `ready` 的路径按失败处理为防御，当前后端同步上传恒 `ready`。③ 失败 Dialog 的 `depositFailure.snapshot.contentMd` 含纪要原文（内存态，不落盘、不新增持久化）。④ AC-2 的旧版通过属回归；若 Reviewer 认为需构造旧版失败需另议。⑤ 同卡只做了 A；B 的决策见 AC-3 BLOCKED。
- **待 Reviewer 核验**：按总计划 §7 独立复跑 13 条与相关文件；确认未动 `UploadConflictModal.tsx`/`apiClient.ts`/同名策略；确认无越界文件；复跑 `git diff --check` 与 `check-architecture.py`。

**候选状态声明**：以上为本地工作区未提交候选的自测，非独立复核结论，不宣称整卡生产验收通过。
