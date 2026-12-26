# Wave 23～27 三批退修与独立交付复审

2026-12-26 · [原评审](../wave-23-27-delivery-review/REVIEW.md) · [新裁决](../../../ccr/CCR-028-wave23-27-remediation.md) · [验证记录](GATES.md) · [新旧对跑](PROBES.md) · [使用和回退](GUIDE.md) · [PR 草稿](PR_DRAFT.md)

**结论　原 22 项在本地合成样本及离线交付范围内通过复核，保留两个独立源码候选。生产验收仍未通过。** 按原分级为 3 项阻断、13 项高、6 项中。下表沿用本次交付评审的编号，区分早期 Wave 23-R1 的 12 项。未宣布现有规则能覆盖任意自然语言。

| 交付单元 | 复核结果 | 不在这次签收范围内 |
|---|---|---|
| Wave 23 · `c431167` | 会中解释、查历史、纪要、计量与删会保护已接入常规代码。可单独还原及测试 | 服务商实际响应、实际费用、隐私告知和双窗真机。未实施 T5 的「问本会」「接着问」 |
| Wave 24～27 · 叠加至 `223bb65` | review 模式历史页可生成需求对照、决策追踪、验收草稿与本次会前提纲。两个 MCP 提示另行显式选择 | 普通包不开放评审。不能确认真实工程影响，没有自动执行测试，没有长期写入、真实 MCP 客户端或安装包验证 |

## 第一批 · 阻断和可信度，7 项

