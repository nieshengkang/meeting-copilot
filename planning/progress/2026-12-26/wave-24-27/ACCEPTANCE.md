# Wave 23～27 · 本地交付核查

2026-12-26　[试用说明](GUIDE.md) · [独立复审](REVIEW.md) · [本地 PR 草稿](PR_DRAFT.md) · [任务与验收标准](../../../WAVE_24_27_PLAN.md) · [边界](../../../ccr/CCR-027-local-review-candidate.md)

**离线验证通过**　原 13 张开发和离线验收卡及新增 7 张卡进入 REVIEW。S14 仍为 BLOCKED。T5 仍未实施，未批准生产启用、合并、发版或触发外部调用。本次覆盖原 [M23-QA-002](../wave-23/M23-QA-002/EVIDENCE.md) 之后的修复与本地候选，原记录保留。

## 受测范围

- 基线 `b35d638bb39d6b5257d3319b2ac7a5750c1d4668`，干净副本复原的受测 Git 树 `2e1632ec3c2b601a51c9651adc01b4765c3c5b37`。它是树对象，没有创建或推送提交。
- 以原交付 98 个路径和本轮 22 个新路径为白名单。临时 Git 索引构建 `01-reviewed.patch`，共 120 个变更文件。用 `git clone --local --no-checkout --single-branch --no-hardlinks` 建新副本，检查补丁 SHA-256、`git apply --cached --check --whitespace=error-all`、应用后比对树、`git checkout-index --all` 和逐文件核对。未打入无关工作区内容。第二份补丁只更新台账、记录和使用说明。
- 69 个源码、测试和评测文件的工作区字节指纹为 `c574aaa08185f39d5c1bba5db453862c28520342a2d54f723d107b34f5a93bc4`，沿用[原算法](../wave-23/REVIEW_PROBES.md)。跨检出复现请以 Git tree 和各路径 blob 为准。
- 使用 Python 3.13.14 的已装虚拟环境、Node 22.23.2 和副本内独立复制的前端依赖。排除运行期业务环境配置，校验导入指向副本内的 backend。使用合成文本、内存替身、临时 SQLite、回环服务、Mock 与 Replay。没有读取用户会议或密钥。

## 各卡结果

| 任务 | 可复验结果 | 留存依据 |
|---|---|---|
| M23-QA-004 | 原 12 项及两轮新增反例闭环。引用核对、上下文隔离、主备告知和纪要来源回归通过 | [复审明细](REVIEW.md)，冻结集 64/64 |
| M24-FE-001 | 变更、删除、无对应旧值、基准冲突、业务规则缺口和风险均能回溯原文 | [48 项](../../../../frontend/tests/wave24Requirements.test.ts) |
| M25-FE-001 | 变更、撤回、否决、疑问、待核对、已答复及未决追踪通过 | [59 项](../../../../frontend/tests/wave25Decisions.test.ts) |
| M26-FE-001 | 技术影响、临界值、异常与不确定预期不强行补全 | [39 项](../../../../frontend/tests/wave26Acceptance.test.ts) |
| M27-FE-001 | 会前提纲及关联会议来源、排除越界记录、无匹配空态 | [7 项](../../../../frontend/tests/wave27Memory.test.ts) |
| M27-BE-001 | 原八工具不扩权，独立源码进程按参启用 MCP prompts，过滤未结束、模拟、已删、敏感和失效内容，校验字数和 stdio | [16 项](../../../../backend/tests/test_wave27_review_mcp.py) |
| M27-INT-001 | 资料选择、失效、超限、复制、取消、切换、清空及错误隔离，默认构建隔离与候选工作流 | [38 项](../../../../frontend/tests/wave27Workspace.test.tsx)及下方构建和页面验证 |

## 命令及全量结果

在复原的副本根目录执行。`$repo` 指原仓库绝对路径。记录目录均在原工作区忽略路径下。各套件的子集、重复运行和评分不重复计数。

