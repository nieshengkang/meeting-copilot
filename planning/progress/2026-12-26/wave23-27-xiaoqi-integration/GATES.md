# 本地集成验证

2026-12-26 · [交付复审](REVIEW.md) · [机器可读结果](EVIDENCE.json)

## 最终结果

| 检查 | 结果 |
|---|---|
| 后端 pytest | 1,463 通过 |
| 前端 Vitest | 85 个文件，827 通过 |
| 工具 unittest | 48 通过 |
| 端到端 pytest | 44 通过 |
| **以上合计** | **2,382 通过，0 失败，0 跳过** |
| 架构规则 | 5/5 通过 |
| 冻结用例 | 64/64 通过 |
| TypeScript、普通构建及显式 review 构建 | 通过 |
| 普通 / review 构建的评审特征 | 0/5 和 5/5 |
| 新旧客户端对跑、浏览器历史评审、双窗并发设置 | 通过 |

代码验收基准为 `0078283`。最后一次提交仅同步文档与合成数据截图。

## 测试范围

测试使用本机已安装的 Python 虚拟环境、单独复制的前端依赖、测试数据、Mock 或脚本化 Provider、独立临时数据库和回环端点。清除测试子进程的云凭据和运行配置，npm 使用离线模式。没有使用真实会议、设备、云密钥、外部客户端或安装包，没有执行 S14。

普通渲染构建与显式 review 构建分目录，分别检查产物中评审入口、按钮、视图、懒加载块和 Worker 五个特征。比较范围为 JavaScript 文件名和正文。源映射可能含条件源码，普通构建的入口关闭不能保证安装包完全剔除候选源码。正式制品仍需独立审核。

## 复现

以已装依赖的集成工作树为当前目录。运行时各命令分别记录退出码。下列 PowerShell 以开发机路径为例，重跑时使用新的输出目录，避免误读旧结果。

~~~powershell
$repo = 'F:\chongwu-projects\meeting-copilot'
$py = Join-Path $repo 'backend/.venv/Scripts/python.exe'
$out = Join-Path $PWD 'tools/eval/out/ui-integration-rerun'
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
Get-ChildItem Env: | Where-Object Name -Match '^(MC_|DASHSCOPE_|OPENAI_|VOLC_|TENCENT_)' | Remove-Item
$env:PYTHONPATH = (Resolve-Path -LiteralPath backend).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:npm_config_offline = 'true'
$env:npm_config_update_notifier = 'false'
git diff --check b35d638 HEAD
git diff --exit-code 223bb65 HEAD -- backend tools docs frontend/electron
git ls-files -u
& $py tools/check-architecture.py
& $py -m unittest discover -s tools -p 'test_*.py'
& $py -m pytest backend/tests "--junitxml=$out/be.xml" --tb=short --durations=6 -v --disable-warnings
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=3 --hookTimeout=60000 --testTimeout=30000 --reporter=default --reporter=junit "--outputFile.junit=$out/fe-signoff.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
& $py -m pytest e2e "--junitxml=$out/e2e-final.xml" --tb=short --durations=6 -v --disable-warnings
& $py -m pytest e2e/test_wave22_core_integration.py "--junitxml=$out/e2e-signoff.xml" --tb=short --durations=6 -v --disable-warnings
& $py -B -X utf8 e2e/wave23_compat.py
& $py tools/eval/retrieval_eval.py --validate-only
& $py tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
& $py tools/eval/check_wave23.py "$out/be.xml" "$out/fe-signoff.xml"
$env:NODE_PATH = 'E:\softWare\nodejs\node_modules\@playwright\cli\node_modules'
$env:QA_CHROMIUM = "$env:LOCALAPPDATA\ms-playwright\chromium_headless_shell-1228\chrome-headless-shell-win64\chrome-headless-shell.exe"
$env:QA_REVIEW_DIST = "$out/renderer"
& $py -B -X utf8 e2e/wave27_review_browser.py
node e2e/wave23_ui_settings.cjs
~~~

### 构建隔离复核

~~~powershell
$features = @('history-sidebar-mode-review','生成评审草稿','评审视图','ReviewWorkspace-','engine.worker-')
foreach ($dir in @('frontend/dist', "$out/renderer")) {
  $js = Get-ChildItem -LiteralPath $dir -Filter '*.js' -Recurse
  if (!$js) { throw "没有生成 JavaScript 文件 $dir" }
  $bundle = ($js | ForEach-Object { $_.Name + (Get-Content -LiteralPath $_.FullName -Raw -Encoding UTF8) }) -join " "
  $count = @($features | Where-Object { $bundle.Contains($_) }).Count
  if ($count -ne $(if ($dir -eq 'frontend/dist') { 0 } else { 5 })) { throw "评审构建隔离失败 $dir" }
}
~~~

## 证据解读

- 首轮合并树运行工具、后端、前端、端到端合计 2,360 项，前端 805 项。首轮和中间全量运行使用 2 个 Vitest Worker，最后一轮使用 3 个。复审修复后按最终报告重新计数。后端和工具在本集成工作树运行，目录相对首轮与 Agent 候选快照完全一致。端到端全量在 70b0c05 的实现上重跑，最后一次改动为纯前端，另外重跑会读取 HistoryPage 源码的 6 项端到端测试。用例总数不叠加初次结果、专项重跑、评分或浏览器探针。
- 跨窗预览联测首次单跑虽然断言全过，Vitest 报 3 个未处理拒绝。原因是测试挂载 App 时过早恢复真实初始化函数，已改为先卸载，再恢复测试环境。最终同时核对测试进程退出码和 JUnit，不采信该次失败报告。
- 两个文件窗口探针在临时 HTML 中运行同一前端请求类，使用 Chromium 原生 Web Locks 与内存设置替身。历史页探针使用内存打包的真实组件、Worker、构建后 CSS、临时 FastAPI 与 SQLite，剪贴板为替身。验证 960、1280、1440 像素的标签排布，并在 960 像素下完成切会、取消、生成、复制、删除和重开。两项均不能替代 Electron 安装包实机测试。
- 58 条合成检索样本包含 14 份文档和 100 个片段。Mock recall@1/3/5 为 0.761 / 0.924 / 0.957，MRR 为 0.899，引用覆盖为 1.000。新旧客户端各收到 1 个增量和 1 个终态。以上指标无法推断线上准确率、真实费用或时延。
- Vite 提示主包超过 500 kB，部分既有前端测试有 React act 提示，后端有 Starlette TestClient 弃用提示。未关闭断言或放宽产品开关。
