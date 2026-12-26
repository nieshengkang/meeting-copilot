# Wave 23～27 · 独立交付评审验证记录

2026-12-26　[审查结论](REVIEW.md) · [新增反例和回放脚本](PROBES.md)

## 本次独立核查的对象

- 仓库 ``feat/wave23-agent-trust-core``，HEAD ``b35d638bb39d6b5257d3319b2ac7a5750c1d4668``。工作区有未提交改动和未跟踪文件。使用现有 ``tools/eval/out/w24-27/Wave23-27.zip`` 还原交付物，未将无关工作区资料混入。
- 包 SHA-256 为 ``bde9b26bd86f1f4b78daac066ac835902beedc85c1d62dfd949ba5e1a01eeac4``。重验 ZIP 完整性、两份补丁摘要及可应用性、交付树，与工作区 124 个交付路径逐一比对，归一化 CRLF 后相同。
- 上轮受测树为 ``2e1632ec3c2b601a51c9651adc01b4765c3c5b37``。本次在包含后续归档的交付树 ``f2ee67fae4d75895477ddd979db77e5de05ff76e`` 重新执行全量套件。这些是树对象，未创建新提交。
- 全量核查独立于上轮 XML 与日志，沿用项目现有测试及已装依赖。另设计合成反例，不把同一用例的重复运行、独立探针、冻结评分和性能测量加入测试数量。

## 干净副本运行条件

从本地仓库以 ``git clone --no-checkout --single-branch --local --no-hardlinks`` 创建临时副本，使用 ZIP 中的 manifest 依次 ``git read-tree``、``git apply --cached --check --whitespace=error-all``、``git apply --cached --whitespace=error-all``、``git write-tree`` 和 ``git checkout-index --all``。对应复现步骤见压缩包 README。只读原仓库索引，在临时副本的索引操作。复制已装 frontend/node_modules，排除 .cache、.vite、*.tsbuildinfo，不联网安装。检查 app 导入路径确属副本。

PowerShell 下在副本根目录执行等效命令。``$repo`` 指安装了依赖的原工作区，``$out`` 为本次新建的临时结果目录，不能使用旧 XML。

~~~powershell
$py = Join-Path $repo 'backend/.venv/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:npm_config_offline = 'true'
$env:npm_config_update_notifier = 'false'
git diff --cached --check HEAD
git diff --exit-code
& $py tools/check-architecture.py
& $py -B -m unittest discover -s tools -p 'test_*.py'
& $py -m pytest backend/tests "--junitxml=$out/be.xml" --durations=8 -v --tb=short --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --reporter=junit "--outputFile=$out/fe.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
& $py -m pytest e2e "--junitxml=$out/e2e.xml" --durations=8 -v --tb=short --disable-warnings
& $py -B -X utf8 e2e/wave23_compat.py
& $py tools/eval/retrieval_eval.py --validate-only
& $py tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
& $py tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
git diff --exit-code
~~~

运行时子进程剔除了 MC_、OPENAI_、DASHSCOPE_、VOLC_、TENCENT_ 前缀的业务环境变量，使用临时库、测试配置和离线模型替身。结果目录与副本执行完毕已释放。以下保留本次核验摘要，XML 摘要用于区分本轮和历史轮次，运行时间和路径会导致重复执行的摘要不同。

| 组别 | 本轮结果 | 验证边界 |
|---|---|---|
| 架构、工具 | 5 规则无违规，48 项通过 | 对现有架构和工具行为负责 |
| Python 后端 | 1,120 项，0 失败、错误、跳过 | 有 1 条 Starlette TestClient 弃用提醒 |
| 前端 | 647 项，0 失败、错误、跳过，类型检查通过 | 工作区单测的 Worker 和 API 为替身 |
| E2E | 44 项，0 失败、错误、跳过 | 仓库的离线 E2E，未验证真实 Electron 双窗和麦克风 |
| 普通与候选构建 | 均通过，Vite 主包体积告警 | 两种产物分别检查 5 个入口特征。普通未命中，候选含 ``history-sidebar-mode-review``、评审视图、生成评审草稿、独立工作区和 Worker |
| 兼容 | 老、新客户端各 1 条增量及 1 条终态 | 不推导全部跨窗交互已通过 |
| 评测 | Wave 23 合成集 64/64，检索 58 题校验通过 | Mock 检索 recall@1/3/5 为 0.761/0.924/0.957，MRR 0.899，引文覆盖率 1.000。不可当成真实事实准确率或 Wave 24～27 的产品质量分数 |

### 运行器输出摘要

~~~text
19:35:11 applied f2ee67fae4d75895477ddd979db77e5de05ff76e 124 files changed, 11043 insertions(+), 1444 deletions(-)
19:42:27 production {}
19:42:27 review {'engine.worker-9Sk9dVLR.js': ['engine.worker-'], 'index-BIrZmxKh.js': ['history-sidebar-mode-review', 'ReviewWorkspace-'], 'ReviewWorkspace-bYWEZFNV.js': ['生成评审草稿', '评审视图', 'ReviewWorkspace-', 'engine.worker-']}
64/64
19:42:27 be 1120 [('error', 0), ('skipped', 0), ('failure', 0)] df9a494dbf69bb37a3d995ae64913ce5c83eeb87b768692cda40ac31133686af
19:42:27 fe 647 [('error', 0), ('skipped', 0), ('failure', 0)] f4ff7d765aa0259e77a1efe363486bdab96a2cda572d08c0e0bbc77c4933cae4
19:42:27 e2e 44 [('error', 0), ('skipped', 0), ('failure', 0)] a358da0df0ab047b5b999bb9aa51a091e468d54fe1f2352b3a027fb77f2c6d7b
19:42:27 exit [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
19:42:38 finished
~~~

## 为什么仍然退修

[评分器](../../../../tools/eval/check_wave23.py#L35)从实际 JUnit 按测试名、文件及指定模板汇总结果。[64 条清单](../../../../tools/eval/wave23_cases.jsonl)依赖已有测试断言，未覆盖此次特意改变的表格维度、限定语、删会竞态、非终态协议等输入。本轮没有证据表明原测试结果造假。不能据此认定未知输入、外部模型或交付链路已经安全。

现有 [CI](../../../../.github/workflows/ci.yml#L164) 跑常规用例，[Mock 检索](../../../../.github/workflows/ci.yml#L243)是非阻塞检查。未见将双模式隔离、Wave 23 定向打分、Wave 24～27 跨模块语义、结果体积、原文隐私和会后整链路一起设置为发布阻断的工作流。建议由独立 QA 固化本次反例与同义留出集，覆盖批次变换、输入顺序、撤回与审批、协议状态组合、取消与删会，不以新增总用例数替代质量指标。

五个专项审查方向分别为引用与纪要、需求与决策语义、历史页集成、主备及计量、运行规模。主审复核脚本、执行交付重建和跨模块验证。独立性限于另行设计探针及未参与原实现的专项审查智能体。主审参与过上轮实现，未取得外部团队或真人签收。未执行真实声卡、云端 Key、真实会议、登录态 MCP 客户端、安装包、远端 CI、发布、T5 或 S14。
