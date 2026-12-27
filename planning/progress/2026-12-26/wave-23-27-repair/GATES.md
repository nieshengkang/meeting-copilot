# 三批退修验证记录

2026-12-26 · [分级复核结论](REVIEW.md) · [对跑脚本和规模实验](PROBES.md) · [还原步骤](GUIDE.md)

## 对象与来源

原 HEAD 为 `b35d638bb39d6b5257d3319b2ac7a5750c1d4668`。原交付树 `f2ee67fae4d75895477ddd979db77e5de05ff76e` 的 1,859 项是历史基数。未修改原压缩包。使用独立 Git 索引生成两份新包，未暂存或提交。下列均为树 ID，不存在新提交或发布标签。

| 源码包 | 完整 SHA-256 | 还原目标 |
|---|---|---|
| Wave23.zip | `9f557a567764ace6b6cb5564276d0e72c8ce1d90ced826848901516680be2dd4` | `c431167be7aff8094ee0bdc16f3491b4418a0efd` |
| Wave24-27.zip | `7eddcc4b95a8d68a986bae0f001ba874b2547f104db529536b3fcd7f86222de7` | `223bb653f45bcdb74c1e7ea13266881153c2a98a` |

1. 两次 `git clone -q --no-checkout --single-branch --local --no-hardlinks`。在临时副本检查 ZIP CRC 和 SHA-256，逐包核 `requires_tree`、补丁摘要、可应用性及还原后的树。`git diff --cached --check HEAD` 与 `git diff --exit-code` 核对空白错误及工作树。只将源码包应用到临时副本。
2. 核对 manifest 的 102 与 140 个路径名和全部 blob。会后增量 37 新增、5 修改，两个单元共同修改 4 个路径。相对第一树，后端仅增加 `app/review_mcp.py` 及其测试。源码和测试与工作区按换行归一核对。后写的复审归档和 WORK_STATE 更新单独交付，包内旧版状态只作见证。
3. 前端全量、类型检查、普通与 review 构建各自在干净副本运行。最后的修正只影响后端纪要和回归、决策记录。`git diff --name-only adb8bda c431167 -- frontend` 与 `git diff --name-only f590971 223bb65 -- frontend` 都为空。最终评分复用这两次相同前端的成功 JUnit，不复用中间后端失败结果。
4. 只使用合成资料、Mock、临时库与回环端点。没有使用用户会议、真实服务凭证、音频硬件或云模型。运行时移除相关环境变量，Python 指向独立工作树，npm 禁用联网。浏览器额外使用本机已装的 Playwright 和 Chromium，无新增项目依赖。

## 结果

| 检查 | Wave 23 独立树 | Wave 24～27 叠加树 |
|---|---:|---:|
| 架构 | 5/5 | 5/5 |
| 工具单元 | 48 | 48 |
| 后端 | 1,421 | 1,463 |
| 前端 | 456 | 787 |
| 现有离线 E2E | 44 | 44 |
| 各树合计 | **1,969** | **2,342** |
| Wave 23 冻结评测 | 64/64 | 64/64 |
| typecheck、build、build:renderer review | 通过 | 通过 |
| 生产 / review 评审特征 | 0 / 0 | 0 / 5 |

每列只加工具、后端、前端和 E2E。两列共享测试，不能相加。组合树比原基数净增 483 项，含后端 343 和前端 140。257 条纪要专项、170 条新旧对跑、64 项评分、浏览器联调与独立探针不重复计入。最终计数分别以 JUnit 的 testcase、failure、error、skipped 和 unittest 结果为准。

- 构建检查遍历 JavaScript 资源及文件名，查 `history-sidebar-mode-review`、`生成评审草稿`、`评审视图`、`ReviewWorkspace-` 和 `engine.worker-`。只在叠加树显式 review 构建发现评审工作区及独立 Worker。未做 NSIS 或 PyInstaller 安装包字节审计。常规安装包须从第一树单独构建。
- 兼容脚本分别加载基线和现行前端 store，旧、新客户端各接收 1 条增量和 1 条终态。历史页联调通过切会、取消、生成、复制、删除、阻止旧资料继续复制、退出重进。实际 HTTP 接口要求鉴权。浏览器从内存加载打包页面与 Worker，剪贴板使用替身。
- 检索集 58 题，14 文档、100 片段。Mock explain recall@1/3/5 为 0.761 / 0.924 / 0.957，MRR 0.899，citation_coverage 1.000。**无法据此推断线上事实准确率、延迟、真实费用或会后候选的生产质量。**

## 复现命令

在每个按[说明](GUIDE.md)准备的独立 Git 副本根目录运行。`$repo` 指含已装依赖的原仓库，`$out` 指该次新建的绝对结果路径。前端从原目录复制 node_modules，忽略 .cache、.vite、*.tsbuildinfo。兼容脚本依赖 Git 基线和 esbuild，先准备好两者。建议在本机分次运行，避免抢占子进程启动时间。下列是与运行器等价的 PowerShell 命令。

