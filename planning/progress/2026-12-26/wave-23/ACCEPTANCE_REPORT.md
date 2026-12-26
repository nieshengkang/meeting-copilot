# Wave 23 第一批 · 离线验证与评审记录

**2026-12-26 · 工作区候选，未合并、未启用、未发布。** 基于 `develop@b35d638`，分支 `feat/wave23-agent-trust-core`。候选为本地未提交改动。授权以 [CCR-026 的增补批复](../../../ccr/CCR-026-wave23-agent-trust-draft.md) 为准。[25 号产品裁决](../../../../docs/01-prd/25-Wave23-会中回答与纪要引用增量裁决-v1.0.md) 记录此前仅完成产品选择的时点。

## 交付范围和影响

- **T1 查历史**　空库与零有效命中走本地固定文案。空库不调向量。零命中保留已发生的向量消耗。两者均不调回答模型、不为该回答写入 LLM 费用。检索故障单独报错。已开始的模型调用根据实际已知输入和原始输出计量。
- **T2、T3 引用与事件**　受保护区按完整事实和实际送模窗口判断。缺号不补，证据不足不展示原断言。其他区块维持流式。已核对的实时事件可带 `citation_policy="checked_v1"`。终态覆盖临时文本。持久记录不回填新标识。前端分别显示正文引用与其余候选。
- **T4 来源与上下文**　主窗和浮窗绑定点击时的卡片。手动解释保留全部新增内容。滚动部分最多 11 段、600 字符，优先最近的完整发言。三处告知区分主、备模型和向量模型的接收内容。
- **T6 纪要**　仅允许本进程曾核验且当前仍能核对的原出处。最多 2,048 份内存凭证，按写入顺序淘汰。重启、淘汰、删库、换版后不猜测，不补发检索。无依据的历史对比不生成。错误项替换，难以隔离时失败保旧。普通内容可归纳，显式历史引用要求完整摘录。未答提示不能因同前缀、零命中或无依据的 QA 消失。
- **T7、T8 隔离与隐私**　重生成与新段共享两路并发。重生成按原段互斥，排队不混入新段合并。保留成功原稿直至替换。已可能送达的受保护请求不由网络层隐式重发。保留原配置的解释备用尝试，追问无自动备用。限制上游错误、网络日志和客户端事件日志内容。
- **范围保持**　无新增 REST 路由、WS 事件类型、数据库迁移、环境变量、依赖或生产开关。Schema v8、默认八项 MCP 工具。T5 两支未实现。未操作生产库、实际会议、外部服务或发布渠道。

## 任务及验收覆盖

按 [规划 §4](../../../WAVE_23_PLAN.md) 编号对照。[任务卡索引](../../../ISSUE_CATALOG.csv) 中的 REVIEW 表示待评审，不表示已获准集成或实测。