```powershell
$python = Join-Path $repo 'backend/.venv/Scripts/python.exe'
$out = Join-Path $repo 'tools/eval/out/w24-27/clean'
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:npm_config_offline = 'true'
$env:npm_config_update_notifier = 'false'
git diff --cached --check HEAD
git diff --exit-code
& $python tools/check-architecture.py
& $python -B -m unittest discover -s tools -p 'test_*.py'
& $python -m pytest backend/tests "--junitxml=$out/be.xml" --durations=8 -v --tb=short --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --reporter=junit "--outputFile=$out/fe.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
& $python -m pytest e2e "--junitxml=$out/e2e.xml" --durations=8 -v --tb=short --disable-warnings
& $python -B -X utf8 e2e/wave23_compat.py
& $python tools/eval/retrieval_eval.py --validate-only
& $python tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
& $python tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
```

| 检查 | 实际结果 |
|---|---|
| 架构、工具、空白 | 5/5 条架构规则，无跳过或违规。48 项工具测试通过。临时索引和工作区差异检查通过 |
| 后端 | 1,120 通过，0 失败、错误或跳过。Starlette TestClient 提示 httpx 旧用法将弃用 |
| 前端 | 78 文件 647 通过，0 失败、错误或跳过。含新增的 191 项前端候选测试。两个 TypeScript 项目通过 |
| 浏览器产物与 Electron 编译 | 普通构建及 review 构建通过。Vite 提示主包超过 500 kB，原版和候选均有告警 |
| E2E、兼容 | 44 通过，0 失败、错误或跳过。基线与当前客户端各收到 1 条增量、1 条终态 |
| 评测 | Wave 23 冻结集 64/64。检索集 58 条校验通过，14 份合成文档、100 个片段。Mock recall@1/3/5 为 0.761 / 0.924 / 0.957，MRR 0.899，引用覆盖 1.000。无实云准确率结论 |

三份 JUnit XML 按 testcase 节点复核。SHA-256 分别为

- `be.xml`　`46b70df446828dac4a0d8a3926c20f9a811e8c7383d90169fa381f45b96ccc2e`
- `fe.xml`　`b8dfe3ded5ca223b9eb1c8cf8de40820bf5995504e0e8289aaf7c7d05005b9df`
- `e2e.xml`　`6ca23590ceaf08a8aee4b392d4124df2539a367380a6e34f6cfb1464d7631946`

## 构建隔离与交互

首轮全部命令返回 0，附加的产物检查曾使外层脚本返回 1。原因是 [欢迎页](../../../../frontend/src/components/FirstLaunchWelcome.tsx) 原有文案“您的本地需求评审副驾驶”也包含搜索词。另建相同受测树副本，保留原代码重新执行两条构建命令，候选输出位于 `tools/eval/out/w24-27/mode-check/renderer`。第二轮采用下列五个特征和文件名检查，JS 文件名与首轮完全一致。结果保存在 `mode-check/production-checked.json` 和 `mode-check/review-checked.json`。

| JS 特征 | 普通 | review |
|---|---:|---:|
| `history-sidebar-mode-review` | 0 | 1 |
| 生成评审草稿 | 0 | 1 |
| 评审视图 | 0 | 1 |
| `ReviewWorkspace-` | 0 | 2 |
| `engine.worker-` | 0 | 2 |

普通仅有 `index-Cs9-5Mc2.js`。候选有 `index-BIrZmxKh.js`、`ReviewWorkspace-bYWEZFNV.js`、`engine.worker-9Sk9dVLR.js`。普通版不含两份新增模块。

在仅监听 127.0.0.1 随机端口的临时页面上，通过 Playwright CLI 与 Edge 验证实际历史页、工作区和 Worker，接口使用两场合成会议与一份文档。选择“退款期限”后，旧稿 7 天与本次 14 天并列，出处弹窗回读 V1.1 的申请时限。1 条未决、5 条时间线、1 条已回应、1 组技术检查、4 条用例草稿、3 条会前提纲。最终浏览器控制台无错误或警告。本地交付目录保留四张截图。

单文件演示另用同一临时服务方式验证生成、定位原话、返回评审及控制台。自动化工具不允许直接打开 file 地址，未执行双击方式验证。文件内嵌示例、样式和独立计算代码，禁止网络连接。已关闭测试浏览器和临时服务。未进行 Electron 双窗、真实 Windows 设备、服务商 Key、外部 MCP 客户端或安装包验收。
