# M23-QA-002 · Wave 23-R1 第一批交付核查

> 后续记录　下文保留旧候选的数据。独立复核后又补修 B01、B03、H01、H02、H04 的变体。最新证据以[独立复审](../../wave-24-27/REVIEW.md)和[交付核查](../../wave-24-27/ACCEPTANCE.md)为准。

2026-12-26 · [任务卡](../../../../issues/wave-23/M23-QA-002.md) · S01～S10、S13 · [本地 PR 草稿](PR_DRAFT.md)

**结论**　建议接受第一批离线修复进入人工交付评审。13 张卡保持 REVIEW。M23-QA-003 保持 BLOCKED，S14 未执行。T5、合并、启用和发布均不在本次授权内。

## 候选与过程

- 对照[原 12 项问题](../REVIEW_FINDINGS.md)和[上次复审](../../wave-23-r1/REVIEW_FINDINGS.md)重查。原复审遗漏了 H01 的一类拆包，详见[反例及复现](../M23-BE-003/EVIDENCE.md)。普通区块在尾注尚未拼完时曾提前发出错误结论。首次重建的候选即使 64/64 也未采纳。
- 修复前，后端专项 8 失败、3 通过。修复后同组 11 通过，另经完整入口回放 1,608 次。原 115 个分包位置、四模板和换会等[复审样例](../REVIEW_PROBES.md)重新核对，后端使用[复审附录](../../wave-23-r1/REVIEW_FINDINGS.md)的异步调用。未发现其他未处理的 Blocking、High 或 Medium。复核样例与单测分开，同一执行者参与实现和复核，未取得另一人签字。
- 首次对未跟踪文件进行严格空白检查时发现 `backend/tests/test_wave23_core.py` 末尾多一个空行，已清理。FE-003 与 INT-001 的文件清单补齐批准内容，未扩大授权。
- 基线 `b35d638bb39d6b5257d3319b2ac7a5750c1d4668`，受测 Git 树 `d87fc8a01ee881a0e50863f69bc79fd66c92c19e`。按[指纹算法](../REVIEW_PROBES.md)计算的工作区 49 个实现、测试与评测文件 SHA-256 为 `20c3d817ad2effad52f101cb8abc2098d5d80f4e2e80a0623461a91bccdc6518`。工作区字节指纹受 CRLF 影响，跨检出比较使用 Git 树。
- 在临时 Git 索引按白名单构造契约与规划 25 个、后端 24 个、前端 20 个、集成与证据 15 个文件的四组补丁。另建无工作区文件的本地克隆，依次校验和应用。共 84 个路径，新增 6,542 行、删除 1,415 行。还原树与原索引一致，逐文件归一化换行后内容一致。最终文档作为第 5 组单列，未改动受测实现或测试文件。未更改原分支的暂存区，无远程操作。

## 逐卡核查

| 任务 | 范围 | 对照证据 |
|---|---|---|
| M23-GOV-001 | S00 | [契约范围与文件边界](../M23-GOV-001/EVIDENCE.md) |
| M23-QA-001 | S01～S10、S13 | [冻结样例和评分器](../M23-QA-001/EVIDENCE.md) |
| M23-BE-001 | S01、S05 | [查历史短路与用量](../M23-BE-001/EVIDENCE.md) |
| M23-BE-002 | S02、S03 | [证据窗口、限定与版本](../M23-BE-002/EVIDENCE.md) |
| M23-BE-003 | S01～S05 | [流式输出与跨包尾注](../M23-BE-003/EVIDENCE.md) |
| M23-BE-004 | S06 | [最近发言与滚动上下文](../M23-BE-004/EVIDENCE.md) |
| M23-BE-005 | S09 | [纪要引用与保旧](../M23-BE-005/EVIDENCE.md) |
| M23-BE-007 | S05、S06 | [重生成与新段隔离](../M23-BE-007/EVIDENCE.md) |
| M23-FE-001 | S08 | [主备模型与向量模型告知](../M23-FE-001/EVIDENCE.md) |
| M23-FE-002 | S05、S07 | [换会、原始来源和反序恢复](../M23-FE-002/EVIDENCE.md) |
| M23-FE-003 | S03～S05、S07 | [跨窗引用身份与失效状态](../M23-FE-003/EVIDENCE.md) |
| M23-INT-001 | S01、S08、S10 | [发送次数、日志和错误隔离](../M23-INT-001/EVIDENCE.md) |
| M23-QA-002 | S01～S10、S13 | 本页，另见[旧新仓储往返](STORAGE_ROLLBACK.md)和[首批记录](../ACCEPTANCE_REPORT.md) |
| M23-QA-003 | S14 | [实测卡](../../../../issues/wave-23/M23-QA-003.md)未获授权，NOT_EXECUTED |