| 任务 | 范围 | 本轮证据及限制 |
|---|---|---|
| M23-GOV-001 | S00 | 技术方案 A、契约 01/04/05、UI、测试矩阵和工程索引已同步。T5 保持待审。 |
| M23-QA-001 | S01～S10、S13 | [固定集](../../../../tools/eval/wave23_cases.jsonl) 与 [评分器](../../../../tools/eval/check_wave23.py) 读取实际 JUnit，缺例、失败、跳过或缺少指定模板均不能通过。[逐例结果](M23-QA-001/CASES.md) 按编号列出。全拒答、全放行、跨卡替换用例有反向评分测试。 |
| M23-BE-001 | S01、S05 | W23A01～08。空库、零命中、超时、网络、存储、缺库、缺索引、空答分别验证。写入成功后广播异常不能将问答终态改为失败。 |
| M23-BE-002 | S02、S03 | W23F01～24。核对主体、例外、比较、比例、单位、日期、否定、版本、表格、缺号、多引、窗口。增补列顺序和括号内否定。 |
| M23-BE-003 | S01～S05 | W23D01～04 与原流式回归。跨包编号、独立尾随编号、超长单元和异步屏障。首条正确事实可提前显示，后续错误事实不外露。 |
| M23-BE-004 | S06 | W23C01～03。另以 600 次定稿回调验证自动调用为零、手动一次覆盖、重复触发无新段。第 601 句单独成段，发送内容保留第 600 句而无第 1 句。 |
| M23-BE-005 | S09 | W23S01～08。四模板、跨窗、错误来源、未答、冲突、保旧和部分消耗。另以 [ASGI 集成测试](../../../../e2e/test_wave23_summary_evidence.py) 检查原出处、人工版本和重启缺证。 |
| M23-FE-001 | S08 | W23P01～02。基础确认、帮助与诊断的目标说明，地址判断及敏感参数隐藏。 |
| M23-FE-002 | S05、S07 | W23D05～08、C05～08。先到终态、迟到增量、短终稿、切会、原卡与新划词。使用 Vitest 和事件回放。 |
| M23-FE-003 | S03～S05、S07 | W23P04 与附加用例。未知策略、失败残文、候选和实际引用分开，预览失效、同分块多版本歧义。 |
| M23-BE-007 | S05、S06 | W23C04。两路受控占用、同一旧段三次重生，三段待处理不合并，第四段仅合并新段。失败保留原文、反馈和旧稿。 |
| M23-INT-001 | S01、S08、S10 | W23P03、P05～08。原始信封和上游错误隔离，断流后本机测试服务计数，原始消耗。另核对向量查询字段、主备输入相同、未成段转写不夹带。 |
| M23-QA-002 | S01～S10、S13 | 跨进程 Mock E2E、缺失和错误鉴权、跨会拒绝、扩展路由 404、MCP 八工具、本机 [SQLite 往返](M23-QA-002/STORAGE_ROLLBACK.md)。[旧版与新版问答事件](../../../../e2e/wave23_compat.py) 各向另一版的真实 TS store 回放 1 次，旧端可读本地提示，新端隐藏旧增量且不标新核验。未启动两代完整安装包。 |
| M23-QA-003 | S14 | **BLOCKED / NOT_EXECUTED**。Windows x64 真实双窗、真实声卡和实云未验。实测候选、环境、数据与费用未单独批准。S11、S12 属 T5，不派发、不计通过。 |

## 可复核的测试记录

在仓库根目录执行。下列命令使用项目虚拟环境、临时测试库、合成发言、模拟服务与本机回环通信。JUnit 原始文件仅在本机被忽略的 `tools/eval/out/` 内生成，不归档正文、请求或凭据。

```powershell
python tools/check-architecture.py
python -m unittest discover -s tools -p "test_*.py"
.\backend\.venv\Scripts\python.exe -m pytest backend/tests e2e --junitxml=tools/eval/out/w23-be.xml --durations=8 -q --tb=short --disable-warnings
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave23_core.py backend/tests/test_wave23_evidence.py --junitxml=tools/eval/out/w23-guards.xml -q --tb=short --disable-warnings
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave23_core.py backend/tests/test_wave23_evidence.py backend/tests/test_wave23_summary_evidence.py backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_v1enh_unit.py backend/tests/test_wave21_be001_empty_response_isolation.py backend/tests/test_wave21_be002_summary_coverage.py backend/tests/test_wave21_be007_citation_validity.py backend/tests/test_wave21_r2_regressions.py e2e/test_wave23_summary_evidence.py --junitxml=tools/eval/out/w23-final.xml -q --tb=short --disable-warnings
.\backend\.venv\Scripts\python.exe -B -X utf8 e2e/wave23_compat.py
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --reporter=default --reporter=junit --outputFile.junit=../tools/eval/out/w23-fe.xml
npm --prefix frontend run build
python tools/eval/check_wave23.py tools/eval/out/w23-be.xml tools/eval/out/w23-fe.xml
python tools/eval/check_wave23.py tools/eval/out/w23-final.xml tools/eval/out/w23-fe.xml
python tools/eval/retrieval_eval.py --validate-only
.\backend\.venv\Scripts\python.exe tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out/wave23
git diff --check
```

