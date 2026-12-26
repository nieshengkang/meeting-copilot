# Wave 23-R1 · 12 项修复与离线验收

> 本文保留上次运行时的结论。交付复核发现并修复了 [H01 的尾注跨包遗漏](../wave-23/M23-BE-003/EVIDENCE.md)，当前结果以[修复后重新验收](../wave-23/M23-QA-002/EVIDENCE.md)为准。

2026-12-26 · [批准范围](../../../ccr/CCR-026-wave23-agent-trust-draft.md#L148) · [原始发现](../wave-23/REVIEW_FINDINGS.md) · [修复后复审](REVIEW_FINDINGS.md)

**本轮结果**　12 项各有反例和修复后证据，未豁免。R1、R2、R3 均为 A。分支 `feat/wave23-agent-trust-core` 基于 `b35d638bb39d6b5257d3319b2ac7a5750c1d4668`，工作树未提交。沿用[原附录 §1](../wave-23/REVIEW_PROBES.md)算法，当前实现、测试和评测范围 49 个变动文件的 SHA-256 为 `9327a2cf51d8dfaa82d2236600f1d4cd575d192aa13e8d6c7a805554cef1da55`。不计无关设计及治理文件。保持隔离，未合并、未启用或发布。

## 范围及回归映射

| 发现 | 验收项 | 修复与测试入口 |
|---|---|---|
| B01、H03 | S08、S10 | 解释只在超时、空答、明确输出不完整时切换一次。解析失败、串区、鉴权、内部异常禁止转交。受保护生成和向量读取错误体不进入通用日志映射。[回归](../../../../backend/tests/test_wave23_core.py#L458)、[WS 尝试序号](../../../../backend/tests/test_explain_api_and_ws.py#L791)、[三处告知](../../../../frontend/tests/wave23Trust.test.tsx#L101) |
| B02、H05、M01 | S03、S05、S07 | 跨会先置旧状态失效，保留同会草稿，发送前复核。跨窗只传身份，重查版本。合并结果处理反序 GET。[状态和点击](../../../../frontend/tests/wave23Trust.test.tsx#L408)、[浮窗原卡](../../../../frontend/tests/wave8UxRedesign.test.tsx#L172) |
| B03、H01、H04 | S02～S04 | 条件、失效章节、完整表行、异版本指标和非历史区引用的发送前校验。[新增正反例](../../../../backend/tests/test_wave23_evidence.py#L385) |
| H02、M03 | S09 | 四模板任一章节都检查显式出处。已核验的尾注、数字前“为”和同版标签能绑定完整原句，重复原句继续拒绝。[纪要测试](../../../../backend/tests/test_wave23_summary_evidence.py#L402) |
| M02、M04 | S01、S05 | 受保护流的已报用量按尝试结算一次，空答仍失败。追问按非空内容计空闲期，不切备用。[计量和 HTTP 心跳](../../../../backend/tests/test_wave23_core.py#L515)、[空白与持续内容](../../../../backend/tests/test_wave23_evidence.py#L478) |

对照旧实现，首批新增后端用例 47 项中失败 43 项，前端定向 26 项中失败 7 项。复审变体继续追加。最终新增 65 项后端参数化用例及 9 项前端用例，合计 74 项，已含在下列全量结果中。原 64 例及评分规则未改。

## 门禁与证据

以下为在根目录执行且最终退出码均为 0 的命令。前后端、端到端各用一份最终 JUnit，逐份复核失败、错误、跳过均为 0。早期试跑、专项复跑与全量有交集，不累计。

```powershell
python tools/check-architecture.py
python -B -m unittest discover -s tools -p "test_*.py"
.\backend\.venv\Scripts\python.exe -m pytest backend/tests --junitxml=tools/eval/out/w23-r1-be-final.xml --durations=8 -v --tb=short --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --reporter=junit --outputFile=../tools/eval/out/w23-r1-fe-final.xml
npm --prefix frontend run build
.\backend\.venv\Scripts\python.exe -m pytest e2e --junitxml=tools/eval/out/w23-r1-e2e-final.xml --durations=8 -v --tb=short --disable-warnings
python tools/eval/check_wave23.py tools/eval/out/w23-r1-be-final.xml tools/eval/out/w23-r1-fe-final.xml
.\backend\.venv\Scripts\python.exe -B -X utf8 e2e/wave23_compat.py
.\backend\.venv\Scripts\python.exe tools/eval/retrieval_eval.py --validate-only
.\backend\.venv\Scripts\python.exe tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out/wave23-r1
git diff --check
```

| 检查 | 最终结果 |
|---|---|
| 架构、标准库、空白 | 5 条规则全部运行，0 违规。工具单测 48 项通过。git diff --check 无错误 |
| 后端 | 958 项通过，304.77 秒，1 条 Starlette TestClient 与 httpx 兼容性弃用提示 |
| 前端 | 73 文件 456 项通过，渲染端及 Electron 类型检查和构建通过。Vite 主脚本 1,262.35 kB、gzip 355.46 kB，超过 500 kB 建议值，未扩围分包 |
| E2E | 44 项通过，236.42 秒，真实本地进程、临时数据库、回环 HTTP、模拟或回放提供方 |
| 冻结评测与兼容 | 读取最终 XML 得 64/64。隔离临时库、基线与当前服务对侧 store 各收到 1 次增量、1 次终态 |
| 本地检索 | 合成 58 题，14 文档 100 块，含 12 条无命中。Mock Embedding 下解释视图 Recall@1/3/5 为 0.761 / 0.924 / 0.957，MRR 0.899，引用覆盖率 1.000。不能推算真实云模型质量 |
| S14 | **NOT_EXECUTED**，未授权。未执行真实 Windows 声卡、真实桌面双窗、云端密钥请求、实付费用或真实时延验收 |

最终报告位于本地忽略目录 `tools/eval/out/`，原始 JUnit 未纳入源代码。用于核对本次运行的文件 SHA-256 如下。

```text
w23-r1-be-final.xml   e23c14d06ca9c5906ebd078a0c949af7c21f47cc033f37936b0273fa9ffadb21
w23-r1-fe-final.xml   559a43afad62622421d88392eb28d2d969a59d6fd1ef9bce6ad7bee62e473d5d
w23-r1-e2e-final.xml  fa8bdf3bd536650c00620f3828c5a9358e5a9e9e3bd95b5a32246f635e3c77b7
```

**过程异常及处理**　第一次专项 255 通过、1 失败，修复数字列表前缀导致的流式延迟，保留原时序断言。最初合并运行的后端/集成测试在旧 WS 测试等待成功事件时中止。R1 不再允许用任意 RuntimeError 切换，旧测试现明确模拟截断流，仍验证尝试序号、失败保旧。新增普通内部异常与部分输出后内部异常均不得转交的反例。首次前端全量有一个新增用例遗漏快照归一化字段，补齐精确断言后复跑。Windows 沙箱内的两个独立 asyncio 探针无进展，停止后在经审批的项目虚拟环境执行通过。最终各门禁使用修复后的同一工作树。

## 交付说明与回退

- **契约**　[01](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)、[04](../../../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md)、[05](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)、[UI](../../../../docs/02-architecture/03-企业级UI设计规范-v1.2.md) 和[矩阵](../../../../docs/07-testing/README.md)已补充。原跨窗报文新增库、版本、会议与原记录身份。旧双 ID 消息不能恢复原归属时拒绝打开。保持原 IPC 通道，未改主进程、preload、公共网络层、REST 路由、WS 事件类型、SQLite v8、依赖、生产开关或 MCP。T5 未实施。
- **影响与限制**　校验更保守，非逐字改写、表格作用域不清或版本关系不明时可能需要人工核对。错误体被隔离后，受保护请求的上游细分诊断减少。报告基于合成数据，未访问生产库和真实会议。复审执行者参与了原实现，未取得第三方签字。
- **回退**　隔离候选出现隐私或引用回归时，停止新请求，前后端及 IPC 类型成套退回上一个已批准的稳定构建。保留已有问答、人工纪要和用量，无 Schema 回退。旧构建重新面临原审查风险，不将其核验结果按修复后口径展示。再次交付前复跑同一套门禁。