| 编号 | 核验后的行为 | 关键用例 |
|---|---|---|
| B01 阻断 | [主备资格](../../../../backend/app/providers/openai_compat.py)与[解释流](../../../../backend/app/domain/explain/explainer.py)区分完成、未定和格式错误。202、非预期成功码、鉴权失败、错误事件与嵌套数组均不能触发备用。局部投递超时不重发模型请求 | [协议正反例和发送次数](../../../../backend/tests/test_wave23_protocol_regressions.py#L69)。明确空答、模型超时和可确认缺段仍允许一次受控切换 |
| B02 阻断 | [删会失效](../../../../backend/app/domain/explain/service.py#L295)覆盖等待检索、主备、追问、队列、延时和纪要阶段。删除成功后，原任务不再发新请求、发布正文、回写或向同 ID 新会记账 | [迟到、跨会、同 ID 和删除失败](../../../../backend/tests/test_wave23_task_lifecycle.py#L96)。已到达对端的请求无法撤回 |
| B03 阻断 | [核验器](../../../../backend/app/domain/explain/evidence.py)保留主体、金额档、原始条件、日期和例外。问 200 元订单时 100 元行的 7 天不能作答。完整对应的 30 天仍可显示 | [换序与读回](../../../../backend/tests/test_wave23_grounding_regressions.py)、[解释、选中内容和卡片](../../../../backend/tests/test_wave23_statement_boundaries.py#L11)。核对增量、终稿、SQLite、GET 与重启。重启后不凭持久化正文重建核验资格 |
| H01 高 | [分包缓冲](../../../../backend/app/domain/explain/fact_stream.py)在发出主张前检查后续出处，普通讨论仍可流式。高风险表述可能延后到分区结束 | [按字符和两段切分](../../../../backend/tests/test_wave23_statement_boundaries.py#L54)。额外核对 2,302 个切点，无已知问题正文提前流出 |
| H02 高 | [纪要出处](../../../../backend/app/domain/v1enh/summary_evidence.py)先识别英文边界，再按中文紧凑形式识别。四模板单窗及分窗均清除未证实说法，无法安全隔离时中止替换并保护旧稿 | [单窗和分窗](../../../../backend/tests/test_wave23_statement_boundaries.py#L80)。中英文 PRD、说明书条款、伪造表格和普通任务、真实年度规则均有对照 |
| H03 高 | 异版冲突比较分别识别主体、范围、动作和取值。「改为」「已调整为」按相同口径比较，仍须对上证据原文 | [跨版本及不同客群](../../../../backend/tests/test_wave23_grounding_regressions.py#L94)。同名文档的 7 天和 30 天不得择一认作唯一答案 |
| H13 高 | [模型流](../../../../backend/app/providers/openai_compat.py)独立接收已知累计用量。[纪要](../../../../backend/app/domain/v1enh/summary.py)保留部分用量和异常前记录，分次分阶段结算 | [错误帧、断流、空答、主备和多窗](../../../../backend/tests/test_wave23_protocol_regressions.py#L118)。不把本地估算当实云账单 |

## 第二批 · 业务判断，7 项

| 编号 | 核验后的行为 | 关键用例 |
|---|---|---|
| H04 高 | [旧值匹配](../../../../frontend/src/review/requirementEvidence.ts)纳入标题、前置客群与限定。非会员旧值不能作为会员旧值 | [同范围与异范围](../../../../frontend/tests/wave24EvidenceRegression.test.ts#L14)。额外 12 组中 10 组拒绝跨范围，2 组保留正确旧值 |
| H05 高 | [审批识别](../../../../frontend/src/review/decisionPhrases.ts)区分建议、否决、未批与已批。未获批不替代生效值，不生成确定预期 | [提纲、决定和草稿对照](../../../../frontend/tests/wave25ScopedDecisions.test.ts#L16) |
| H06 高 | [决策时间线](../../../../frontend/src/review/decisions.ts)保留整句的适用条件。同一对象、同一范围才允许替换或销案 | [前后置范围、部分回答和多客群](../../../../frontend/tests/wave25ScopedDecisions.test.ts#L71) |
| H07 高 | [统一分析入口](../../../../frontend/src/review/report.ts)只计算一份决策状态。明确撤回的规则降为待确认，同步提供原话和撤回证据，同句其他决定仍可用 | [撤回以及无明确对象的对照](../../../../frontend/tests/wave24Lifecycle.test.ts) |
| H08 高 | [冲突分析](../../../../frontend/src/review/requirements.ts)按范围和计量维度分组，检查同侧不一致与上下界不相容 | [三句 6 种顺序、单位及区间](../../../../frontend/tests/wave24Lifecycle.test.ts)。下限 50、上限 100 和 200 仅两条上限冲突 |
| H09 高 | [临界值](../../../../frontend/src/review/requirementEvidence.ts)把比较符和等值括注作为一个约束。「100 元以下（不含 100 元）」不再拆成相反预期 | [含与不含、重复数字和多阈值](../../../../frontend/tests/wave24EvidenceRegression.test.ts#L55) |
| H10 高 | 保留对象编号，限制单条候选数、字数与检查量，超出总输出预算整次失败 | [400 条变更和 1,600 条规则](../../../../frontend/tests/wave24EvidenceRegression.test.ts#L106)。旧值合计从 11,995,600 降至 6,690 字符，400 条均匹配自己的产品。[时延、内存和取消](PROBES.md) |

J6-A 已落实到[用户可见说明](../../../../frontend/src/review/ReviewResults.tsx)。技术检查建议及用例草稿均基于会中原话，未读仓库、接口依赖或测试结果。受影响模块和预期仍需要研发确认。

## 第三批 · 用户操作与数据最小化，8 项

| 编号 | 核验后的行为 | 关键用例 |
|---|---|---|
| H11 高 | [历史页](../../../../frontend/src/pages/HistoryPage.tsx)和[选会器](../../../../frontend/src/review/SourcePicker.tsx)共用主会选择。A → 下拉 B → 左栏 A 后只读取 A 转写 | [页面级组合](../../../../frontend/tests/wave27HistoryReview.test.tsx)及[浏览器与本地 API](../../../../e2e/wave27_review_browser.cjs) |
| H12 高 | [独立 MCP 提示](../../../../backend/app/review_mcp.py)首次只返回出处与覆盖。敏感行整行排除。明确选会、同进程 120 秒单次凭证、本机逐次预览及确认后复查版本，才给允许摘录 | [范围、敏感行、时效和重放](../../../../backend/tests/test_wave27_review_mcp.py#L445)。两提示各核查 19 份合成纪要，真实 Windows 确认框未测 |
| M01 中 | [方向核对](../../../../backend/app/domain/v1enh/summary_evidence.py)保留「7 天缩短至 30 天」的发言原话，显示方向矛盾与待核对，移除证明图标 | [期限和小数金额](../../../../backend/tests/test_wave23_statement_boundaries.py#L42) |
| M02 中 | 需求与决策按同一表述检查全部关键词。MCP 在单行检查全部词，英文标识符有边界 | [退款 上限、API 与 OpenAPI](../../../../frontend/tests/wave25ScopedDecisions.test.ts#L124)、[纪要检索](../../../../backend/tests/test_wave27_review_mcp.py#L497) |
| M03 中 | [工作区](../../../../frontend/src/review/ReviewWorkspace.tsx)只随相关来源或连接变化重置。A 的迟到纪要不能清除 B 的草稿 | [迟到更新及真实失效](../../../../frontend/tests/wave27HistoryReview.test.tsx) |
| M04 中 | [预算](../../../../frontend/src/review/sources.ts)先按目录预检，再按实读复核。5 个 GET 接入取消，读取、分析与复查受期限保护，展示、预览和复制前复读资料 | [预算、取消和超时](../../../../frontend/tests/wave27Workspace.test.tsx)。已知 6,001 句或 401 片段下零正文请求。删除合成会议后第二次复制被拒 |
| M05 中 | 纪要摘录展示覆盖、后文和截断提示。可判定的相邻撤回与修订一起预览。归属不清、敏感修订、窗口不足时只给出处 | [后续修订与覆盖](../../../../backend/tests/test_wave27_review_mcp.py#L487)。保持“线索”定位，不能据此确认最终决定 |
| M06 中 | [查历史](../../../../backend/app/domain/explain/asker.py)同会最多 2 项，超限入库前 422。总计 60 秒，默认正文空闲 15 秒，原始和渲染输出分别限 8,192 字符 | [共享并发、慢输出、停止与退出](../../../../backend/tests/test_wave23_task_lifecycle.py#L403)。单个窗口断开不取消另一窗任务 |

## 独立性和返工过程

三名未参与对应实现的复核者分别检查会中可信度、会后业务与交互、MCP 授权与修订。复核者只读代码和运行合成探针，修正由实现方完成。另从本地基线和补丁重建两份源码，核对 Git 对象、分支交集、普通构建及候选构建。各轮失败记录见[门禁](GATES.md)。

- 会中复核发现正常讨论及有效年度清零出处可能被替换。全量测试随后暴露 `prd_review` 模板名误报。修正词界后再次独立复核，又发现英文出处粘连，追加 29 项自动化测试。最后一轮 9 种中英文伪出处各测单窗和分窗，18/18 被拦，10/10 普通正例保留。普通表格保留，伪出处表格拒收。
- 会后复核用实际规则模块复测 114 个定向样例，另核客群与迟到更新。组件测试为 jsdom 替身，另跑 Chromium、Worker、鉴权 FastAPI 和临时 SQLite 的完整操作，剪贴板用内存替身。
- MCP 复核覆盖拒绝、过期、变更后文或时间、预览中失效、无关修订及过长预览。确认动作与时钟使用替身。短句本身以三个英文句点收尾时仍可能按截断处理，牺牲部分召回。

## 生产差距与裁决状态

1. **生产开放前必须补证。** S14 未获授权。模型兼容性、断网与费用、两窗、声卡、实际告知、真实客户端和真实确认框均无本轮实测结论。兼容端若缺少可确认终态，可能少展示内容。不得通过放宽准入解决未核实的兼容问题。
2. **候选与正式构建需分开。** 普通构建未加载评审功能。合并树的 Vite 源码映射和 PyInstaller 的模块收集仍可能带入相关代码。常规包用 Wave 23 独立树构建并另验安装产物。
3. **知识与权限边界仍在。** 本地规则对省略、跨页、复杂条件和非标准用语仍可能漏判或误拒。建议以获准的脱敏标注集分开评估误证、拒答、撤回漏判和召回。现有资料接口不保证逐条返回模拟标志，不能据此证明资料全部来自真实业务。原八工具仍可按原权限读转写和纪要，J5 仅保护两个新增提示。
4. **J4-B 产品已选，技术另审。** [OD-048](../../../OPEN_DECISIONS.md) 保持 OPEN。[存储草案](../../../ccr/CCR-029-confirmed-memory-draft.md)未实施，跨会提纲仍按本次所选资料重建。没有预建表、迁移或新增确认写口。
5. **没有新增需立即重选的 J 项。** 本次只完成本地代码、测试和复审。未创建远程 PR、推送、合入、启用、打包安装程序或发布。
