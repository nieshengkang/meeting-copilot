# J4 离线门禁

2026-12-27 · Windows x64 · Python 3.13.14 · Node 22.23.2 · npm 10.9.8。以 5840a1b 为基线，独立工作树 feat/j4-confirmed-memory。使用临时合成数据库、离线测试宿主、Mock/Replay 和本机 HTTP。未接触真实资料、云服务或音频设备。

## 执行记录

| 验收组 | 结果 | 可复查证据 |
|---|---|---|
| A01～03 | PASS | OD-048、26 号增量、G-DOC、下方构建矩阵。基线 v8，候选 v9 须显式初始化。无外接访问 |
| A04～07、A35 | PASS（合成演练） | backend/tests/test_j4_storage.py 验证版本、表形状、空间、备份失败、DDL 事务中断、约束、索引、停用及误开。仅生成 SQLite 私有内存校验副本，提交后立即释放，因此无可供七天后恢复的文件。拒绝恢复，不覆盖用户目录。物理断电和实际恢复未执行 |
| A08～14 | PASS（合成） | 同文件及 test_j4_integrity.py，模拟采集、实例与归属、正常停止、关闭开关、级联、并发、回滚、回执和时钟异常 |
| A15～23 | PASS | e2e/test_j4_contract.py、j4_server.py、j4_packaged_probe.py 和独立反例，含前驱、分页、双凭据、过期和日志哨兵 |
| A24～29 | PASS（受控） | frontend/tests/j4Desktop.test.ts、preloadSandbox.test.ts、e2e/j4_desktop.cjs。Electron 主窗、IPC、可信预览与本机 HTTP，原生二次确认和失焦事件由替身控制，真实原生点击未执行 |
| A30～31 | PASS（离线） | e2e/j4_cases.json 和跨端反例。记忆专属标签未出现在 MCP 八工具、两提示、用量、纪要、转写、待办和诊断导出。v9 拒绝第九工具。解释、追问、剪贴板和本地打印按代码路径及原回归核对，无新增调用。未做真实系统剪贴板监控 |
| A32 | PASS（受控） | 受控 Electron 确认和拒绝、重启、修订、失效、重确认、业务撤回、删会归档、独立清理。撤销、过期与回执另用服务与宿主用例验证 |
| A33 | PASS | 8 场、6000 句、240000 UTF-16 单元，30 次预览全部低于 15 秒。p50 0.462 秒，p95 0.581 秒，最大 4.057 秒。首轮 Python 分配峰值 8592031 字节，读连接含锁最大获取 0.729 毫秒。32 次 prepare 含两次超限拒绝，30 次 cancel、1 次 list。另测 51 条按 50+1 翻页、双提交和取消竞争 |
| A34 | PASS（构建） | 从 git archive 还原 c431167be7aff8094ee0bdc16f3491b4418a0efd 和 223bb653f45bcdb74c1e7ea13266881153c2a98a。分别构建普通及组合 review，检查 113 和 118 个文件，含 JS、源码映射、主进程、preload 及 Python 源码。当前普通及 review 渲染产物无 J4 入口，候选单独打包。未生成正式安装包 |
| A36 | PASS | [独立复审与回退](REVIEW.md) |

## 重跑

在仓库根目录使用已装依赖的 Python 和前端依赖，新建空输出目录。清理当前测试进程中的云凭据及 MC_ 变量。浏览器验收复用本机 Playwright 和 Chromium，通过 NODE_PATH 和 QA_CHROMIUM 定位。旧树复现时将两个树对象的 backend/app 及 frontend 解包到输出目录下 c431167 和 223bb65，分别执行 npm run build，组合树再构建 review。候选 sidecar 构建完成后将其 onedir 目录复制为 candidate/backend，测试只用临时合成数据。

~~~powershell
$env:PYTHONPATH="$PWD/backend"
$out="$PWD/tools/eval/out/j4-gates"
python tools/check-architecture.py
python -m unittest discover -s tools -p "test_*.py"
python -m pytest backend/tests "--junitxml=$out/be.xml" -v --disable-warnings --tb=short
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=2 --hookTimeout=60000 --testTimeout=30000 --reporter=default --reporter=junit "--outputFile.junit=$out/fe.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
node frontend/decisionMemory.build.mjs "$out/candidate"
python -m pytest e2e "--junitxml=$out/e2e.xml" --tb=short --durations=6 -v --disable-warnings
python -B -X utf8 e2e/wave23_compat.py
python -B -X utf8 e2e/wave27_review_browser.py
python tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
python tools/eval/retrieval_eval.py --validate-only
python tools/eval/retrieval_eval.py --embedding mock --out-dir "$out/retrieval"
node e2e/j4_desktop.cjs (Get-Command python).Source
python e2e/j4_capacity.py
python -m PyInstaller --distpath "$out/final-sidecar" --workpath "$out/final-pack" backend/meeting_copilot_backend.spec
python e2e/j4_packaged_probe.py "$out/candidate/backend/meeting-copilot-backend.exe"
python tools/check-j4.py "$out"
~~~

通过架构 5/5、工具 48、后端 1508、前端 836、E2E 63，共 2455 项自动化测试，冻结评测另计 64/64。58 条检索金样通过校验，Mock recall@5 为 0.957，引用覆盖 1.000。首次全量的同域导入及 preload 相对运行时依赖检查失败，采用同包相对导入和候选构建注入修复后全量通过。上游 Starlette 弃用警告和 Vite 分块体积提示保留。原始日志、JUnit 和打包文件仅保留在本地输出目录，未提交构建物。
