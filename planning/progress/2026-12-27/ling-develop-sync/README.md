# 小聆桌面端同步 develop

2026-12-27 · 本地分支 `feat/wave23-ling-desktop-ui`

## 结论

本次在小聆提交 `4399626` 上合并 `origin/develop` 的 `3b8d9643e894f2faa8d83b66344ba3148fe7db14`。共同基线为 `d30e9fb`。合并前和验证阶段分别执行远端 fetch，最近一次核对时间为本机 23:42。上游新增 55 个提交，覆盖 PR #152 至 #155。

上游变动涉及 504 个文件。合并后的 458 个文件与上游一致，另 46 个文件保留小聆交互、样式或文案，全部位于 frontend。38 处文件合并冲突均在前端。详见[按模块列出的差异路径](FILES.md)。四个并发角色分工完成移植，随后交叉核查会议、历史与评审、设置、知识库和应用外壳。

| 范围 | 主要变化与核查点 |
|---|---|
| 会议和悬浮窗 | 每场会议独立维护标题和草稿。停止前校验目标会议和最新状态，取消时继续录音，停止完成后才提交对应会议的纪要。同步两路音量、跨页计时、暂停恢复和浮窗交互。 |
| 历史与行动项 | 搜索可继续翻页定位，删除后重算页边界，保留删除错误、评审信息与引用。纪要目录保持原文顺序、重复标题及引用编号，忽略围栏内示例标题。纪要操作只在对应页签出现。 |
| 知识库 | 切库关闭上一个预览并重置术语计数。恢复文档操作菜单、导入记录、按库重建、重建外发目标、片段与完整原文、工作表导航、宽屏章节目录及命中定位。明确当前检索词、删除影响范围，术语提取先展示服务商和发送范围，取消不发送。保留新版本为主操作，覆盖旧文档带危险提示。 |
| 系统设置 | 模型方案、跨窗保存、密钥清除与遮盖、快捷键冲突处理、声纹清理确认、网络和诊断。MCP 显示上次自检与探测详情，避免将已退出的探测进程标成在线。 |
| 用量 | 补齐按服务商聚合费用、参考费率、单日和多日趋势、输入输出拆分及键盘明细。模拟记录不计入真实费用占比。 |
| 外壳和帮助 | 小聆形象、启动页、六步导览、设置跳转、系统主题和减弱动效。采用 develop 的侧栏默认折叠偏好，首次引导允许点击快捷命令，禁用 Ctrl+K，导览中避免叠加弹窗。 |
| 本地评审与已确认决定 | 普通构建无评审入口。review 构建接入本地评审。J4 独立候选还要求桥接可用，并保留上游暂停新版本策略和撤权、遗忘流程。 |
| 工程与契约 | 后端、Electron、服务、状态仓库、类型、评审记忆模块、e2e、工具和产品基线与 `3b8d964` 相同。上游原有前端测试无删改，保留 4 个小聆测试文件。CCR-030 至 CCR-033 离线评估资料及工具随上游合入，没有新增桌面入口。 |

## 验证

[验收摘录](CHECKS.txt)包含主要输出。以下命令均从此工作树根目录执行。Python 使用已安装的后端虚拟环境，`NODE_PATH` 指向已安装 Playwright，`QA_CHROMIUM` 使用本机 Edge。桌面与 E2E 测试在子进程清理云凭据与 MC_ 变量，桌面脚本自行创建临时目录，真实采集关闭。

```powershell
$py = (Resolve-Path backend/.venv/Scripts/python.exe).Path
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:PYTHONUTF8 = '1'
$env:LING_PY = $py
$env:NODE_PATH = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
$env:QA_CHROMIUM = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
& $py tools/check-architecture.py
& $py -m pytest backend/tests -q --tb=short
& $py -m pytest e2e -q --tb=short
& $py -m unittest discover -s tools -p "test_*.py"
& $py -B -X utf8 e2e/wave23_compat.py
& $py tools/eval/retrieval_eval.py --validate-only
node e2e/wave23_ui_settings.cjs
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=4 --minWorkers=1
npm --prefix frontend run build
node planning/progress/2026-12-27/ling-develop-sync/sync-desktop.cjs --production-readiness
node planning/progress/2026-12-27/ling-develop-sync/sync-desktop.cjs
node planning/progress/2026-12-27/ling-develop-sync/sync-guide.cjs
npm --prefix frontend run build:renderer -- --mode review --outDir ../tmp/sync-review-final-out
$env:QA_REVIEW_DIST = (Resolve-Path tmp/sync-review-final-out).Path
& $py -B -X utf8 e2e/wave27_review_browser.py
node frontend/decisionMemory.build.mjs tmp/sync-j4-final-out
node e2e/j4_desktop.cjs $env:LING_PY
git diff --cached --check
```

J4 构建命令需要新的输出目录。评审浏览器使用临时 SQLite、FastAPI 和 Worker，验证历史会议列表在 960、1280、1440 像素宽度下可操作，以及选择、取消、复制、删除和重新打开。此次复核修复了 960 像素下评审入口换行、折叠命令入口和代码围栏目录问题。会后验收明确经过欢迎页，检查 idle 后再回到工作台。

## 边界与回退

- 本次未调整上游默认权限、接口、Schema 或产品开关。普通版使用 v8，v9 仅在隔离候选显式使用。未迁移个人数据库、未接真实云服务、未启动声卡采集、未制作安装包或推送分支。
- 生产配置只核查未配置阻断和引导。通话使用开发模式 Mock，J4 使用临时合成数据与模拟原生对话框。未复跑全部独立 CCR 评估演练或组织现场验证。前端有 React act 提示，Python 有 Starlette 依赖弃用提示，Vite 提示主包较大。
- 独立复核提示开发基线也存在的待实机验证边界，包括托盘切换后浮窗按钮状态、首次快捷键开窗时机，以及切会时较晚返回的说话人列表。未在本次同步中改动这些上游行为。
- 如需回退，可对本次合并提交执行 `git revert -m 1 <merge-commit>`，保留小聆分支合并前的历史。未改动已安装客户端。