以上命令最终退出码均为 0。全量与后续专项有重叠，不能相加。最后一次收紧同段引用后，复跑了全部变动的 pytest 测试文件，未再重复 12 分钟的全量。

| 检查 | 实际结果 |
|---|---|
| 架构与工具 | 5 条门禁通过，违规与跳过均为 0。标准库测试 48 项通过。 |
| 后端与 E2E | 全量后端 880 项、E2E 44 项通过，共 924 项，727.50 秒。后续 83 项核心和证据专项、最终 10 文件 290 项专项通过。各轮有 1 条 Starlette TestClient 弃用提示。 |
| 前端 | typecheck、build 通过。73 个文件 447 项全部通过，515.89 秒。既有测试有 React act 警告和预期错误输出。Vite 提示主脚本 1,260.46 kB，gzip 354.72 kB，高于建议分块体积。 |
| 固定集 | 两种报告组合均为 64/64。最终组合实际 70 项，W23S04、S06 各四模板。六组依次为 8/8、24/24、8/8、8/8、8/8、8/8。12 个事实正例和 12 个对应反例均通过。仅交后端报告时实测为 52/64，12 条前端项明确标为 MISSING。 |
| 回退与隔离 | 两代仓储对同一临时 v8 库往返。两代问答服务与对侧 store 各 1 条增量、1 条终态，两个方向均通过。跨库、跨会及认证用例经合成测试。未进行真机联网回退。 |
| 文档 | 14 张卡的文件、依赖无环、状态和证据路径核对通过。检查本波新增文件尾部空白及冲突标记，单独执行 `git diff --check`。 |

Mock 检索另计。14 篇、100 块、58 题含 12 题无命中。解释视图的 46 条可答题 Recall@1 / @3 / @5 分别为 0.761、0.924、0.957，MRR 0.899，引用覆盖率 1.000。仅说明本地 LanceDB、BM25、融合与过滤的模拟结果，不能推论真实语义检索、答案准确率、云端费用或延迟。

### 复核与回归

- 首轮后端与集成回归在旧断言迁移期间报告 10 项失败。按批复区分零命中和有命中空响应，移除缺号自动补引的旧期望，调整流式、纪要及部分输出计量断言，保留对无依据输出和失败路径的检查。后续全量复跑通过。首次前端全量发现旧错误事件缺会议 ID 时按钮未释放，再次发现早一轮尝试的错误提示不兼容。按安全文案恢复提示，不回退当前卡片。
- 复核追加反例涉及缺失显式库误当空库、请求体送达后断流重发、模型输出串区、表头错列、同分块版本歧义、终态回退及同段多主张错绑。已补正反例复验。按原句位置绑定整组引用，歧义不发号，分窗期间重新核对凭证。最后一次专项首跑 289 通过、1 失败。积分旧例只提供新提案的转述，无法唯一核对原规则。保留提案并补入完整原规则，要求出处只归给原规则，另断言新提案不进入带出处的历史对比，复跑 290 项通过。
- 改动前有静态核查和定向复现，详见[原始问题](../../../WAVE_23_PLAN.md)。未在原版上冻结并完整运行相同的 64 例，也未进行独立双人盲评。此次结果仅代表有执行记录的测试，不能计算改进比例或代替发布准入。

## 回退与剩余风险

回退时停止新请求，整体回到同一版前后端，保留既有问答、人工纪要和费用。新旧仓储读取通过，回退旧版会恢复原有自动补引、错绑与输出风险。保守核验可能拦掉正确改写，等待完整事实会延迟首条历史结论。真实可答率、延迟、费用及双窗体验仍须 S14 另行验证。