## 命令与证据

从不含其他未跟踪文件的副本执行。使用已安装的本机 Python 3.13.14 虚拟环境和复制的前端依赖，Node 22.23.2、npm 10.9.8。禁用 npm 在线获取，移除运行期业务配置，确认导入来自副本的 backend。用临时数据库、回环服务、合成数据和 Mock / Replay，不读取用户会议。以下在副本根目录执行，`$repo` 为原工作区路径。三套运行分别写报告，禁止与其他轮次相加。

```powershell
$python = Join-Path $repo 'backend/.venv/Scripts/python.exe'
$out = Join-Path $repo 'tools/eval/out/w23-r1-delivery/clean'
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:npm_config_offline = 'true'
git diff --cached --check HEAD
git diff --exit-code
& $python tools/check-architecture.py
& $python -B -m unittest discover -s tools -p 'test_*.py'
& $python -m pytest backend/tests "--junitxml=$out/be.xml" --durations=8 -v --tb=short --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --reporter=junit "--outputFile=$out/fe.xml"
npm --prefix frontend run build
& $python -m pytest e2e "--junitxml=$out/e2e.xml" --durations=8 -v --tb=short --disable-warnings
& $python -B -X utf8 e2e/wave23_compat.py
& $python tools/eval/retrieval_eval.py --validate-only
& $python tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
& $python tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
git diff --exit-code
```

| 检查 | 实际结果，命令退出码均为 0 |
|---|---|
| 架构、工具、空白 | 5 条规则，0 违规，0 跳过。工具 48 项。四组补丁和受测树检查通过 |
| 后端 | 969 项通过。Starlette TestClient 有一条关于 httpx 的弃用警告 |
| 前端 | 73 文件 456 项通过。渲染器、Electron 两套类型检查和构建通过。Vite 主脚本超过建议的 500 kB |
| E2E | 44 项通过。本机进程、回环 HTTP / WS、临时 SQLite 和模拟提供方 |
| 兼容回放 | 基线客户端与修复版客户端分别接收对侧 1 次增量及 1 次终态，未启动实际双窗 |
| 冻结集 | 64/64。另对 70 条实际执行记录做 350 次反向评分检查，均识别异常 |
| 合成检索 | 58 题含 12 条零命中。Mock Embedding 解释视图 Recall@1/3/5 为 0.761 / 0.924 / 0.957，MRR 0.899，引用覆盖率 1.000 |

逐份清点 JUnit，失败、错误和跳过均为 0。与[上一版](../../wave-23-r1/ACCEPTANCE_REPORT.md)按测试名称及出现次数比对，原用例均仍在，仅新增 H01 的 11 项。按 Wave 23 测试文件和问题编号归类，R1 累计新增后端 76、前端 9，共 85 项。原始 JUnit 留在本地忽略目录。

```text
be.xml   84bd680379dd319445749cf4a237f4c789a5d20f4f709fbffdff6ce08989526c
fe.xml   8b1227eadfa966fb1f53ae1081cb26abbfe26c984fa14c337ff21e12c92e4825
e2e.xml  fa9a88f6f174d68b808968b8907f462371b4bf99bbb825c79b0a720a37936c9c
```

**剩余风险**　结构化核对不能覆盖所有自然语言改写。保守拒答和等待尾注可能影响可答率和延时。上述结论限本地离线检查，不代表远端 CI、实云质量或费用、Windows 音频或真实桌面双窗已通过。回退方案见 [PR 草稿](PR_DRAFT.md)。