~~~powershell
$py = Join-Path $repo 'backend/.venv/Scripts/python.exe'
Get-ChildItem Env: | Where-Object Name -Match '^(MC_|DASHSCOPE_|OPENAI_|VOLC_|TENCENT_)' | Remove-Item
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:npm_config_offline = 'true'
$env:npm_config_update_notifier = 'false'
git diff --cached --check HEAD
git diff --exit-code
& $py tools/check-architecture.py
& $py -m unittest discover -s tools -p 'test_*.py'
& $py -m pytest backend/tests/test_wave22_summary_templates.py backend/tests/test_v1enh_unit.py backend/tests/test_wave23_statement_boundaries.py backend/tests/test_wave23_summary_evidence.py "--junitxml=$out/summary.xml" --tb=short --durations=6 -v --disable-warnings
& $py -m pytest backend/tests "--junitxml=$out/be.xml" --tb=short --durations=6 -v --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=2 --hookTimeout=60000 --testTimeout=30000 --reporter=junit "--outputFile=$out/fe.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
& $py -m pytest e2e "--junitxml=$out/e2e.xml" --tb=short --durations=6 -v --disable-warnings
& $py -B -X utf8 e2e/wave23_compat.py
& $py tools/eval/retrieval_eval.py --validate-only
& $py tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
& $py tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
git diff --exit-code
~~~

仅叠加树运行浏览器联调。路径为这台开发机的已安装版本。

~~~powershell
$env:NODE_PATH = 'E:\softWare\nodejs\node_modules\@playwright\cli\node_modules'
$env:QA_CHROMIUM = "$env:LOCALAPPDATA\ms-playwright\chromium_headless_shell-1228\chrome-headless-shell-win64\chrome-headless-shell.exe"
& $py -B -X utf8 e2e/wave27_review_browser.py
~~~

## 失败、改正及证据边界

- 早期并发运行中两项 KnowledgeBasePage 测试超过默认时间，改为两个 Vitest worker、hook 60 秒、测试 30 秒，未改断言。历史服务商连接超时测试早期也出现失败。构建存在 Vite 体积告警，后端存在 Starlette TestClient 弃用提醒。
- 早期全量发现有效年度清零出处及 `prd_review` 标题误报。中间树 `f590971` 后端仍有 1 项模板测试失败，尽管冻结集是 64/64。该结果不参与最终后端计数。修正后独立复核增加了英文来源、普通原话与完整表格，专项从 228 增至 257。早期 228 项的过渡核查已停止，最终两份包另验。
- 额外复测兼容脚本时，一次只导出源码缺少 Git 历史，另一次未先准备 esbuild。改为完整临时克隆并提前复制现有依赖后重验。初版浏览器脚本误点列表容器，已改为点击实际选会按钮。
- 最终叠加树首次全量后端 1,462 通过、1 失败。在多套件同时运行时，`test_subprocess_refuses_0_0_0_0` 的 `subprocess.run` 等待子进程超过 15 秒，抛出 TimeoutExpired，尚未执行监听地址断言。单独运行 `python -m pytest backend/tests/test_config_and_startup.py --tb=short --durations=6 -v --disable-warnings`，16/16 通过，该用例耗时 7.14 秒。从同一基线另建副本、按同一顺序加载两份包，完整重跑后端 1,463/1,463 通过，并重验冻结集。未调整后端超时或断言。仍需关注高负载下的启动耗时。
- 限于会中真实环境的 S14 仍为 NOT_EXECUTED。独立 MCP 的 Windows 确认使用替身，未在真人桌面选择授权，也没有将纪要发往外部 MCP 客户端。J4-B 持久化未实施。

## 本轮证据索引

[机器可读摘要](EVIDENCE.json)保留两份 ZIP 与主要 JUnit 的 SHA-256、测试计数、失败首轮和复跑、前端资源特征与联调输出。下表列出最终选用的 XML，失败、错误和跳过均为 0。重复执行时路径和耗时会改变 XML 摘要。

| 树 | 组 | 数量 | JUnit SHA-256 |
|---|---|---:|---|
| 23 | be | 1421 | `fa14dd2da3b0f1e7675409b6146e72165b3b76c655c88efa3fd95cf7e143359b` |
| 23 | fe | 456 | `afc5dd478a72633716dc825c8c5c03a9d68b80b44111ec4471bb64a180fcda20` |
| 23 | e2e | 44 | `742350a64b22669b8f22da1dc1d4194d1d35211aa97e51fe01161da70185960a` |
| 27 | be | 1463 | `ca1106cbd25e1a6d6e3f0e4d20cf6f19e963a3bbd84b721d11de1ac05ae3cda0` |
| 27 | fe | 787 | `f5e424e8961cec68d84378c889e7ea43adc940eba20e7bcdd6a39d8d0ca75fba` |
| 27 | e2e | 44 | `29af5c3a3e2750d87b39c11ee63f5c7d07ad7dc1e62daa463893c3269134b0c5` |

本机原始输出位于 `tools/eval/out/w23-27-repair/` 下的 `accept-1798292763562098000`（独立后端、两组 E2E、工具与架构）、`redo-1798293497835325600`（组合后端全量复跑）、`redo-1798293339845271700`（最终组合兼容、检索和浏览器）。前端和构建来自 `g23-1798291637768652900` 与 `g27-1798291956386815500`。这些输出在 Git 忽略目录内。
