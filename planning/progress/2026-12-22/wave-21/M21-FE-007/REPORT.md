# M21-FE-007 明确云端数据发送范围 — 执行报告

- **任务号**：M21-FE-007（P1 · Frontend / Product · 工作组 E · 审查问题 19）
- **分支 / 基线 / 候选**：`develop` 工作区未提交（按指令不 commit / 不 push）；基线 `develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）；无独立候选 SHA
- **上游**：M21-FE-001（统一授权，工作区已含其未提交改动）、M21-FE-005 A（工作区已含其未提交改动）；D2=`OPEN`（不新增 IPC / 持久化授权 / 逐库同意）
- **关联裁决**：SSOT §4.5；13 号裁决 §2 隐私不变；16 号裁决 §2.3 热词隐私边界；Contract 02 §2.2 / §4.2 / §4.2.1；Contract 04 §1.2 / §1.3；Contract 05 §1.3
- **契约 / Schema / 开关 / 版本号 / 台账变更**：无

## 1. 修改范围 / 文件列表

| 文件 | 改动 |
|---|---|
| `frontend/src/components/meeting/PrivacyConsentModal.tsx` | 新增本次共享的「数据发送范围」模型与组件：`resolveAsrTarget/resolveLlmTarget/resolveEmbeddingTarget`（按 `settings.asr/llm/embedding` 动态判目标：cloud/local/custom/mock/unset + host）、`buildDataSendScopeRows`（7 类逐项：音频流、热词、文档分块、问题、证据、转写 / 阶段摘要、术语抽取）、`DataSendTargetSummaryList`、`DataSendScopeList`、`classifyServiceConfiguration`。重写首次监听弹窗文案：删除「仅本机处理」「仅向您主动配置的云端识别与大模型发送识别片段」旧句，改为「本地保存不等于本地处理」+ 当前服务配置目标 + 逐项范围（含本次监听相关与知识库操作两段）。弹窗可滚动 (`max-h-[92vh]`) 适配小窗。 |
| `frontend/src/components/help/HelpCenterModal.tsx` | 「隐私与安全」页签新增 `help-privacy-data-scope` 面板：当前配置分类、目标摘要、全部 7 类范围与「热词不发送文档正文≠所有链路不发正文」边界。 |
| `frontend/src/components/kb/DocumentManagerTab.tsx` | 文档页顶部新增 `kb-import-scope-card` 常驻提示：导入前请知悉（文档分块→当前 Embedding、术语抽取→当前解释大模型、当前目标、完整两行、热词边界）。 |
| `frontend/src/pages/KnowledgeBasePage.tsx` | 新增 `importScopeNotice`（仅组件内存 state）与 `importScopeAcknowledged`：首次点击「上传文档」/空态/选择文件按钮先出 `kb-import-scope-notice` 对话框（列出当前向量模型、当前解释大模型、文档分块/术语抽取与「热词不发送文档正文；但文档分块正文会发送」），确认后才打开文件选择器，取消不打开；同页二次直接选；不放 localStorage。拖拽悬停 `kb-drag-overlay` 增加目标提示。 |
| `frontend/src/pages/SettingsPage.tsx` | 「系统诊断与安全」顶部新增 `settings-data-send-scope` 卡片：当前服务配置、目标摘要、7 类完整清单（动态）、边界说明；改写热词设置说明为只限热词链路（不把「绝不外发文档正文」扩大为全链路）。 |
| `frontend/tests/wave21CloudDataScope.test.tsx` | **新增 14 条本卡测试**：7 类覆盖、旧文案移除、云端/本地/混合/自定义地址 4 类、URL 凭据剥离、热词开关两态、首次导入前说明（未开会直达、取消、二次、拖拽）、localStorage 零写入/重挂载重现、设置页与帮助中心面板。 |
| `frontend/tests/meetingPage.test.tsx` | 更新 1 条既有断言：`仅本机处理` → `privacy-consent-data-scope` + `本地保存不等于本地处理`（随文案修正，未删弱其它断言） |

未改：契约、Schema、默认开关、版本号、受保护基线、台账；未 commit/push。

**改动前预检**：`WORKSPACE_STATUS_BEFORE_THIS_CARD.txt`、`WORKSPACE_DIFF_STAT_BEFORE_THIS_CARD.txt`（当刻 HEAD=f337d8e；本卡只动上述文件，不碰其他卡改动）。详细逐项字段核对：`DATA_FLOW_MATRIX.md`。

## 2. 原问题复现 / 修复机制 / 旧版 vs 新版

- **原问题**：`PrivacyConsentModal.tsx` 原 L64 写「**仅本机处理**：转写记录、声纹特征与知识库均保存在您的本机」；L72-73 写「**外发透明可控**：仅向您主动配置的云端识别与大模型发送**识别片段**，热词严禁外发文档正文」。这与实际请求不符：`KBService` 上传/重建/重解析时把**文档分块**逐块发当前 Embedding (`backend/app/domain/kb/service.py:743-744` etc.)；解释 prompt 还发**前序上下文**和**知识库检索结果（证据）**（`explainer.py:319-326`）；纪要发全量转写/阶段摘要；术语抽取发文档分块摘录。
- **修复机制**：新增 `buildDataSendScopeRows(settings)` 7 行（`PrivacyConsentModal.tsx:222`）作为唯一文案源：`音频流`（16k/16bit/mono/40ms 双路）、`热词`（只发术语/标题，≤100词，不含文档正文，开关两态）、`文档分块`（正文全文含章节）、`问题`（追问/划词/所在段）、`证据`（文档名/版本/章节/原文摘录/编号）、`转写 / 阶段摘要`（前序上下文、全转写、阶段摘要）、`术语抽取`（分块摘录）。在 `PrivacyConsentModal`（首次监听前）和 `KnowledgeBasePage`/`DocumentManagerTab`（首次导入前，无需开会）分别展示；Setting/Help 全量可查。
- **按当前服务配置**：`resolve*Target` 由 `settings` 动态计算 - mock→本地模拟；`127.*`/localhost→本机服务；已知云域名→云端；其它 base_url→自定义地址；只显示 `URL.hostname`+port（剥 userinfo/query）。`config=cloud/local/mixed/custom` 均有测试。
- **旧版失败证据**：`RED_BEFORE.txt` — 新测试 14 条中 **13 failed / 1 passed (exit 1)**（旧文案无 `privacy-consent-data-scope`、无 `kb-import-scope-notice`、`设置页数据发送范围` 等）。
- **新版通过证据**：`TARGETED_TEST_AFTER.txt` — 1 file / 14 passed (exit 0)。

## 3. Acceptance Criteria 逐条

| AC | 状态 | 实际观察值 / 预期 / 结论 / 证据 |
|---|---|---:|
| **AC-1** 首次未开会直接导入也能在发送前看到说明。监听、导入、重建、术语抽取、追问和生成纪要的信息与实际请求字段相符 | **PASS（自动化，jsdom/MOCK）** | `wave21CloudDataScope.test.tsx`：未开会直接 render `KnowledgeBasePage` → `kb-import-scope-card` 在文档页可见；点 `kb-upload-btn` → `kb-import-scope-notice` 先于文件选择器出现，`HTMLInputElement.click` 0 次，确认后 1 次；取消不打开。`privacy-consent-data-scope` 下 7 个 `privacy-send-scope-*` 行逐项文字：16 kHz/16 bit/单声道 PCM、40 ms 帧；最近 3 段原文、更早段摘要、文档名/版本/章节/原文摘录、划词选中内容、文档分块摘录等；详见 `DATA_FLOW_MATRIX.md`（逐项源码行）。**未实际网络抓包 → NOT_EXECUTED**（静态字段核对）。 |
| **AC-2** 云端、本地、混合和自定义地址均测试。区分本地保存与外部处理，说明热词不传文档正文，不能把它扩大为所有链路都不发正文 | **PASS（自动化）** | `wave21CloudDataScope.test.tsx`：cloud→3 目标 `云端`+dashscope host；local→`本机服务`+127.0.0.1；mixed→ASR云端/LLM本机；custom→`自定义地址`+host；`privacy-config-kind` 对应 云端/本地/混合/含自定义地址；URL 凭据 `alice:super...@host?api_key=` 不出现在 text；`本地保存不等于本地处理` 可见且旧「仅本机处理」无；hotwords 开启/关闭两态 + 「不发送文档正文」只在热词行并附「不把热词边界扩大为所有链路」。 |
| **AC-3** 界面和证据不含密钥、URL 凭据或真实会议内容。新增同意范围或持久化行为必须先裁决 | **PASS（自动化）** | `wave21CloudDataScope.test.tsx` URL 凭据只显示 hostname；测试全用合成 `合成知识库`/`通义千问 Plus` 无真实内容；`localStorage.length===0`（首次监听、导入弹窗后）、重挂载仍重现→无持久化；无新增 consent checkbox/新 IPC，原有 `privacyConsentAccepted` 未动；D2 未裁决→未新增同意范围。 |

**整体**：AC-1/2/3 自动化 PASS（14 条本卡 + 50 条相关 + 383 条全量 jsdom 通过）；真实 Electron 真机、真实网络请求逐字节捕获 `NOT_EXECUTED`，不宣称整卡生产验收通过。

## 4. 测试命令 / 退出码 / 结果

完整表见 `COMMANDS.md`。摘要：

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `npm --prefix frontend test -- tests/wave21CloudDataScope.test.tsx`（修前） | 1 | 13 failed / 1 passed (14) — `RED_BEFORE.txt` |
| `npm --prefix frontend test -- tests/wave21CloudDataScope.test.tsx`（修后） | 0 | 1 file / 14 passed — `TARGETED_TEST_AFTER.txt` |
| 6 个相关文件（本卡+meetingPage+productTour+knowledgeBasePage+m6Phase3+wave15） | 0 | 6 files / 50 passed — `RELATED_TESTS_AFTER_FINAL.txt` |
| `npm --prefix frontend test -- --testTimeout=20000` 全量 | 0 | **65 files / 383 passed (383)** — `FULL_TEST_AFTER_LONG_TIMEOUT.txt` |
| `npm --prefix frontend test` 默认 5s 全量 | 1 | 偶发 5s 单测超时（非断言，每次不同文件；3 回 3/2/2 failed）；单跑 3 files /11 passed 全过 — `FULL_TEST_FAILURES_RETRY.txt` |
| `npm --prefix frontend run typecheck` | 2 | 仅既有 2 条 electron-updater TS2307（M21-OPS-001 基线）— `TYPECHECK_AFTER.txt` |
| `npm --prefix frontend run build:renderer` | 0 | built 32.97s，仅既有 chunk warning — `BUILD_RENDERER_AFTER.txt` |
| `python tools/check-architecture.py` | 0 | 5 checked / 0 violations — `ARCH_OUTPUT.txt` |
| `git diff --check` | 0 | 无输出 — `GIT_DIFF_CHECK.txt` |

**真实组件 / 模拟组件 / 未执行**：自动化均为 jsdom + mock apiClient（MOCK）。截图用 Vite 预览页 + 实际 React 组件 + 合成 settings（UI-RENDER）；**未执行**真实 Electron 窗口、真实后端/网络抓包、真实云端凭据联调。`SKIPPED: 0`。
**截图**：`screenshots/` 下 10 张 + README（privacy/import 各 light/dark 1440×900 + light/dark 1024×640，settings light/dark 1440×900）。

## 5. 回滚 / 数据兼容 / 遗留风险 / 待 Reviewer

- **回滚**：纯前端文案/组件，无 Schema/存储/开关。`git checkout -- frontend/src/components/meeting/PrivacyConsentModal.tsx frontend/src/components/help/HelpCenterModal.tsx frontend/src/components/kb/DocumentManagerTab.tsx frontend/src/pages/KnowledgeBasePage.tsx frontend/src/pages/SettingsPage.tsx frontend/tests/meetingPage.test.tsx` 并删 `frontend/tests/wave21CloudDataScope.test.tsx`、`planning/progress/2026-12-22/wave-21/M21-FE-007/` 即回基线。无数据迁移。
- **遗留风险 / 待 Reviewer**：① 目标分类为前端启发式：自定义非回环 host 一律「自定义地址」，不判断真云/内网；与设置不同步时会按当前 store 渲染。② `DataSendScopeList` 文案为静态由 `buildDataSendScopeRows` 生成，若后端新增请求字段需同步；本卡已按当前源码逐项 `DATA_FLOW_MATRIX.md`。③ 首次导入说明的 acknowledged 是 page 组件 state（换页/重挂载重现，符合「不持久化」）；拖拽路径靠 `kb-drag-overlay` 文案提示、未弹确认框（避免破坏既有拖拽上传流程与原有测试）——Reviewer 需确认「首次导入前可见」判据。④ 全量默认 5s 超时为环境并发偶发（单跑全过 + 20s 全量 383 全过）。⑤ 未执行真实 Electron/网络抓包。
- **待 Reviewer 核验**：复跑 `wave21CloudDataScope.test.tsx` 14 条 + `related`；确认未动契约/Schema/开关/版本号/台账；确认 diff 仅 5 个允许源码文件 + `meetingPage.test.tsx` 断言 + 新测试 + 本目录。
- **候选状态**：以上为本地工作区未提交候选自测，非独立复核结论，不宣称整卡生产验收通过。
